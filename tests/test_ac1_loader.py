"""AC1：模板通过加载器校验。

正向：模板文件本身能被 load_template 解析，槽位与约束齐全。
反向：故意破坏 front-matter（缺字段、非法 YAML、槽位引用不一致）时必须抛异常，
      否则「校验」只是摆设。
"""

from __future__ import annotations

import pytest

from app.prompts.loader import (
    REQUIRED_FIELDS,
    TemplateError,
    load_template,
    render_prompt,
)


def test_template_loads_ok(template):
    assert template.feature_code == "ops.copy.xiaohongshu"
    assert template.version == "v1"
    assert [s.name for s in template.required_slots] == [
        "activity_name",
        "activity_date",
        "venue",
        "audience",
        "highlights",
    ]
    assert template.constraints.title_candidates == 3
    assert template.constraints.title_max_chars == 20
    assert template.constraints.body_min_chars == 300
    assert template.constraints.body_max_chars == 800
    assert template.constraints.emoji_max == 8
    assert template.constraints.required_cta == "通过官方小程序搜索报名"
    assert template.constraints.review_level == "L2"


def test_template_body_mentions_every_required_field(template):
    for key in REQUIRED_FIELDS:
        assert key in template.raw_front_matter


def test_render_replaces_all_slots(template, sample_inputs):
    values = sample_inputs[0]
    rendered = render_prompt(template, values)
    assert values["activity_name"] in rendered
    assert values["venue"] in rendered
    assert "{{" not in rendered


def test_render_requires_mandatory_slot(template, sample_inputs):
    values = dict(sample_inputs[0])
    values.pop("activity_name")
    with pytest.raises(TemplateError) as exc:
        render_prompt(template, values)
    assert "activity_name" in str(exc.value)


def test_missing_front_matter_is_rejected(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text("# 没有 front-matter\n", encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "missing_front_matter"


def test_unknown_front_matter_field_is_rejected(tmp_path, template):
    raw = template.path.read_text(encoding="utf-8")
    broken = raw.replace("feature_code:", "feature_code_typo:", 1)
    bad = tmp_path / "broken.md"
    bad.write_text(broken, encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "missing_field"


def test_invalid_yaml_is_rejected(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text("---\nfeature_code: [unclosed\n---\nbody\n", encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "invalid_yaml"


def test_unknown_slot_reference_is_rejected(tmp_path, template):
    raw = template.path.read_text(encoding="utf-8")
    broken = raw.replace("{{activity_name}}", "{{not_declared_slot}}", 1)
    bad = tmp_path / "broken.md"
    bad.write_text(broken, encoding="utf-8")
    loaded = load_template(bad)
    with pytest.raises(TemplateError) as exc:
        render_prompt(loaded, {})
    assert exc.value.code == "unknown_slot"


def test_hook_types_must_match_title_candidates(tmp_path, template):
    """钩子类型数量必须等于标题候选数，否则无法一一对账。"""
    raw = template.path.read_text(encoding="utf-8")
    broken = raw.replace("  title_candidates: 3", "  title_candidates: 4")
    bad = tmp_path / "broken.md"
    bad.write_text(broken, encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "invalid_field"
    assert "一一对账" in str(exc.value)


def test_hook_type_without_criteria_is_rejected(tmp_path, template):
    """声明了钩子类型却一条判定依据都不给，加载器必须拒绝。"""
    raw = template.path.read_text(encoding="utf-8")
    broken = raw.replace(
        "      ends_with: [\"？\", \"?\"]\n"
        "      marks: [怎么, 如何, 为什么, 哪些, 是什么, 要不要, 是不是, 该不该, 吗]\n",
        "",
    )
    assert broken != raw
    bad = tmp_path / "broken.md"
    bad.write_text(broken, encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "invalid_field"
    assert "判定依据" in str(exc.value)


def test_hook_type_duplicate_priority_is_rejected(tmp_path, template):
    raw = template.path.read_text(encoding="utf-8")
    broken = raw.replace("      priority: 3", "      priority: 2")
    bad = tmp_path / "broken.md"
    bad.write_text(broken, encoding="utf-8")
    with pytest.raises(TemplateError) as exc:
        load_template(bad)
    assert exc.value.code == "invalid_field"
    assert "priority" in str(exc.value)
