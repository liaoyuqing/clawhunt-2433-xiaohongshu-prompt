"""AC2：3 组样例输出经后置检查器检查无 error，标题均不超过 20 字。

正向：固化在 samples/outputs 的 3 份样例，逐条检查全部 ok，error 列表为空。
反向：故意破坏单点（标题超 20 字、标签池外标签、emoji 超限、正文超长、
      缺结尾引导、出现效果承诺、自造金额）时检查器必须报 error。
"""

from __future__ import annotations

import copy

import pytest

from app.prompts import rules
from app.prompts.postcheck import NoteDraft


def _error_ids(report):
    return {item.id for item in report.errors}


def test_three_samples_exist(persisted_outputs):
    assert len(persisted_outputs) == 3
    assert {p["sample_id"] for p in persisted_outputs} == {"S01", "S02", "S03"}


@pytest.mark.parametrize("index", [0, 1, 2])
def test_sample_has_no_errors(checker, persisted_outputs, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    report = checker.check(draft)
    assert report.errors == [], report.render()
    assert report.ok is True
    assert len(report.items) == 13


@pytest.mark.parametrize("index", [0, 1, 2])
def test_sample_titles_within_20_chars(checker, persisted_outputs, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    report = checker.check(draft)
    title_item = next(i for i in report.items if i.id == "AC2-title-length")
    assert title_item.ok
    for candidate in draft.title_candidates:
        assert len(candidate["text"]) <= 20
        assert title_item.detail["max"] == 20


@pytest.mark.parametrize("index", [0, 1, 2])
def test_persisted_check_matches_rerun(checker, persisted_outputs, index):
    """固化文件里的结论必须和现场重跑一致（防止样例与规则漂移）。"""
    persisted = persisted_outputs[index]
    draft = NoteDraft.from_dict(persisted["draft"])
    fresh = checker.check(draft)
    stored_ids = {c["id"]: c["ok"] for c in persisted["check"]["checks"]}
    fresh_ids = {c.id: c.ok for c in fresh.items}
    assert stored_ids == fresh_ids


def test_sample_is_l2_draft_pending_review(persisted_outputs):
    for payload in persisted_outputs:
        assert payload["draft"]["review_level"] == "L2"
        assert payload["draft"]["status"] == "draft_pending_review"
        assert payload["review_queue_id"].startswith("rq-")


# --------------------------------------------------------------------------
# 反向对照：单点破坏必须被抓出来
# --------------------------------------------------------------------------


def test_reverse_title_over_20_chars_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[1]["text"] = "这是一个明显超过二十个字符上限的标题用来触发检查"
    report = checker.check(broken)
    assert not report.ok
    assert "AC2-title-length" in _error_ids(report)


def test_reverse_title_with_punct_21_without_20_is_rejected(checker, good_draft):
    """反向对照（含标点口径单独生效）：含标点 21 字、不含标点 20 字。

    这种标题只在「按字符截断」的发布端超限，中文写作口径下刚好卡线；
    检查器必须按交集判定，因此要报 error。
    """
    broken = copy.deepcopy(good_draft)
    text = "会员空间平台年度活动现场直击回顾精彩瞬间" + "？"  # 20 汉字 + 1 问号
    assert rules.count_chars(text) == 21
    assert rules.count_chars_excluding_punct(text) == 20
    broken.title_candidates[1]["text"] = text
    report = checker.check(broken)
    assert not report.ok
    assert "AC2-title-length" in _error_ids(report)
    item = next(i for i in report.items if i.id == "AC2-title-length")
    assert item.detail["lengths_with_punct"][1] == 21
    assert item.detail["lengths_without_punct"][1] == 20


def test_reverse_title_both_scopes_over_20_is_rejected(checker, good_draft):
    """反向对照（两种口径同时超限）：含标点与不含标点都 > 20。"""
    broken = copy.deepcopy(good_draft)
    text = "会员空间平台年度活动现场直击回顾精彩瞬间继续" + "？"  # 22 汉字 + 1 问号
    assert rules.count_chars(text) == 23
    assert rules.count_chars_excluding_punct(text) == 22
    broken.title_candidates[2]["text"] = text
    report = checker.check(broken)
    assert not report.ok
    assert "AC2-title-length" in _error_ids(report)


def test_excluding_punct_never_exceeds_with_punct():
    """不含标点口径是含标点口径的下界：排除字符只会让数变小。

    这条不变量说明「含标点 20、不含标点 21」在数学上不可能出现，
    所以双口径的反向对照只需覆盖「含标点超限 / 两种都超限」两种形态。
    """
    samples = [
        "会员空间平台年度活动现场直击？",
        "3 个环节带你走完这场对接会！",
        "下班后的一场分享会",
        "会员空间平台的「年度」活动（第二场）",
        "",
    ]
    for text in samples:
        assert rules.count_chars_excluding_punct(text) <= rules.count_chars(text)


def test_title_length_message_reports_both_scopes(checker, persisted_outputs):
    """通过时日志里必须同时给出两种口径的数，评审可自行复核。"""
    draft = NoteDraft.from_dict(persisted_outputs[0]["draft"])
    item = next(i for i in checker.check(draft).items if i.id == "AC2-title-length")
    assert item.ok
    assert "含标点/不含标点" in item.msg
    assert len(item.detail["lengths_with_punct"]) == 3
    assert len(item.detail["lengths_without_punct"]) == 3
    for w, wo in zip(
        item.detail["lengths_with_punct"],
        item.detail["lengths_without_punct"],
        strict=True,
    ):
        assert wo <= w <= 20


def test_reverse_title_count_not_three_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.title_candidates.pop()
    report = checker.check(broken)
    assert "AC2-title-count" in _error_ids(report)


def test_reverse_missing_hook_type_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.title_candidates[0]["hook"] = "number"
    report = checker.check(broken)
    assert "AC3-hook-coverage" in _error_ids(report)


def test_reverse_hashtag_outside_pool_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.hashtags = broken.hashtags + ["#完全无关的蹭热点标签"]
    report = checker.check(broken)
    assert "hashtag-source" in _error_ids(report)


def test_reverse_hashtag_too_few_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.hashtags = broken.hashtags[:2]
    report = checker.check(broken)
    assert "hashtag-count" in _error_ids(report)


def test_reverse_emoji_over_limit_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body + "\n\n🎉🎉🎉🎉🎉🎉🎉🎉🎉"
    report = checker.check(broken)
    assert "emoji-limit" in _error_ids(report)


def test_reverse_body_too_short_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = "太短了。通过官方小程序搜索报名。"
    report = checker.check(broken)
    assert "body-length" in _error_ids(report)


def test_reverse_body_too_many_points_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = "\n\n".join(["分点" + str(i) for i in range(9)])
    report = checker.check(broken)
    assert "body-points" in _error_ids(report)


def test_reverse_image_suggestion_with_logo_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.image_suggestions[0] = "画面里放会员企业的 logo 墙"
    report = checker.check(broken)
    assert "image-forbidden-terms" in _error_ids(report)


def test_reverse_image_suggestion_with_portrait_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.image_suggestions[1] = "嘉宾正面人像特写"
    report = checker.check(broken)
    assert "image-forbidden-terms" in _error_ids(report)


def test_reverse_missing_cta_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body.replace("通过官方小程序搜索报名", "欢迎大家来参加")
    report = checker.check(broken)
    assert "closing-cta" in _error_ids(report)


def test_reverse_effect_promise_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body + "\n\n本场活动保证对接成功。"
    report = checker.check(broken)
    assert "no-effect-promise" in _error_ids(report)


def test_reverse_self_computed_amount_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body + "\n\n合计费用 980 元。"
    report = checker.check(broken)
    assert "fee-verbatim" in _error_ids(report)


def test_reverse_fee_text_rewritten_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.fee_text = "会员专享免费，需提前报名"
    broken.body = broken.body.replace("会员专享免费，需提前报名", "免费")
    report = checker.check(broken)
    assert "fee-verbatim" in _error_ids(report)


def test_reverse_published_instead_of_draft_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.status = "published"
    report = checker.check(broken)
    assert "review-level" in _error_ids(report)
