"""AC4：样例输出中不含任何 URL。

正向：3 组样例的全文（标题 + 正文 + 标签 + 配图 + fee_text）里找不到任何 URL
      或引流话术。
反向：故意在正文里塞一个 URL 或引流话术，检查器必须报错。
"""

from __future__ import annotations

import copy

import pytest

from app.prompts import rules
from app.prompts.postcheck import NoteDraft

URL_SAMPLES = [
    "https://example.com/join",
    "http://member.example.cn/apply",
    "www.example.com",
    "example.com/activity",
    "xhslink.com/abc",
    # 后缀不在任何白名单里，靠结构式兜底命中
    "example.zz",
    "sub.example.museum",
    "a.b.c.io",
    "xxexample.zz/abc",
]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_persisted_sample_has_no_url(checker, persisted_outputs, index):
    draft = NoteDraft.from_dict(persisted_outputs[index]["draft"])
    report = checker.check(draft)
    url_item = next(i for i in report.items if i.id == "AC4-no-url")
    assert url_item.ok, url_item.msg
    assert rules.find_urls(draft.full_text()) == []
    assert rules.find_link_instructions(draft.full_text()) == []


@pytest.mark.parametrize("index", [0, 1, 2])
def test_persisted_sample_file_text_has_no_url(persisted_outputs, index):
    """直接扫原始 JSON 文本，确认连字段名里都没混进链接。"""
    import json

    raw = json.dumps(persisted_outputs[index], ensure_ascii=False)
    assert rules.find_urls(raw) == []


@pytest.mark.parametrize("url", URL_SAMPLES)
def test_reverse_url_in_body_is_rejected(checker, good_draft, url):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body + "\n\n报名请看 " + url + " 这个页面。"
    report = checker.check(broken)
    assert not report.ok
    assert "AC4-no-url" in {i.id for i in report.errors}


def test_reverse_link_instruction_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.body = broken.body + "\n\n扫码进群领取资料。"
    report = checker.check(broken)
    assert "AC4-no-url" in {i.id for i in report.errors}


def test_reverse_url_in_hashtag_is_rejected(checker, good_draft):
    broken = copy.deepcopy(good_draft)
    broken.hashtags = broken.hashtags + ["#example.com"]
    report = checker.check(broken)
    assert not report.ok
    assert {"AC4-no-url", "hashtag-source"} & {i.id for i in report.errors}


def test_url_detector_catches_common_forms():
    assert rules.find_urls("见 https://a.cn/x 谢谢")
    assert rules.find_urls("见 www.b.com 谢谢")
    assert rules.find_urls("邮箱 me@d.example.com 谢谢")
    assert rules.find_urls("没有链接") == []


# ---------------------------------------------------------------------------
# 结构式判定：不依赖 TLD 白名单，靠「点分标签 + 纯字母后缀」+ 扩展名排除表
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["example.zz", "sub.example.museum", "a.b.c.io", "见 xxexample.zz/abc 谢谢"],
)
def test_structural_detector_catches_non_whitelisted_domains(text):
    """任意 2 位以上字母后缀都算域名，不再依赖后缀白名单。"""
    assert rules.find_urls(text)


@pytest.mark.parametrize(
    "text", ["v1.md", "app.py", "3.5", "1.2.3", "README.md", "docs/checks/postcheck.log"]
)
def test_structural_detector_skips_file_names_and_versions(text):
    """文件名与版本号不能被当成域名，否则正常的路径引用会被误报。"""
    assert rules.find_urls(text) == []


def test_domain_embedded_in_long_token_is_caught():
    """域名嵌在更长的串里也要被抓到，不能只匹配整词。"""
    hits = rules.find_urls("活动页xxexample.zz/abc")
    assert hits and "xxexample.zz/abc" in hits[0]


def test_structural_detector_is_not_whitelist_driven():
    """随便一个不存在的后缀也要命中——证明判定是结构式的，不是查表。"""
    for suffix in ("qqq", "zzz", "xyzw"):
        assert rules.find_urls(f"host.{suffix}"), suffix
