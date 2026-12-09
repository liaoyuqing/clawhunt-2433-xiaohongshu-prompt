"""生成仓库文件的 sha256 清单，供评审不用登录即可核对到字节。

用法：
    python scripts/manifest.py

产物：
    docs/checks/manifest.sha256   `<sha256>  <相对路径>`，可直接 sha256sum -c
    docs/checks/manifest-summary.log  每行「路径 / 字节数 / sha256 前 16 位」

文件来源优先用 git ls-files（已跟踪文件）；拿到的是一份没有 .git 的源码包时，
回退为目录遍历，并跳过缓存目录与清单自身，保证两种取法得到同一份文件集合。
文件数为 0 时直接报错退出，不覆盖已有清单。
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = PROJECT_ROOT / "docs" / "checks"


SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv", ".mypy_cache"}
# 清单自身的产物不参与哈希（否则每跑一次就会改一次自己的输入）。
SKIP_FILES = {
    "docs/checks/manifest.sha256",
    "docs/checks/manifest-summary.log",
    "docs/checks/manifest-build.log",
}


def _from_git() -> list[str]:
    """git 已跟踪的文件（相对路径，正斜杠）；不是 git 仓库时返回空列表。"""
    try:
        completed = subprocess.run(  # noqa: S603
            ["git", "ls-files"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
    except OSError:
        return []
    if completed.returncode != 0:
        return []
    return sorted(p for p in completed.stdout.splitlines() if p.strip())


def _from_walk() -> list[str]:
    """没有 .git 时的回退：遍历目录，跳过缓存目录。"""
    out: list[str] = []
    for path in PROJECT_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(PROJECT_ROOT).parts):
            continue
        out.append(path.relative_to(PROJECT_ROOT).as_posix())
    return sorted(out)


def tracked_files() -> list[str]:
    """仓库文件清单：优先 git ls-files，回退目录遍历。"""
    files = _from_git() or _from_walk()
    return [p for p in files if p not in SKIP_FILES]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    files = tracked_files()
    if not files:
        raise SystemExit("没有找到任何文件：请在仓库根目录运行（不要在没有源码的目录里跑）")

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
