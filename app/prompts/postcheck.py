"""生成结果后置检查器：对 L2 草稿逐条校验工单约束。

检查项（与工单验收标准一一对应）：
- AC2  标题 3 个且每个 <= 20 字
- AC3  标题候选覆盖提问式/数字式/场景式三种钩子（结构上核对类型标注）
- 工单 标题以外的正文、分点、emoji、标签、配图、结尾引导、无 URL、无效果承诺、费用原样引用

输出结构：每项一个 {id, ok, msg, ...}，errors 为所有不通过项的列表；
errors 为空才算通过（exit 0），否则 exit 1。
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.prompts import rules
from app.prompts.loader import Constraints, Template, TemplateError, load_template

if TYPE_CHECKING:  # pragma: no cover - 仅供类型检查
    from app.pipeline import SampleResult


ALL_OF_SCOPE = "all_of_with_punct_excl_punct_and_words"
#: 判定时需要看「码点含标点」口径的取值集合。
_CODEPOINT_SCOPES = (ALL_OF_SCOPE, "both_with_and_without_punct", "with_punct")
#: 判定时需要看「码点不含标点」口径的取值集合。
_CODEPOINT_EXCL_SCOPES = (ALL_OF_SCOPE, "both_with_and_without_punct", "without_punct")


@dataclass
class CheckItem:
    """一个检查项的结果。"""

    id: str
    ok: bool
    msg: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        out = {"id": self.id, "ok": self.ok, "msg": self.msg}
        if self.detail:
            out["detail"] = self.detail
        return out


@dataclass
class CheckReport:
    """一组检查结果。"""

    subject: str
    items: list[CheckItem] = field(default_factory=list)

    @property
    def errors(self) -> list[CheckItem]:
        return [item for item in self.items if not item.ok]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "ok": self.ok,
            "checks": [item.as_dict() for item in self.items],
            "errors": [item.as_dict() for item in self.errors],
            "error_count": len(self.errors),
        }

    def render(self) -> str:
        lines = [f"[{self.subject}] {'PASS' if self.ok else 'FAIL'}"]
        for item in self.items:
            mark = "OK  " if item.ok else "ERR "
            lines.append(f"  {mark}{item.id}: {item.msg}")
        lines.append(f"  -> checks={len(self.items)} errors={len(self.errors)}")
        return "\n".join(lines)


# --------------------------------------------------------------------------
# 结果结构（生成侧输出）
# --------------------------------------------------------------------------


@dataclass
class NoteDraft:
    """一条小红书活动笔记草稿（生成侧产物）。"""

    sample_id: str
    activity_name: str
    title_candidates: list[dict[str, Any]]
    body: str
    hashtags: list[str]
    image_suggestions: list[str]
    fee_text: str = ""
    review_level: str = "L2"
    status: str = "draft_pending_review"

    def as_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "activity_name": self.activity_name,
            "title_candidates": self.title_candidates,
            "body": self.body,
            "hashtags": self.hashtags,
            "image_suggestions": self.image_suggestions,
            "fee_text": self.fee_text,
            "review_level": self.review_level,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> NoteDraft:
        return cls(
            sample_id=str(data.get("sample_id", "")),
            activity_name=str(data.get("activity_name", "")),
            title_candidates=list(data.get("title_candidates", [])),
            body=str(data.get("body", "")),
            hashtags=list(data.get("hashtags", [])),
            image_suggestions=list(data.get("image_suggestions", [])),
            fee_text=str(data.get("fee_text", "")),
            review_level=str(data.get("review_level", "L2")),
            status=str(data.get("status", "draft_pending_review")),
        )

    def full_text(self) -> str:
        """把整篇草稿拼成一段文本，用于全文级检查（URL、承诺、金额）。"""
        parts: list[str] = []
        for t in self.title_candidates:
            parts.append(str(t.get("text", "")))
        parts.append(self.body)
        parts.extend(self.hashtags)
        parts.extend(self.image_suggestions)
        parts.append(self.fee_text)
        return "\n".join(parts)


# --------------------------------------------------------------------------
# 检查器
# --------------------------------------------------------------------------


class PostChecker:
    """按模板约束校验生成结果。"""

    def __init__(
        self,
        template: Template,
        *,
        allowed_hashtags: Iterable[str],
        activity_keywords: Iterable[str] = (),
    ) -> None:
        self.template = template
        self.constraints: Constraints = template.constraints
        self.allowed_hashtags = {t.strip() for t in allowed_hashtags if t and t.strip()}
        self.activity_keywords = {t.strip() for t in activity_keywords if t and t.strip()}

    def point_max_chars(self) -> int:
        """单分点字数上限。

        由约束推导而不是写死：分点数最多 body_max_points 个，正文总长不超过
        body_max_chars，所以单点上限取 body_max_chars // body_max_points，
        这样「每点短段落」与「正文 300-800 字」两条约束不会互相矛盾。
        """
        c = self.constraints
        return max(1, c.body_max_chars // c.body_max_points)

    # -- 单项检查 -------------------------------------------------------

    def _check_title_count(self, draft: NoteDraft) -> CheckItem:
        """标题候选个数必须刚好是 3 个。"""
        c = self.constraints
        count = len(draft.title_candidates)
        if count != c.title_candidates:
            return CheckItem(
                "AC2-title-count",
                False,
                f"标题候选必须是 {c.title_candidates} 个, 实际 {count} 个",
                {"count": count, "expected": c.title_candidates},
            )
        return CheckItem(
            "AC2-title-count",
            True,
            f"标题候选 {count} 个, 与约束一致",
            {"count": count, "expected": c.title_candidates},
        )

    def _check_title_length(self, draft: NoteDraft) -> CheckItem:
        """标题字数按模板声明的口径判定，默认三种口径都要 <= 20。

        码点·含标点 = 去空白后的字符数（标点计入），对应按字符截断的发布端；
        码点·不含标点 = 再去掉 Unicode P*/Z* 类别，对应多数编辑器的字数统计；
        词·不含标点 = 连续 ASCII 字母/数字串整体算 1（"20"、"AI" 各算 1），
        其余非空白非标点字符各算 1，对应中文语境下人对「多少字」的直觉。
        三种口径取最严：任一口径超限即报错。之所以不挑一个宽松口径，是因为
        发布端按哪种方式统计并不确定，取最严才能保证都不超限。
        """
        c = self.constraints
        scope = c.title_count_scope
        max_chars = c.title_max_chars
        with_punct: list[int] = []
        without_punct: list[int] = []
        words: list[int] = []
        bad: list[dict[str, Any]] = []
        for idx, item in enumerate(draft.title_candidates):
            text = str(item.get("text", ""))
            w = rules.count_chars(text)
            wo = rules.count_chars_excluding_punct(text)
            wd = rules.count_words_cjk(text)
            with_punct.append(w)
            without_punct.append(wo)
            words.append(wd)
            over: list[str] = []
            if scope in _CODEPOINT_SCOPES and w > max_chars:
                over.append(f"含标点 {w} 字")
            if scope in _CODEPOINT_EXCL_SCOPES and wo > max_chars:
                over.append(f"不含标点 {wo} 字")
            if scope == ALL_OF_SCOPE and wd > max_chars:
                over.append(f"词 {wd} 个")
            if over:
                bad.append(
                    {
                        "index": idx,
                        "text": text,
                        "chars_with_punct": w,
                        "chars_without_punct": wo,
                        "words": wd,
                        "over": over,
                    }
                )
        triples = ", ".join(
            f"{w}/{wo}/{wd}"
            for w, wo, wd in zip(with_punct, without_punct, words, strict=True)
        )
        detail = {
            "lengths_with_punct": with_punct,
            "lengths_without_punct": without_punct,
            "lengths_words": words,
            "scope": scope,
            "max": max_chars,
        }
        if bad:
            return CheckItem(
                "AC2-title-length",
                False,
                f"有 {len(bad)} 个标题在声明口径下超过 {max_chars} 字: "
                + "; ".join(f"[{b['index']}] " + "、".join(b["over"]) for b in bad),
                {**detail, "violations": bad},
            )
        if scope == ALL_OF_SCOPE:
            msg = (
                f"标题长度 [{triples}]（码点含标点/码点不含标点/词）"
                f"三口径均 <= {max_chars}"
            )
        else:
            msg = f"标题长度 [{triples}]，按口径 {scope} 判定均 <= {max_chars}"
        return CheckItem("AC2-title-length", True, msg, detail)

    def _check_hook_coverage(self, draft: NoteDraft) -> CheckItem:
        """AC3：钩子类型由模板 spec 计算得出，声明标签只用于对账。

        三步判定，任一步不通过即 error：
        1. 每个标题必须被 classify_hook 判出**恰好一个**类型（零命中、多命中都算错）；
        2. 整组标题的计算分类必须**恰好构成**模板声明的全部钩子类型，各一个；
        3. 样例里声明的 hook 标签必须与计算分类一致——标签不是依据，只是对账。
        """
        spec = self.constraints.hook_types
        names = [rule.name for rule in spec]
        labels = {rule.name: rule.label for rule in spec}
        candidates = draft.title_candidates

        declared: list[str] = []
        computed: list[list[str]] = []
        for item in candidates:
            declared.append(str(item.get("hook", "")).strip())
            computed.append(rules.classify_hook(str(item.get("text", "")), spec))

        detail: dict[str, Any] = {
            "spec": names,
            "declared": declared,
            "computed": computed,
        }

        ambiguous = [
            {
                "index": idx,
                "text": str(candidates[idx].get("text", "")),
                "computed": hits,
            }
            for idx, hits in enumerate(computed)
            if len(hits) != 1
        ]
        if ambiguous:
            parts = []
            for item in ambiguous:
                kind = "零命中" if not item["computed"] else "多命中"
                parts.append(f"[{item['index']}] {kind} {item['computed']}")
            return CheckItem(
                "AC3-hook-coverage",
                False,
                "有标题无法唯一归类: " + "; ".join(parts),
                {**detail, "ambiguous": ambiguous},
            )

        primary = [hits[0] for hits in computed]
        if sorted(primary) != sorted(names):
            missing = [n for n in names if n not in primary]
            extra = [n for n in primary if n not in names]
            parts = []
            if missing:
                parts.append(
                    "缺少 " + ", ".join(f"{n}({labels[n]})" for n in missing)
                )
            if extra:
                parts.append("多出 " + ", ".join(extra))
            return CheckItem(
                "AC3-hook-coverage",
                False,
                "整组标题的计算分类没有恰好覆盖模板声明的钩子: " + "; ".join(parts),
                detail,
            )

        mismatch = [
            {
                "index": idx,
                "text": str(candidates[idx].get("text", "")),
                "declared": declared[idx],
                "computed": primary[idx],
            }
            for idx in range(len(candidates))
            if declared[idx] != primary[idx]
        ]
        if mismatch:
            parts = [
                f"[{m['index']}] 声明 {m['declared']!r} 但计算为 {m['computed']!r}"
                for m in mismatch
            ]
            return CheckItem(
                "AC3-hook-coverage",
                False,
                "声明标签与计算分类不一致: " + "; ".join(parts),
                {**detail, "mismatch": mismatch},
            )

        return CheckItem(
            "AC3-hook-coverage",
            True,
            f"{draft.sample_id} 计算=[{','.join(primary)}] "
            f"声明=[{','.join(declared)}] 一致",
            detail,
        )

    def _check_body(self, draft: NoteDraft) -> CheckItem:
        c = self.constraints
        length = rules.count_chars(draft.body)
        if not (c.body_min_chars <= length <= c.body_max_chars):
            return CheckItem(
                "body-length",
                False,
                f"正文 {length} 字, 必须在 {c.body_min_chars}-{c.body_max_chars} 字之间",
                {"chars": length},
            )
        return CheckItem(
            "body-length",
            True,
            f"正文 {length} 字, 落在 {c.body_min_chars}-{c.body_max_chars} 字区间",
            {"chars": length},
        )

    def _check_points(self, draft: NoteDraft) -> CheckItem:
        c = self.constraints
        points = split_body_points(draft.body)
        if not (c.body_min_points <= len(points) <= c.body_max_points):
            return CheckItem(
                "body-points",
                False,
                f"正文分点数 {len(points)}, 必须在 {c.body_min_points}-{c.body_max_points} 之间",
                {"points": len(points)},
            )
        cap = self.point_max_chars()
        long_points = [i for i, p in enumerate(points) if rules.count_chars(p) > cap]
        if long_points:
            return CheckItem(
                "body-points",
                False,
                f"有 {len(long_points)} 个分点超过 {cap} 字, 要求每点为短段落",
                {"violations": long_points, "cap": cap},
            )
        return CheckItem(
            "body-points",
            True,
            f"正文 {len(points)} 个分点, 每点 <= {cap} 字",
            {"points": len(points), "cap": cap},
        )

    def _check_emoji(self, draft: NoteDraft) -> CheckItem:
        c = self.constraints
        total = rules.count_emoji(draft.full_text())
        if total > c.emoji_max:
            return CheckItem(
                "emoji-limit",
                False,
                f"全文 emoji {total} 个, 上限 {c.emoji_max} 个",
                {"count": total},
            )
        return CheckItem(
            "emoji-limit",
            True,
            f"全文 emoji {total} 个, 不超过上限 {c.emoji_max} 个",
            {"count": total},
        )

    def _check_hashtags(self, draft: NoteDraft) -> CheckItem:
        c = self.constraints
        tags = [t.strip() for t in draft.hashtags]
        if not (c.hashtags_min <= len(tags) <= c.hashtags_max):
            return CheckItem(
                "hashtag-count",
                False,
                f"话题标签 {len(tags)} 个, 必须在 {c.hashtags_min}-{c.hashtags_max} 之间",
                {"count": len(tags)},
            )
        outside = [
            t
            for t in tags
            if t not in self.allowed_hashtags and t not in self.activity_keywords
        ]
        if outside:
            return CheckItem(
                "hashtag-source",
                False,
                "有标签既不在标签池也不在活动关键词中: " + ", ".join(outside),
                {"outside": outside},
            )
        dup = sorted({t for t in tags if tags.count(t) > 1})
        if dup:
            return CheckItem(
                "hashtag-source",
                False,
                "话题标签重复: " + ", ".join(dup),
                {"duplicates": dup},
            )
        return CheckItem(
            "hashtag-source",
            True,
            f"{len(tags)} 个标签全部来自标签池或活动关键词",
            {"count": len(tags)},
        )

    def _check_images(self, draft: NoteDraft) -> CheckItem:
        c = self.constraints
        images = [s.strip() for s in draft.image_suggestions]
        if not (c.image_suggestions_min <= len(images) <= c.image_suggestions_max):
            return CheckItem(
                "image-count",
                False,
                f"配图建议 {len(images)} 条, 必须在 "
                f"{c.image_suggestions_min}-{c.image_suggestions_max} 之间",
                {"count": len(images)},
            )
        joined = "\n".join(images)
        forbidden = rules.find_forbidden_image_terms(joined)
        if forbidden:
            return CheckItem(
                "image-forbidden-terms",
                False,
                "配图建议含禁用词（企业标识或人像）: " + ", ".join(forbidden),
                {"terms": forbidden},
            )
        return CheckItem(
            "image-forbidden-terms",
            True,
            f"{len(images)} 条配图建议未出现企业标识或人像相关表述",
            {"count": len(images)},
        )

    def _check_cta(self, draft: NoteDraft) -> CheckItem:
        cta = self.constraints.required_cta
        if cta not in draft.body:
            return CheckItem(
                "closing-cta",
                False,
                f"正文结尾缺少引导语「{cta}」",
                {"required": cta},
            )
        return CheckItem(
            "closing-cta",
            True,
            f"正文含结尾引导「{cta}」",
            {"required": cta},
        )

    def _check_no_url(self, draft: NoteDraft) -> CheckItem:
        """AC4：全文不得出现任何 URL 或引流话术。"""
        text = draft.full_text()
        urls = rules.find_urls(text)
        links = rules.find_link_instructions(text)
        if urls:
            return CheckItem(
                "AC4-no-url",
                False,
                f"样例输出含 URL: {', '.join(urls)}",
                {"urls": urls},
            )
        if links:
            return CheckItem(
                "AC4-no-url",
                False,
                f"样例输出含引流话术: {', '.join(links)}",
                {"links": links},
            )
        return CheckItem(
            "AC4-no-url",
            True,
            "全文未出现 URL 或引流话术",
            {},
        )

    def _check_no_promise(self, draft: NoteDraft) -> CheckItem:
        text = draft.full_text()
        hits = rules.find_promise_terms(text)
        if hits:
            return CheckItem(
                "no-effect-promise",
                False,
                "含效果承诺类表述: " + ", ".join(hits),
                {"terms": hits},
            )
        return CheckItem(
            "no-effect-promise",
            True,
            "未出现「保证对接成功」一类效果承诺",
            {},
        )

    def _check_fee_verbatim(self, draft: NoteDraft) -> CheckItem:
        """费用只能原样引用 fee_text：fee_text 必须出现，且正文不得出现自行计算的金额。"""
        if self.constraints.fee_verbatim and draft.fee_text:
            if draft.fee_text not in draft.body:
                return CheckItem(
                    "fee-verbatim",
                    False,
                    "正文没有原样引用输入的 fee_text",
                    {"fee_text": draft.fee_text},
                )
        scanned = rules.strip_occurrences(draft.body, draft.fee_text)
        amounts = rules.find_amounts(scanned)
        if amounts:
            return CheckItem(
                "fee-verbatim",
                False,
                "正文出现 fee_text 之外的金额表达（模型不得计算金额）: " + ", ".join(amounts),
                {"amounts": amounts},
            )
        return CheckItem(
            "fee-verbatim",
            True,
            "费用仅原样引用 fee_text, 未出现其它金额表达",
            {"fee_text": draft.fee_text},
        )

    def _check_review_level(self, draft: NoteDraft) -> CheckItem:
        expected = self.constraints.review_level
        if draft.review_level != expected:
            return CheckItem(
                "review-level",
                False,
                f"草稿等级是 {draft.review_level!r}, 期望 {expected!r}",
                {"actual": draft.review_level},
            )
        if draft.status != "draft_pending_review":
            return CheckItem(
                "review-level",
                False,
                f"草稿状态是 {draft.status!r}, 期望进入复核队列(draft_pending_review)",
                {"status": draft.status},
            )
        return CheckItem(
            "review-level",
            True,
            f"输出为 {expected} 草稿, 状态 draft_pending_review, 不直接对外发送",
            {"level": draft.review_level, "status": draft.status},
        )

    # -- 汇总 -----------------------------------------------------------

    def check(self, draft: NoteDraft) -> CheckReport:
        """跑完整检查，返回结构化报告。"""
        report = CheckReport(subject=draft.sample_id or draft.activity_name or "draft")
        report.items.append(self._check_title_count(draft))
        report.items.append(self._check_title_length(draft))
        report.items.append(self._check_hook_coverage(draft))
        report.items.append(self._check_body(draft))
        report.items.append(self._check_points(draft))
        report.items.append(self._check_emoji(draft))
        report.items.append(self._check_hashtags(draft))
        report.items.append(self._check_images(draft))
        report.items.append(self._check_cta(draft))
        report.items.append(self._check_no_url(draft))
        report.items.append(self._check_no_promise(draft))
        report.items.append(self._check_fee_verbatim(draft))
        report.items.append(self._check_review_level(draft))
        return report


def split_body_points(body: str) -> list[str]:
    """按空行把正文拆成分点段落（忽略首尾空白行）。"""
    blocks = [b.strip() for b in body.replace("\r\n", "\n").split("\n\n")]
    return [b for b in blocks if b]


# --------------------------------------------------------------------------
# 标签池
# --------------------------------------------------------------------------


def load_hashtag_pool(path: Path | str) -> dict[str, Any]:
    """读取 hashtag_pool.yaml，返回 {groups: {组: [标签]}, keywords: [活动关键词]}。"""
    import yaml

    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise TemplateError(
            f"标签池配置不存在: {target}", path=target.name, code="not_found"
        ) from exc
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise TemplateError(
            f"标签池配置不是合法 YAML: {exc}", path=target.name, code="invalid_yaml"
        ) from exc
    if not isinstance(data, dict):
        raise TemplateError(
            f"标签池配置必须是映射, 实际是 {type(data).__name__}",
            path=target.name,
            code="invalid_yaml",
        )
    groups_raw = data.get("groups")
    if not isinstance(groups_raw, dict) or not groups_raw:
        raise TemplateError(
            "标签池缺少非空的 groups 映射",
            path=target.name,
            code="missing_field",
        )
    groups: dict[str, list[str]] = {}
    for group, tags in groups_raw.items():
        if not isinstance(tags, list) or not tags:
            raise TemplateError(
                f"标签池分组 {group!r} 必须是非空列表",
                path=target.name,
                code="invalid_field",
            )
        for tag in tags:
            if not isinstance(tag, str) or not tag.strip():
                raise TemplateError(
                    f"标签池分组 {group!r} 含空或非字符串标签",
                    path=target.name,
                    code="invalid_field",
                )
        groups[str(group)] = [t.strip() for t in tags]
    keywords_raw = data.get("activity_keywords", [])
    if not isinstance(keywords_raw, list):
        raise TemplateError(
            "activity_keywords 必须是列表",
            path=target.name,
            code="invalid_field",
        )
    keywords = [str(k).strip() for k in keywords_raw if str(k).strip()]
    return {"groups": groups, "keywords": keywords, "raw": data}


def all_pool_hashtags(pool: Mapping[str, Any]) -> list[str]:
    """标签池里全部标签（去重、保持顺序）。"""
    out: list[str] = []
    for tags in pool["groups"].values():
        for tag in tags:
            if tag not in out:
                out.append(tag)
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _cli(argv: list[str] | None = None) -> int:
    import argparse
    import json
    import sys
    from pathlib import Path

    from app.config import PROJECT_ROOT, load_settings
    from app.pipeline import build_checker, run_samples

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    parser = argparse.ArgumentParser(
        prog="python -m app.prompts.postcheck",
        description="对固化的样例输出跑后置检查器（退出码 0 全部通过 / 1 存在 error）。",
    )
    parser.add_argument(
        "--samples",
        default=None,
        help="样例输出目录；默认读 samples/outputs 下的 *.json",
    )
    parser.add_argument("--json", default=None, help="把检查结果写入 JSON 文件")
    parser.add_argument(
        "--run",
        action="store_true",
        help="先用桩网关重跑样例输入，再检查；默认直接检查已有输出",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    template = load_template(settings.template_path, root=PROJECT_ROOT)
    checker, pool = build_checker(template, settings)

    if args.run:
        results = run_samples(settings=settings)
    else:
        results = _load_persisted(
            Path(args.samples) if args.samples else settings.samples_dir / "outputs",
            checker,
        )

    all_ok = True
    error_count = 0
    payload: list[dict[str, Any]] = []
    for result in results:
        report = result.report
        print(report.render())
        if not report.ok:
            all_ok = False
            error_count += len(report.errors)
        payload.append(result.as_dict())

    print(
        f"汇总: samples={len(results)} "
        f"errors={error_count} "
        f"结果={'全部通过' if all_ok else '存在 error'}"
    )
    print(
        "标签池: 分组 {n} 个, 标签 {t} 个, 兜底关键词 {k} 个".format(
            n=len(pool["groups"]),
            t=len({t for tags in pool["groups"].values() for t in tags}),
            k=len(pool["keywords"]),
        )
    )

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {"ok": all_ok, "error_count": error_count, "samples": payload},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if all_ok else 1


def _load_persisted(outputs_dir: Path, checker: PostChecker) -> list[SampleResult]:
    """读取固化在磁盘上的样例输出，并用当前检查器**重新跑一遍**检查。

    这里刻意不信任文件里已经写好的 check 字段：复核时要验的是产物本身，
    所以每次都从 draft 重新判定，结论以本次运行的检查器输出为准。
    """
    from app.pipeline import SampleResult

    files = sorted(outputs_dir.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"没有找到样例输出: {outputs_dir}")
    results: list[SampleResult] = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        draft = NoteDraft.from_dict(data["draft"])
        results.append(
            SampleResult(
                sample_id=draft.sample_id,
                request_id=str(data.get("request_id", "")),
                review_queue_id=str(data.get("review_queue_id", "")),
                draft=draft,
                report=checker.check(draft),
                rendered_prompt_chars=int(data.get("rendered_prompt_chars", 0)),
            )
        )
    return results


if __name__ == "__main__":
    raise SystemExit(_cli())
