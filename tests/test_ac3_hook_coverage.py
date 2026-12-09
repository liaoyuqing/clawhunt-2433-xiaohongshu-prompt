"""AC3：3 组样例的标题候选分别覆盖提问式、数字式、场景式。

机器侧断言：每份样例的 3 个标题分别标注 question / number / scene，
且每个标题的字面证据能被规则函数识别（提问标点、数字、场景词）。
人工核对表在 docs/AC3-HOOK-MANUAL-CHECK.md，机器断言与人工表口径一致。
"""

from __future__ import annotations

import pytest

from app.prompts import rules
from app.prompts.postcheck import NoteDraft

EXPECTED = ["question", "number", "scene"]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_hooks_are_exactly_three_kinds(checker, persisted_outputs, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    hooks = [c["hook"] for c in draft.title_candidates]
    assert hooks == EXPECTED
    report = checker.check(draft)
    hook_item = next(i for i in report.items if i.id == "AC3-hook-coverage")
    assert hook_item.ok, hook_item.msg
    assert hook_item.detail["declared"] == EXPECTED


@pytest.mark.parametrize("index", [0, 1, 2])
def test_each_title_has_literal_evidence(persisted_outputs, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    for candidate in draft.title_candidates:
        evidence = rules.hook_evidence(candidate["hook"], candidate["text"])
        assert evidence, f"{candidate['hook']} 标题缺少字面证据: {candidate['text']}"


def test_question_hook_uses_question_mark():
    assert rules.hook_evidence("question", "怎么报名？流程一次讲清")
    assert rules.hook_evidence("question", "活动要不要预约")


def test_number_hook_uses_digit():
    assert rules.hook_evidence("number", "3个环节讲清流程")
    assert rules.hook_evidence("number", "五个要点一次说完")


def test_scene_hook_uses_scene_word():
    assert rules.hook_evidence("scene", "下班后来活动现场还能聊什么")
    assert rules.hook_evidence("scene", "周末下午的开放日")


def test_hook_evidence_is_empty_for_wrong_type():
    assert rules.hook_evidence("number", "怎么报名？流程一次讲清") == []
    assert rules.hook_evidence("question", "3个环节讲清流程") == []


def test_manual_check_table_covers_all_samples(project_root):
    """人工核对表必须与样例同步：样例数与标题文本都要在表里出现。"""
    table = (project_root / "docs" / "AC3-HOOK-MANUAL-CHECK.md").read_text(
        encoding="utf-8"
    )
    assert table.count("| S0") == 3
    assert "提问式" in table and "数字式" in table and "场景式" in table


def test_manual_check_table_lists_every_title(persisted_outputs, project_root):
    table = (project_root / "docs" / "AC3-HOOK-MANUAL-CHECK.md").read_text(
        encoding="utf-8"
    )
    for payload in persisted_outputs:
        for candidate in payload["draft"]["title_candidates"]:
            assert candidate["text"] in table, candidate["text"]
