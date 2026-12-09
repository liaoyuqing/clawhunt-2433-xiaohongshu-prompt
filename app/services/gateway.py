"""模型网关接口桩（对接 S5-GW）。

本单依赖 S5-GW「模型网关与 AI 复核队列」。工单允许先用接口桩或 mock 先行，
因此这里实现一个 Stub 网关：

- Stub 不发起任何网络请求，不引入任何第三方 SDK，不向境外发送数据；
- Stub 用确定性的规则拼装一篇符合模板约束的 L2 草稿，用于本地自测与样例固化；
- 对接 S5-GW 时的替换点只有三个：
  1. ModelGateway.generate_draft() 把内部拼装换成真实调用；
  2. ModelGateway.enqueue_review() 把本地队列换成 S5-GW 的复核队列接口；
  3. gateway_base_url / gateway_api_key 从环境变量读取真实网关地址与凭据。

真实网关的请求形状（按 S5-GW 约定预留，仅作文档说明，本工程未实现网络调用）：

    POST {gateway_base_url}/v1/generate
      {"feature_code": ..., "model": ..., "prompt": ..., "variables": {...}}
      -> {"draft": {...}}
    POST {gateway_base_url}/v1/review-queue
      {"feature_code": ..., "level": "L2", "draft": {...}}
      -> {"queue_id": "..."}
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.prompts.postcheck import NoteDraft

#: Stub 生成的草稿等级；工单要求输出 L2 草稿并进入复核队列。
#: 正文里使用的 emoji（总量必须 <= 模板约束的 emoji_max，当前 8 个）。
#: 这里刻意只用 2 个，同时给「emoji 超限」的反向对照留出空间。
OPEN_EMOJI = "👋"
SHARE_EMOJI = "📌"

STUB_REVIEW_LEVEL = "L2"
STUB_STATUS = "draft_pending_review"


class GatewayError(RuntimeError):
    """网关调用失败。"""


@dataclass(frozen=True)
class GatewayRequest:
    """一次生成调用的请求描述（真实网关与 Stub 共用）。"""

    feature_code: str
    model: str
    prompt: str
    variables: Mapping[str, Any]
    level: str = STUB_REVIEW_LEVEL

    def payload(self) -> dict[str, Any]:
        return {
            "feature_code": self.feature_code,
            "model": self.model,
            "level": self.level,
            "prompt": self.prompt,
            "variables": dict(self.variables),
        }


@dataclass(frozen=True)
class GatewayResponse:
    """一次生成调用的响应。"""

    draft: NoteDraft
    request_id: str
    provider: str
    model: str
    stub: bool
    review_queue_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "provider": self.provider,
            "model": self.model,
            "stub": self.stub,
            "review_queue_id": self.review_queue_id,
            "draft": self.draft.as_dict(),
        }


class ModelGateway:
    """模型网关接口（本地实现为 Stub）。

    真实实现应替换 generate_draft 与 enqueue_review 内的 Stub 分支，
    调用 S5-GW 的 HTTP 接口；其余调用方无需改动。
    """

    def __init__(
        self,
        *,
        base_url: str = "",
        api_key: str = "",
        model: str = "stub-writer-v1",
        stub: bool | None = None,
    ) -> None:
        self.base_url = base_url.strip()
        self.api_key = api_key
        self.model = model
        self.stub = (not self.base_url) if stub is None else bool(stub)
        self.calls: list[GatewayRequest] = []

    # -- 公共入口 -------------------------------------------------------

    def generate_draft(self, request: GatewayRequest) -> GatewayResponse:
        """按提示词与变量生成 L2 草稿。

        Stub 实现：完全在本地按输入变量拼装草稿，不发起任何网络请求。
        """
        self.calls.append(request)
        if self.stub:
            return self._stub_generate(request)
        raise GatewayError(
            "真实网关未接入：本工程当前只提供 Stub，"
            "真实调用需在 S5-GW 就绪后替换 _stub_generate 分支"
        )

    def enqueue_review(self, draft: NoteDraft) -> str:
        """把草稿送进复核队列，返回队列编号。

        Stub 实现：在本地生成一个稳定的队列编号（同样的输入得到同样的编号），
        不会真的发送任何内容到外部。
        """
        if self.stub:
            return self._stub_enqueue(draft)
        raise GatewayError(
            "真实网关未接入：本工程当前只提供 Stub，"
            "真实调用需在 S5-GW 就绪后替换 _stub_enqueue 分支"
        )

    # -- Stub 实现 -------------------------------------------------------

    def _stub_generate(self, request: GatewayRequest) -> GatewayResponse:
        variables = dict(request.variables)
        activity = str(variables.get("activity_name", "会员空间活动"))
        fee_text = str(variables.get("fee_text", ""))
        highlights = [str(x) for x in variables.get("highlights", [])]
        venue = str(variables.get("venue", "会员空间公共活动区"))
        audience = str(variables.get("audience", "会员企业代表"))
        date_text = str(variables.get("date_text") or variables.get("activity_date", ""))
        keywords = [str(x) for x in variables.get("activity_keywords", [])]
        pool_tags = [str(x) for x in variables.get("pool_tags", [])]

        titles = self._stub_titles(activity, highlights)
        body = self._stub_body(
            activity=activity,
            venue=venue,
            audience=audience,
            date_text=date_text,
            highlights=highlights,
            fee_text=fee_text,
        )
        hashtags = self._stub_hashtags(keywords, pool_tags)
        images = self._stub_images(venue, highlights)
        draft = NoteDraft(
            sample_id=str(variables.get("sample_id", "")),
            activity_name=activity,
            title_candidates=titles,
            body=body,
            hashtags=hashtags,
            image_suggestions=images,
            fee_text=fee_text,
            review_level=STUB_REVIEW_LEVEL,
            status=STUB_STATUS,
        )
        request_id = _digest(request.payload())
        return GatewayResponse(
            draft=draft,
            request_id=request_id,
            provider="stub://local",
            model=self.model,
            stub=True,
        )

    def _stub_enqueue(self, draft: NoteDraft) -> str:
        payload = {
            "feature_code": "ops.copy.xiaohongshu",
            "level": draft.review_level,
            "sample_id": draft.sample_id,
            "body_sha": _digest(draft.body),
        }
        return "rq-" + _digest(payload)[:16]

    # -- 文案拼装 -------------------------------------------------------

    def _stub_titles(self, activity: str, highlights: list[str]) -> list[dict[str, Any]]:
        """3 个标题候选，分别用提问式、数字式、场景式钩子，长度均 <= 20 字。"""
        topic = _short_topic(activity)
        count = len(highlights) or 1
        return [
            {
                "index": 1,
                "hook": "question",
                "text": topic + "怎么报名？流程一次讲清",
            },
            {
                "index": 2,
                "hook": "number",
                "text": str(count) + "个环节讲清" + topic,
            },
            {
                "index": 3,
                "hook": "scene",
                "text": "下班后来活动现场还能聊什么",
            },
        ]

    def _stub_body(
        self,
        *,
        activity: str,
        venue: str,
        audience: str,
        date_text: str,
        highlights: list[str],
        fee_text: str,
    ) -> str:
        """拼出 5 个分点的正文，落在「3-6 分点 / 300-800 字」区间内。"""
        topic = _short_topic(activity)
        blocks: list[str] = []

        # 分点 1：开场点题
        blocks.append(
            topic
            + "这次想聊的不只是场地。"
            + audience
            + "最常问的几件事，我们在"
            + date_text
            + "用一场分享讲透。"
            + "场地只是起点，真正想解决的是各家在同一张桌子上怎么把需求说清楚、"
            + "把资源接上。" + OPEN_EMOJI
        )

        # 分点 2：现场怎么安排
        blocks.append(
            "**活动怎么安排**\n"
            + venue
            + "开放，动线按「签到-开场-主题分享-自由交流」走，"
            + "座位与设备提前布置好，到了直接坐下就能听。"
            + "签到台会发一份纸质议程，想先看议程的可以在签到时取一份。"
        )

        # 分点 3：分享环节（所有要点合并成一段，保持每点短）
        share_lines = [
            str(idx) + ". " + str(highlight)
            for idx, highlight in enumerate(highlights, start=1)
        ]
        blocks.append(
            "**分享环节**\n"
            + "\n".join(share_lines)
            + "\n每段只讲能落地的做法，讲完留出提问时间，问题当场收集、当场回答。" + SHARE_EMOJI
            + "没有上台的环节也欢迎在自由交流时单独聊，顺序按现场情况调整。"
        )

        # 分点 4：费用说明（只原样引用 fee_text）
        if fee_text:
            blocks.append(
                "**费用说明**\n"
                + fee_text
                + "。费用以活动页面展示为准，不在笔记里做任何额外计算。"
            )

        # 分点 5：报名引导（结尾固定引导语）
        blocks.append(
            "**报名方式**\n"
            + "现场名额按报名顺序排，来之前可以在小程序里看一眼场次安排，"
            + "方便的话把想聊的问题也先写下来，现场直接对着聊。"
            + "通过官方小程序搜索报名。"
        )
        return "\n\n".join(blocks)

    def _stub_hashtags(self, keywords: list[str], pool_tags: list[str]) -> list[str]:
        """先取本次活动关键词，再从标签池补足到 6 个（约束区间是 5-10）。"""
        picked: list[str] = []
        for tag in list(keywords) + list(pool_tags):
            if tag and tag not in picked:
                picked.append(tag)
            if len(picked) >= 6:
                break
        return picked

    def _stub_images(self, venue: str, highlights: list[str]) -> list[str]:
        images = [
            venue + "全景：签到台与主屏，镜头从入口缓慢扫过",
            "分享现场：主讲人站在白板前讲要点，画面只拍背影与板书",
            "自由交流：几位参与者在沙发区看资料并交谈",
            "桌面特写：资料摊开在桌面，笔与笔记本摆放整齐",
        ]
        if highlights:
            images.append("互动区：围绕「" + highlights[0] + "」的现场讨论")
        return images


def _digest(payload: Any) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _short_topic(activity: str) -> str:
    """把活动名压成一个短话题词（标题 20 字上限用）。"""
    core = (
        activity.replace("会员空间", "")
        .replace("沙龙", "")
        .replace("活动", "")
        .strip()
    )
    return core or "会员活动"
