"""小红书活动笔记的写作规则与判定原语（纯逻辑，无 IO）。

本模块是加载器、后置检查器与模板共同引用的唯一判定口径，
所有阈值来自 app.prompts.loader 读到的模板 front-matter（constraints），
这里只提供计算函数，不内置业务阈值。

术语口径（与 docs/WRITING-RULES.md 一致）：
- 「字数」有两种口径，标题上限**两种都要满足**（取交集）：
  - 含标点口径 count_chars()：去掉空白字符后的字符数，标点与符号计入。
    对应「平台按字符数截断」的实现。
  - 不含标点口径 count_chars_excluding_punct()：在上一口径基础上再排除
    Unicode 的 P*（标点）与 Z*（分隔符）类别，对应「中文写作习惯里的字数」。
  之所以两种都判：发布端到底按哪种口径算字数并不确定，取交集才能保证
  不论平台怎么数都不超限。
- 「emoji 数」= 文本中图形符号类码位出现的次数；变体选择符(FE0F)、
  连接符(200D)、肤色修饰符(1F3FB-1F3FF) 不单独计数，区域指示符两两合成一个。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

# --------------------------------------------------------------------------
# 文本度量
# --------------------------------------------------------------------------


def count_chars(text: str) -> int:
    """含标点口径的字数。

    只排除空白字符（Unicode Zs/Zl/Zp 里 isspace() 为真的那些），
    汉字、字母、数字、emoji、标点符号**全部计入**。
    这是「按字符截断」型发布端的口径。
    """
    return sum(1 for ch in text if not ch.isspace())


def count_chars_excluding_punct(text: str) -> int:
    """不含标点口径的字数。

    在 count_chars() 的基础上再排除 Unicode 类别 P*（标点）与 Z*（分隔符），
    其余字符（汉字、字母、数字、emoji、符号）计入。
    这是「中文写作习惯」里说的字数，也是多数编辑器的统计方式。
    """
    return sum(
        1
        for ch in text
        if not ch.isspace() and unicodedata.category(ch)[0] not in ("P", "Z")
    )


def count_spaces(text: str) -> int:
    return sum(1 for ch in text if ch.isspace())


#: emoji 图形符号码位区间（含常用符号区与补充区）。
EMOJI_RANGES: tuple[tuple[int, int], ...] = (
    (0x1F000, 0x1FAFF),  # 麻将、扑克、杂项图形、 emoticon、补充符号
    (0x2600, 0x27BF),   # 杂项符号与 dingbats
    (0x2B00, 0x2BFF),   # 箭头与几何图形补充
)

#: 区域指示符（国旗），两个合成一个。
REGIONAL_INDICATOR: tuple[tuple[int, int], ...] = ((0x1F1E6, 0x1F1FF),)
#: 肤色修饰符，不单独计数。
SKIN_TONE: tuple[tuple[int, int], ...] = ((0x1F3FB, 0x1F3FF),)
#: 变体选择符与连接符，不计数。
ZERO_WIDTH: tuple[tuple[int, int], ...] = ((0xFE0E, 0xFE0F), (0x200D, 0x200D))


def _in_ranges(cp: int, ranges: Iterable[tuple[int, int]]) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def count_emoji(text: str) -> int:
    """统计 emoji 个数（按上面的口径）。"""
    total = 0
    prev_regional = False
    for ch in text:
        cp = ord(ch)
        if _in_ranges(cp, ZERO_WIDTH):
            continue
        if _in_ranges(cp, SKIN_TONE):
            continue
        if _in_ranges(cp, REGIONAL_INDICATOR):
            if not prev_regional:
                total += 1
            prev_regional = True
            continue
        prev_regional = False
        if _in_ranges(cp, EMOJI_RANGES):
            total += 1
    return total


# --------------------------------------------------------------------------
# URL 与链接检测
# --------------------------------------------------------------------------

#: 出现即判定为「含链接」的表述（正文禁止出现链接与引流话术）。
LINK_INSTRUCTION_TERMS: tuple[str, ...] = (
    "链接",
    "二维码",
    "扫码",
    "复制打开",
    "点击进入",
    "戳链接",
    "主页链接",
)

#: URL 形态。域名后缀表取常见公开后缀，避免把业务编号误判成域名。
_URL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(?:https?|ftp|file|ws|wss|sftp)://"),
    re.compile(r"(?i)\bwww\.[a-z0-9-]+(?:\.[a-z0-9-]+)+"),
    re.compile(
        r"(?i)\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\."
        r"(?:com|cn|net|org|io|co|me|app|dev|top|xyz|club|site|link|shop|"
        r"store|vip|tech|info|online|space|pro|biz|gov|edu)(?:/\S*)?\b"
    ),
    re.compile(r"(?i)\bxhslink\.com\b"),
    re.compile(r"(?i)\b[a-z0-9-]+\.(?:cn|com|net|org)(?:/\S*)?"),
)


def find_urls(text: str) -> list[str]:
    """返回文本中命中的 URL 片段（去重、保持出现顺序）。"""
    hits: list[str] = []
    for pattern in _URL_PATTERNS:
        for match in pattern.finditer(text):
            frag = match.group(0).strip()
            if frag and frag not in hits:
                hits.append(frag)
    return hits


def find_link_instructions(text: str) -> list[str]:
    """返回文本中命中的引流话术（链接、二维码等）。"""
    hits: list[str] = []
    for term in LINK_INSTRUCTION_TERMS:
        if term in text and term not in hits:
            hits.append(term)
    return hits


# --------------------------------------------------------------------------
# 钩子类型判定
# --------------------------------------------------------------------------

HOOK_QUESTION = "question"
HOOK_NUMBER = "number"
HOOK_SCENE = "scene"

HOOK_TYPES: tuple[str, ...] = (HOOK_QUESTION, HOOK_NUMBER, HOOK_SCENE)

HOOK_LABELS: dict[str, str] = {
    HOOK_QUESTION: "提问式",
    HOOK_NUMBER: "数字式",
    HOOK_SCENE: "场景式",
}

#: 提问式证据：疑问标点或疑问词。
QUESTION_MARKS: tuple[str, ...] = (
    "？",
    "?",
    "吗",
    "怎么",
    "如何",
    "为什么",
    "哪些",
    "是什么",
    "要不要",
    "是不是",
    "该不该",
)

#: 数字式证据：阿拉伯数字，或中文数字（2-10）加量词。
#: 刻意不把「一」算进来：「一次讲清」「一个分享」里的「一」是序数不是数量，
#: 把它当数字证据会让提问式标题被误判成数字式。
NUMBER_ARABIC = re.compile(r"[0-9]")
NUMBER_CHINESE = re.compile(
    r"[二三四五六七八九十两]\s*[个次步条位天年月周分钟小时部分大类项招场种款份台家]"
)

#: 场景式证据：常见时间/处境场景词。
SCENE_MARKS: tuple[str, ...] = (
    "下班",
    "周末",
    "午后",
    "午休",
    "通勤",
    "第一次",
    "刚开始",
    "刚加入",
    "新会员",
    "加班",
    "早八",
    "出差",
    "手头",
    "空闲",
    "下班后",
    "临时",
    "临时起意",
)


def hook_evidence(hook_type: str, title: str) -> list[str]:
    """返回标题中支持该钩子类型的证据片段；空列表表示证据不足。"""
    evidence: list[str] = []
    if hook_type == HOOK_QUESTION:
        for mark in QUESTION_MARKS:
            if mark in title:
                evidence.append(mark)
    elif hook_type == HOOK_NUMBER:
        for match in NUMBER_ARABIC.finditer(title):
            evidence.append(match.group(0))
        for match in NUMBER_CHINESE.finditer(title):
            evidence.append(match.group(0))
    elif hook_type == HOOK_SCENE:
        for mark in SCENE_MARKS:
            if mark in title:
                evidence.append(mark)
    return evidence


# --------------------------------------------------------------------------
# 承诺与费用判定
# --------------------------------------------------------------------------

#: 效果承诺词。命中即判为不合规（工单明确禁止承诺效果）。
PROMISE_TERMS: tuple[str, ...] = (
    "保证",
    "承诺",
    "确保",
    "必然",
    "一定能",
    "必定",
    "百分百",
    "100%",
    "必成",
    "包过",
    "稳赚",
    "包对接成功",
    "保证对接成功",
    "无效退款",
)

#: 金额表达。费用只能原样引用 fee_text，模型不得自行算钱。
_AMOUNT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"[￥¥]\s*[0-9]"),
    re.compile(r"[0-9][0-9,.]*\s*(?:元|块|人民币|元/人|元/位)"),
    re.compile(r"(?:合计|总计|共计|费用为|价格是|收费为|定价为)\s*[0-9]"),
)


def find_promise_terms(text: str) -> list[str]:
    return [term for term in PROMISE_TERMS if term in text]


def find_amounts(text: str) -> list[str]:
    """返回文本中的金额表达片段。"""
    hits: list[str] = []
    for pattern in _AMOUNT_PATTERNS:
        for match in pattern.finditer(text):
            frag = match.group(0).strip()
            if frag and frag not in hits:
                hits.append(frag)
    return hits


def strip_occurrences(text: str, needle: str) -> str:
    """把 needle 的所有出现位置替换为空串（用于把 fee_text 原文排除在金额扫描之外）。"""
    if not needle:
        return text
    return text.replace(needle, "")


# --------------------------------------------------------------------------
# 配图建议禁用词
# --------------------------------------------------------------------------

#: 配图建议里不得出现的词：企业 logo、商标、未经授权的人像。
FORBIDDEN_IMAGE_TERMS: tuple[str, ...] = (
    "logo",
    "商标",
    "标识",
    "徽标",
    "人像",
    "肖像",
    "人脸",
    "特写脸",
    "明星",
    "网红",
    "真人出镜",
    "代言",
)


def find_forbidden_image_terms(text: str) -> list[str]:
    """返回配图建议中命中的禁用词（英文不区分大小写）。"""
    lowered = text.lower()
    hits: list[str] = []
    for term in FORBIDDEN_IMAGE_TERMS:
        if term.lower() in lowered and term not in hits:
            hits.append(term)
    return hits


# --------------------------------------------------------------------------
# 结尾引导
# --------------------------------------------------------------------------

#: 结尾引导必须原样出现的短语。
REQUIRED_CTA = "通过官方小程序搜索报名"
