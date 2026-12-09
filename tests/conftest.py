"""pytest 公共 fixture。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_settings  # noqa: E402
from app.prompts.loader import load_template  # noqa: E402
from app.prompts.postcheck import (  # noqa: E402
    NoteDraft,
    PostChecker,
    all_pool_hashtags,
    load_hashtag_pool,
)


@pytest.fixture(scope="session")
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture(scope="session")
def template(settings, project_root):
    return load_template(settings.template_path, root=project_root)


@pytest.fixture(scope="session")
def hook_spec(template):
    """模板声明的钩子判定规格（HookRule 列表）；测试与检查器读同一份。"""
    return template.constraints.hook_types


@pytest.fixture(scope="session")
def pool(settings):
    return load_hashtag_pool(settings.hashtag_pool_path)


@pytest.fixture(scope="session")
def checker(template, pool):
    return PostChecker(
        template,
        allowed_hashtags=all_pool_hashtags(pool),
        activity_keywords=pool["keywords"],
    )


@pytest.fixture(scope="session")
def sample_inputs(settings) -> list[dict]:
    from app.pipeline import load_inputs

    return load_inputs(settings.samples_dir)


@pytest.fixture(scope="session")
def persisted_outputs(settings) -> list[dict]:
    out_dir = settings.samples_dir / "outputs"
    files = sorted(out_dir.glob("*.json"))
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


@pytest.fixture()
def good_draft(checker, persisted_outputs) -> NoteDraft:
    """一份已知合规的草稿，反向对照用例在它上面做单点破坏。"""
    return NoteDraft.from_dict(persisted_outputs[0]["draft"])
