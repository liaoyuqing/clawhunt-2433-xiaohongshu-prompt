"""小红书活动笔记的写作规则与判定原语（纯逻辑，无 IO）。

本模块是加载器、后置检查器与模板共同引用的唯一判定口径，
所有阈值来自 app.prompts.loader 读到的模板 front-matter（constraints），
这里只提供计算函数，不内置业务阈值。

钩子判定口径：三种钩子的词表、收尾符与优先级全部由模板 front-matter 的
constraints.hook_types 声明，本模块不内置任何疑问词或场景词，
hook_evidence()/classify_hook() 只按传入的 HookRule 规格计算。

术语口径（与 docs/WRITING-RULES.md 一致）：
- 「字数」有三种口径，标题上限**三种都要满足**（取最严）：
  - 码点·含标点 count_chars()：去掉空白后的字符数，标点与符号计入。
    对应「平台按字符数截断」的实现。
  - 码点·不含标点 count_chars_excluding_punct()：再排除 Unicode 的
    P*（标点）与 Z*（分隔符），对应多数编辑器的字数统计。
  - 词·不含标点 count_words_cjk()：连续 ASCII 字母/数字串整体算 1 个词
    （"20"、"AI" 各算 1），其余非空白非标点字符各算 1。对应中文语境下
    人读标题时的直觉，也是「20 字以内」最常被理解成的意思。
  之所以三种都判：发布端按哪种口径统计并不确定，而三种口径对含 ASCII 串的
  标题会给出不同答案（"20" 在码点口径是 2、在词口径是 1）。取最严才能保证
  无论平台按哪种方式统计都不超限，也不必为了迎合某一种口径把标题压得过短。
- 「emoji 数」= 文本中图形符号类码位出现的次数；变体选择符(FE0F)、
  连接符(200D)、肤色修饰符(1F3FB-1F3FF) 不单独计数，区域指示符两两合成一个。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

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


#: ASCII 字母/数字串：在「词」口径下整体算 1 个词（"20"、"AI" 各算 1）。
_ASCII_RUN = re.compile(r"[A-Za-z0-9]+")


def count_words_cjk(text: str) -> int:
    """词口径的字数（不含标点）。

    连续的 ASCII 字母/数字串整体算 **1** 个词——"20"、"AI"、"AIGC"、"2026"
    在中文语境里都是一个词，不是 2/2/4/4 个字；
    其余非空白、非标点字符（汉字、emoji、全角字符等）各算 1；标点与空白不计。
    这是人读标题时的直觉口径，也是「20 字以内」最常被理解成的意思。
    """
    total = 0
    pos = 0
    size = len(text)
    while pos < size:
        ch = text[pos]
        if ch.isascii() and ch.isalnum():
            pos += len(_ASCII_RUN.match(text, pos).group(0))
            total += 1
            continue
        pos += 1
        if ch.isspace() or unicodedata.category(ch)[0] in ("P", "Z"):
            continue
        total += 1
    return total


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

#: 文件扩展名：形似域名、实为文件名的后缀，命中即不算 URL。
#: 加这张表是为了让「结构式兜底」敢放开后缀——不靠白名单，靠排除法。
_FILE_EXTENSIONS: frozenset[str] = frozenset({
    "md", "py", "json", "yaml", "yml", "txt", "log", "toml", "lock", "cfg",
    "ini", "html", "css", "js", "ts", "png", "jpg", "jpeg", "svg", "csv",
})

#: 协议式：出现协议前缀即算 URL（最强特征）。
_URL_PROTOCOL = re.compile(r"(?i)(?:https?|ftp|file|ws|wss|sftp)://")

#: www 前缀式。
_URL_WWW = re.compile(r"(?i)\bwww\.[a-z0-9-]+(?:\.[a-z0-9-]+)+")

#: 结构式兜底：任意 2 位以上字母后缀都算域名，**不依赖后缀白名单**。
#: 域名 = 点分标签 + 纯字母后缀；可选端口与路径。
_URL_STRUCT = re.compile(
    r"(?i)(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:/\S*)?"
)

_URL_PATTERNS: tuple[re.Pattern[str], ...] = (_URL_PROTOCOL, _URL_WWW, _URL_STRUCT)


def _looks_like_file_name(fragment: str) -> bool:
    """判断命中的片段是不是「文件名」而不是域名（如 v1.md / app.py / 3.5）。"""
    host = fragment.split("/", 1)[0].split(":", 1)[0].lower()
    if "." not in host:
        return False
    return host.rsplit(".", 1)[1] in _FILE_EXTENSIONS


def find_urls(text: str) -> list[str]:
    """返回文本中命中的 URL 片段（去重、保持出现顺序）。

    两条腿：协议式 / www 式无条件命中；结构式命中后还要过一遍扩展名排除表，
    避免把 v1.md、app.py 这类文件名当成域名。
    """
    hits: list[str] = []
    for pattern in _URL_PATTERNS:
        for match in pattern.finditer(text):
            frag = match.group(0).strip()
            if not frag or frag in hits:
                continue
            if pattern is _URL_STRUCT and _looks_like_file_name(frag):
                continue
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
# 钩子类型判定（判定依据全部来自模板，本模块不内置任何词表）
#
# 三种钩子的词表、收尾符、优先级都写在模板 front-matter 的
# constraints.hook_types 里，loader 解析成 HookRule 传进来；
# 这里只提供「按规格算证据 / 按规格算分类」的计算函数。
# 改模板即改结论，代码里搜不到任何一个具体场景词或疑问词。
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class HookRule:
    """一种钩子类型的判定规格，来自模板 constraints.hook_types 的单个条目。

    字段含义：
    - ends_with：标题以其中任一字符串收尾即命中（问号收尾这类强特征）。
    - marks：标题中出现任一子串即命中（疑问词、场景状语这类弱特征）。
    - leading_digits：标题以阿拉伯数字开头即命中。
    - numeral_pattern：正则，命中即算数字式（中文数字 + 量词）。
    - priority：命中多个类型时的取舍顺序，数字小的优先。
    """

    name: str
    label: str
    priority: int
    ends_with: tuple[str, ...] = ()
    marks: tuple[str, ...] = ()
    leading_digits: bool = False
    numeral_pattern: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "priority": self.priority,
            "ends_with": list(self.ends_with),
            "marks": list(self.marks),
            "leading_digits": self.leading_digits,
            "numeral_pattern": self.numeral_pattern,
        }


def hook_evidence(rule: HookRule, title: str) -> list[str]:
    """返回标题中命中该钩子规则的字面证据；空列表表示不命中。"""
    text = title.strip()
    evidence: list[str] = []
    for suffix in rule.ends_with:
        if text.endswith(suffix):
            evidence.append(suffix)
    for mark in rule.marks:
        if mark in text:
            evidence.append(mark)
    if rule.leading_digits:
        match = re.match(r"[0-9]+", text)
        if match:
            evidence.append(match.group(0))
    if rule.numeral_pattern:
        for match in re.finditer(rule.numeral_pattern, text):
            evidence.append(match.group(0))
    return evidence


def classify_hook(title: str, spec: Iterable[HookRule]) -> list[str]:
    """按模板 spec 计算标题**实际**属于哪几种钩子类型，按 priority 升序返回全部命中。

    互斥取舍规则：priority 数字小的优先，本模板里 question(1) > number(2) > scene(3)。
    这里返回全部命中而不只返回首个，是为了让检查器能对「一个标题同时像两种钩子」
    报错，而不是按优先级悄悄挑一个把问题盖住。
    """
    ordered = sorted(spec, key=lambda rule: (rule.priority, rule.name))
    return [rule.name for rule in ordered if hook_evidence(rule, title)]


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
