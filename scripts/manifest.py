"""生成仓库文件的 sha256 清单，供评审不用登录即可核对到字节。

用法：
    python scripts/manifest.py

产物：
    docs/checks/manifest.sha256   40 行，`<sha256>  <相对路径>`，可直接 sha256sum -c
    docs/checks/manifest-summary.log  每行「路径 / 字节数 / sha256 前 16 位」

清单以 git 已跟踪文件为准（git ls-files），所以不会把本地残留、缓存或临时文件算进去。
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = PROJECT_ROOT / "docs" / "checks"


def tracked_files() -> list[str]:
    """git 已跟踪的文件（相对路径，正斜杠）。"""
    completed = subprocess.run(  # noqa: S603
        ["git", "ls-files"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )
    if completed.returncode != 0:
        raise SystemExit(f"git ls-files 失败: {completed.stderr.strip()}")
    skip = {"docs/checks/manifest.sha256", "docs/checks/manifest-summary.log"}
    return sorted(p for p in completed.stdout.splitlines() if p.strip() and p not in skip)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    files = tracked_files()

    manifest_lines: list[str] = []
    summary_lines: list[str] = []
    for rel in files:
        data = (PROJECT_ROOT / rel).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        manifest_lines.append(f"{digest}  {rel}")
        summary_lines.append(f"{rel}\t{len(data)}\t{digest[:16]}")

    # 必须 LF 换行：sha256sum -c 会把行尾的 \r 当成文件名的一部分，
    # CRLF 清单在 Linux 上必然校验失败。
    (CHECKS_DIR / "manifest.sha256").write_text(
        "\n".join(manifest_lines) + "\n", encoding="utf-8", newline="\n"
    )
    (CHECKS_DIR / "manifest-summary.log").write_text(
        "路径\t字节数\tsha256前16位\n" + "\n".join(summary_lines) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"清单文件数: {len(files)}")
    for line in summary_lines[:8]:
        print("  " + line.replace("\t", "  "))
    print(f"全量清单: docs/checks/manifest.sha256（{len(files)} 行，可 sha256sum -c）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
