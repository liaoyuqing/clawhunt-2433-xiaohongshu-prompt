"""渲染后的提示词落盘：把 3 组虚构输入的槽位代入模板，输出完整提示词。

用法：
    python scripts/render_prompt.py

产物（每份都是「模板正文 + 槽位已替换」的完整文本，可直接喂给模型）：
    docs/checks/rendered-prompt-s01.log
    docs/checks/rendered-prompt-s02.log
    docs/checks/rendered-prompt-s03.log

这一脚本的存在是为了让「样例是模板驱动产出的」可核对：
同一份模板 + 同一份输入，渲染结果逐字节可复现。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_settings  # noqa: E402
from app.pipeline import load_inputs  # noqa: E402
from app.prompts.loader import load_template, render_prompt  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    settings = load_settings()
    template = load_template(settings.template_path, root=PROJECT_ROOT)
    checks_dir = PROJECT_ROOT / "docs" / "checks"
    checks_dir.mkdir(parents=True, exist_ok=True)

    total = 0
    for index, values in enumerate(load_inputs(settings.samples_dir), start=1):
        prompt = render_prompt(template, values)
        target = checks_dir / f"rendered-prompt-s{index:02d}.log"
        target.write_text(prompt, encoding="utf-8")
        unfilled = prompt.count("{{")
        print(
            f"s{index:02d} 槽位={len(values)} 渲染后字符={len(prompt)} "
            f"残留槽位={unfilled} -> docs/checks/{target.name}"
        )
        if unfilled:
            print(f"  未替换的槽位: {unfilled} 处，模板渲染不完整")
            return 1
        total += 1

    print(f"汇总: 渲染 {total} 份，残留槽位 0")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
