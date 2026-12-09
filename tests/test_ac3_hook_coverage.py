"""AC3：3 组样例的标题候选分别覆盖提问式、数字式、场景式。

判定链路是「模板定义 → 机器分类 → 标签对账」：
钩子的词表与优先级写在模板 front-matter 的 constraints.hook_types 里，
classify_hook() 按模板 spec 算出每个标题实际属于哪种钩子，
样例里的 hook 字段只用来和计算结果对账，不参与判定。
人工核对表在 docs/AC3-HOOK-MANUAL-CHECK.md，机器结论与人工表口径一致。
"""

from __future__ import annotations

import copy
import dataclasses
import re

import pytest

from app.prompts import rules
from app.prompts.loader import load_template
from app.prompts.postcheck import NoteDraft


def _computed(draft, spec):
    return [rules.classify_hook(c["text"], spec) for c in draft.title_candidates]


def _error_ids(report):
    return [item.id for item in report.errors]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_hooks_are_exactly_three_kinds(checker, persisted_outputs, hook_spec, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    declared = [c["hook"] for c in draft.title_candidates]
    assert declared == [rule.name for rule in hook_spec]
    report = checker.check(draft)
    item = next(i for i in report.items if i.id == "AC3-hook-coverage")
    assert item.ok, item.msg
    assert item.detail["declared"] == declared
    assert item.detail["computed"] == [[name] for name in declared]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_each_title_classifies_to_exactly_one_type(persisted_outputs, hook_spec, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    for candidate, hits in zip(draft.title_candidates, _computed(draft, hook_spec), strict=True):
        assert len(hits) == 1, f"{candidate['text']} 命中 {hits}"
        assert hits[0] == candidate["hook"]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_each_title_has_literal_evidence(persisted_outputs, hook_spec, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    by_name = {rule.name: rule for rule in hook_spec}
    for candidate in draft.title_candidates:
        evidence = rules.hook_evidence(by_name[candidate["hook"]], candidate["text"])
        assert evidence, f"{candidate['hook']} 标题缺少字面证据: {candidate['text']}"


def test_question_rule_comes_from_template(hook_spec):
    question = next(rule for rule in hook_spec if rule.name == "question")
    assert "？" in question.ends_with
    assert rules.classify_hook("怎么报名？流程一次讲清", hook_spec) == ["question"]
    assert rules.classify_hook("活动要不要预约", hook_spec) == ["question"]


def test_number_rule_comes_from_template(hook_spec):
    number = next(rule for rule in hook_spec if rule.name == "number")
    assert number.leading_digits is True
    assert rules.classify_hook("3个环节讲清流程", hook_spec) == ["number"]
    assert rules.classify_hook("五个要点一次说完", hook_spec) == ["number"]


def test_scene_rule_comes_from_template(hook_spec):
    scene = next(rule for rule in hook_spec if rule.name == "scene")
    assert scene.marks, "场景式必须在模板里声明至少一个场景词"
    first_mark = scene.marks[0]
    assert rules.classify_hook(first_mark + "的开放日", hook_spec) == ["scene"]


def test_classify_returns_all_hits_in_priority_order(hook_spec):
    """同时像两种钩子时，classify_hook 返回全部命中，按 priority 升序。"""
    text = "3个环节讲清流程？"  # 以数字开头且以问号收尾
    assert rules.classify_hook(text, hook_spec) == ["question", "number"]


# --------------------------------------------------------------------------
# 模板驱动：改模板 spec 就改结论，代码里没有硬编码词表
# --------------------------------------------------------------------------


def test_removing_scene_mark_from_spec_changes_classification(hook_spec):
    """把 scene 的词表清空后，同一个标题就不再被判为场景式。"""
    text = "下班后来活动现场还能聊什么"
    assert rules.classify_hook(text, hook_spec) == ["scene"]
    stripped = tuple(
        dataclasses.replace(rule, marks=()) if rule.name == "scene" else rule
        for rule in hook_spec
    )
    assert rules.classify_hook(text, stripped) == []


def test_editing_template_file_changes_classification(project_root, tmp_path, settings):
    """直接改模板文件里的 spec，重新加载后同一标题的结论随之改变。"""
    source = (project_root / "prompts" / "ops" / "copy_xiaohongshu" / "v1.md").read_text(
        encoding="utf-8"
    )
    text = "下班后来活动现场还能聊什么"
    original = load_template(settings.template_path, root=project_root)
    assert rules.classify_hook(text, original.constraints.hook_types) == ["scene"]

    scene = next(r for r in original.constraints.hook_types if r.name == "scene")
    hit = next(m for m in scene.marks if m in text)
    patched = source.replace(hit + ", ", "", 1)  # 从模板里删掉唯一命中的那个词
    assert patched != source
    tmp = tmp_path / "v1.md"
    tmp.write_text(patched, encoding="utf-8")
    reloaded = load_template(tmp, root=tmp_path)
    assert rules.classify_hook(text, reloaded.constraints.hook_types) == []


def test_rules_module_has_no_hardcoded_hook_vocabulary(project_root):
    """rules.py 里不应出现任何具体场景词或疑问词，词表归模板所有。"""
    source = (project_root / "app" / "prompts" / "rules.py").read_text(encoding="utf-8")
    for word in ("下班后", "周末", "通勤", "怎么", "为什么", "哪些"):
        assert word not in source, f"rules.py 仍硬编码钩子词 {word!r}"


# --------------------------------------------------------------------------
# 反向对照：三种失败形态都必须被抓出来
# --------------------------------------------------------------------------


def test_reverse_zero_hit_title_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[2]["text"] = "会员空间平台年度活动回顾"
    report = checker.check(broken)
    assert not report.ok
    assert "AC3-hook-coverage" in _error_ids(report)
    item = next(i for i in report.errors if i.id == "AC3-hook-coverage")
    assert "零命中" in item.msg


def test_reverse_multi_hit_title_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[0]["text"] = "3个环节讲清流程？"  # 数字开头且问号收尾
    report = checker.check(broken)
    assert not report.ok
    assert "AC3-hook-coverage" in _error_ids(report)
    item = next(i for i in report.errors if i.id == "AC3-hook-coverage")
    assert "多命中" in item.msg


def test_reverse_declared_label_mismatch_is_rejected(checker, good_draft):
    """标题内容不变，只把标签贴错，也必须报错——标签不能替代判定。"""
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[1]["hook"] = "scene"
    report = checker.check(broken)
    assert not report.ok
    assert "AC3-hook-coverage" in _error_ids(report)
    item = next(i for i in report.errors if i.id == "AC3-hook-coverage")
    assert "不一致" in item.msg


def test_reverse_duplicate_hook_types_is_rejected(checker, good_draft):
    """两个标题都声明 question、缺 scene：整组分类覆盖不全。"""
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[2] = copy.deepcopy(broken.title_candidates[0])
    report = checker.check(broken)
    assert not report.ok
    assert "AC3-hook-coverage" in _error_ids(report)


def test_manual_check_table_covers_all_samples(project_root):
    """人工核对表必须与样例同步：样例数、三种钩子、计算分类列都要在表里。"""
    table = (project_root / "docs" / "AC3-HOOK-MANUAL-CHECK.md").read_text(encoding="utf-8")
    assert table.count("| S0") == 3
    assert "提问式" in table and "数字式" in table and "场景式" in table
    assert "计算分类" in table


def test_manual_check_table_lists_every_title(persisted_outputs, project_root):
    table = (project_root / "docs" / "AC3-HOOK-MANUAL-CHECK.md").read_text(encoding="utf-8")
    for payload in persisted_outputs:
        for candidate in payload["draft"]["title_candidates"]:
            assert candidate["text"] in table, candidate["text"]


def test_numeral_pattern_allows_whitespace_between_digit_and_unit(hook_spec):
    """中文数字与量词之间允许空白：`三 个环节` 必须判为数字式。

    回归用：模板里 numeral_pattern 的 `\\s*` 曾被误写成 `s*`，
    带空格的写法命中不到、带字母 s 的怪串反而误命中。
    """
    assert rules.classify_hook("三 个环节讲清联合专场", hook_spec) == ["number"]
    assert rules.classify_hook("十 位分享人现场答疑", hook_spec) == ["number"]


def test_numeral_pattern_does_not_match_stray_letter_s(hook_spec):
    """`s*` 误命中回归：字母 s 不是量词分隔符，`三ss个环节` 不得判为数字式。"""
    assert rules.classify_hook("三ss个环节", hook_spec) == []
    assert rules.classify_hook("五sss个专场", hook_spec) == []


def test_numeral_pattern_regex_uses_backslash_escape(hook_spec):
    """模板里的分隔符必须是 `\\s`，不能是裸 `s`——裸 s 会既漏判又误判。"""
    rule = next(r for r in hook_spec if r.name == "number")
    re.compile(rule.numeral_pattern)
    assert "\\s" in rule.numeral_pattern
    assert not re.search(r"[^\\]s\*", rule.numeral_pattern)
