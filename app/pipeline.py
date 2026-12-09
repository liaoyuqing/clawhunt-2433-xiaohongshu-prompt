"""编排：加载模板 → 渲染提示词 → 桩网关生成草稿 → 后置检查器校验。

对外只暴露一个入口 run_samples，方便脚本与测试复用。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings, load_settings
from app.prompts.loader import Template, load_template, render_prompt
from app.prompts.postcheck import (
    CheckReport,
    NoteDraft,
    PostChecker,
    all_pool_hashtags,
    load_hashtag_pool,
)
from app.services.gateway import GatewayRequest, ModelGateway


@dataclass
class SampleResult:
    """一组样例的完整结果。"""

    sample_id: str
    request_id: str
    review_queue_id: str
    draft: NoteDraft
    report: CheckReport
    rendered_prompt_chars: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "request_id": self.request_id,
            "review_queue_id": self.review_queue_id,
            "rendered_prompt_chars": self.rendered_prompt_chars,
            "draft": self.draft.as_dict(),
            "check": self.report.as_dict(),
        }


def load_inputs(samples_dir: Path) -> list[dict[str, Any]]:
    """读取 samples/inputs 下的虚构输入（按文件名排序，保证可复现）。"""
    inputs_dir = samples_dir / "inputs"
    files = sorted(inputs_dir.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"没有找到样例输入: {inputs_dir}")
    out: list[dict[str, Any]] = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        out.append(data)
    return out


def build_checker(
    template: Template, settings: Settings
) -> tuple[PostChecker, dict[str, Any]]:
    """按标签池配置构建后置检查器。"""
    pool = load_hashtag_pool(settings.hashtag_pool_path)
    allowed = all_pool_hashtags(pool)
    checker = PostChecker(
        template,
        allowed_hashtags=allowed,
        activity_keywords=pool["keywords"],
    )
    pool["allowed"] = allowed
    return checker, pool


def run_sample(
    template: Template,
    checker: PostChecker,
    gateway: ModelGateway,
    values: Mapping[str, Any],
    *,
    pool_tags: list[str] | None = None,
) -> SampleResult:
    """跑一组样例：渲染 → 生成 → 入复核队列 → 检查。

    pool_tags 是标签池里的候选标签，会作为额外的变量注入给生成侧，
    这样生成侧只可能从「活动关键词 + 标签池」里挑标签（与工单口径一致）。
    """
    enriched: dict[str, Any] = dict(values)
    if pool_tags:
        enriched["pool_tags"] = list(pool_tags)
    prompt = render_prompt(template, enriched)
    request = GatewayRequest(
        feature_code=template.feature_code,
        model=gateway.model,
        prompt=prompt,
        variables=dict(enriched),
    )
    response = gateway.generate_draft(request)
    queue_id = gateway.enqueue_review(response.draft)
    report = checker.check(response.draft)
    return SampleResult(
        sample_id=response.draft.sample_id,
        request_id=response.request_id,
        review_queue_id=queue_id,
        draft=response.draft,
        report=report,
        rendered_prompt_chars=len(prompt),
    )


def run_samples(
    *,
    settings: Settings | None = None,
    sample_ids: list[str] | None = None,
) -> list[SampleResult]:
    """跑 samples/inputs 里的全部（或指定的）样例。"""
    settings = settings or load_settings()
    template = load_template(settings.template_path, root=Path(__file__).resolve().parents[1])
    checker, _pool = build_checker(template, settings)
    gateway = ModelGateway(
        base_url=settings.gateway_base_url,
        api_key=settings.gateway_api_key,
        model=settings.gateway_model,
        stub=not settings.gateway_enabled,
    )
    results: list[SampleResult] = []
    for values in load_inputs(settings.samples_dir):
        if sample_ids and str(values.get("sample_id")) not in sample_ids:
            continue
        results.append(
            run_sample(
                template,
                checker,
                gateway,
                values,
                pool_tags=_pool["allowed"],
            )
        )
    return results
