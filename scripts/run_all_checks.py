"""一键跑齐全部检查，并把真实输出写到 docs/checks/。

命令：
    python scripts/run_all_checks.py

每一步的原始 stdout+stderr 都原样写进对应的日志文件（不加工、不删行），
最后打印汇总表；任一步失败时退出码为 1。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = PROJECT_ROOT / "docs" / "checks"


def run_step(name: str, argv: list[str], log_name: str) -> tuple[int, str]:
    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(  # noqa: S603
        argv,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )
    output = completed.stdout + completed.stderr
    (CHECKS_DIR / log_name).write_text(output, encoding="utf-8")
    print(f"[{name}] exit={completed.returncode} -> docs/checks/{log_name}")
    return completed.returncode, output


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    python = sys.executable
    steps = [
        ("AC1 模板加载器校验", [python, "-m", "app.prompts.loader", "--check"], "loader-check.log"),
        ("渲染提示词落盘", [python, "scripts/render_prompt.py"], "render-prompt.log"),
        ("重放样例", [python, "scripts/replay_samples.py"], "replay.log"),
        ("AC2/AC4 后置检查器", [python, "-m", "app.prompts.postcheck"], "postcheck.log"),
        ("pytest", [python, "-m", "pytest", "-v", "--no-header", "-o", "addopts="], "pytest.log"),
        ("ruff", [python, "-m", "ruff", "check", "."], "ruff.log"),
    ]

    results = []
    for name, argv_step, log_name in steps:
        code, _ = run_step(name, argv_step, log_name)
        results.append((name, code, log_name))

    # AC 证据对照表在最后一步生成（它要读前面几步的真实日志）
    # 这一步的产物就是 docs/checks/ac-evidence.log 本身（脚本直接把表格写进该文件），
    # 所以 stdout 不能覆盖它，单独存到 ac-evidence-build.log。
    code, _ = run_step(
        "AC 证据对照表",
        [python, "scripts/build_ac_evidence.py"],
        "ac-evidence-build.log",
    )
    results.append(("AC 证据对照表", code, "ac-evidence.log"))

    # sha256 清单必须最后生成：它要哈希前面所有步骤刚写出的日志，
    # 这样「跑完检查」与「清单可核对」两个状态永远一致。
    code, _ = run_step("sha256 清单", [python, "scripts/manifest.py"], "manifest-build.log")
    results.append(("sha256 清单", code, "manifest-summary.log"))

    print()
    print("汇总：")
    for name, code, log_name in results:
        mark = "OK  " if code == 0 else "FAIL"
        print(f"  {mark} {name}  exit={code}  docs/checks/{log_name}")
    failed = [r for r in results if r[1] != 0]
    print(f"  步数={len(results)} 失败={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
