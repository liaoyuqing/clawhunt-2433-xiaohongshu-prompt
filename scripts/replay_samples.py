"""一键重放：用桩网关跑 3 组样例输入，把输出固化到 samples/outputs。

用法：
    python scripts/replay_samples.py
    python scripts/replay_samples.py --out-dir samples/outputs --json docs/checks/replay.json

产物：
    samples/outputs/sample-01.json   样例一：输入摘要 + 生成草稿 + 检查器结论
    samples/outputs/sample-02.json
    samples/outputs/sample-03.json

同样的输入一定得到同样的输出（桩网关内部是确定性拼装），所以这个脚本可以随时重跑复核。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_settings  # noqa: E402
from app.pipeline import load_inputs  # noqa: E402
from app.prompts.loader import load_template, render_prompt  # noqa: E402
from app.prompts.postcheck import all_pool_hashtags, load_hashtag_pool  # noqa: E402
from app.services.gateway import GatewayRequest, ModelGateway  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    parser = argparse.ArgumentParser(description="重放样例并固化输出")
    parser.add_argument("--out-dir", default=None, help="输出目录，默认 samples/outputs")
    parser.add_argument("--json", default=None, help="额外写一份汇总 JSON")
    args = parser.parse_args(argv)

    settings = load_settings()
    template = load_template(settings.template_path, root=PROJECT_ROOT)
    pool = load_hashtag_pool(settings.hashtag_pool_path)
    allowed = all_pool_hashtags(pool)

    from app.prompts.postcheck import PostChecker

    checker = PostChecker(
        template, allowed_hashtags=allowed, activity_keywords=pool["keywords"]
    )
    gateway = ModelGateway(
        base_url=settings.gateway_base_url,
        api_key=settings.gateway_api_key,
        model=settings.gateway_model,
        stub=not settings.gateway_enabled,
    )

    out_dir = Path(args.out_dir) if args.out_dir else settings.samples_dir / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = []
    failed = 0
    for values in load_inputs(settings.samples_dir):
        prompt = render_prompt(template, values)
        request = GatewayRequest(
            feature_code=template.feature_code,
            model=gateway.model,
            prompt=prompt,
            variables=dict(values, pool_tags=allowed),
        )
        response = gateway.generate_draft(request)
        queue_id = gateway.enqueue_review(response.draft)
        report = checker.check(response.draft)
        payload = {
            "sample_id": response.draft.sample_id,
            "input": dict(values),
            "request_id": response.request_id,
            "review_queue_id": queue_id,
            "provider": response.provider,
            "model": response.model,
            "stub": response.stub,
            "rendered_prompt_chars": len(prompt),
            "draft": response.draft.as_dict(),
            "check": report.as_dict(),
        }
        target = out_dir / f"{response.draft.sample_id.lower()}.json"
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        status = "PASS" if report.ok else "FAIL"
        if not report.ok:
            failed += 1
        print(
            f"{status} {response.draft.sample_id} -> {target.name} "
            f"(errors={len(report.errors)}, 队列 {queue_id})"
        )
        print(report.render())
        summary.append(
            {
                "sample_id": response.draft.sample_id,
                "file": target.name,
                "ok": report.ok,
                "error_count": len(report.errors),
                "review_queue_id": queue_id,
            }
        )

    print(f"汇总: samples={len(summary)} failed={failed}")
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"samples": summary, "failed": failed}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
