"""提示词模板加载器：解析 front-matter、校验槽位与约束、渲染提示词正文。

模板文件结构（Markdown + YAML front-matter）：

    ---
    feature_code: ops.copy.xiaohongshu
    version: v1
    ...
    ---

    （模板正文，含任务说明、槽位说明、输出结构与写作规则）

加载器做三件事：
1. 解析 front-matter，缺字段或字段类型不对时抛 TemplateError（带明确原因）；
2. 校验输入槽位（inputs）与输出结构（output）声明是否自洽；
3. 把槽位值渲染进模板正文，得到可发给模型网关的提示词。

失败一律抛 TemplateError，消息里带上字段名与期望值，CLI 打印为 ERROR 行并以退出码 2 结束。
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.prompts import rules

REQUIRED_FIELDS: tuple[str, ...] = (
    "feature_code",
    "version",
    "inputs",
    "output",
    "constraints",
)

INPUT_REQUIRED_KEYS: tuple[str, ...] = ("name", "type", "required", "description")
OUTPUT_REQUIRED_KEYS: tuple[str, ...] = (
    "title_candidates",
    "body",
    "hashtags",
    "image_suggestions",
)

INPUT_TYPES: tuple[str, ...] = ("string", "string[]", "number", "integer", "boolean")

#: 标题字数的计数口径。
#: all_of_* = 码点含标点 / 码点不含标点 / 词（ASCII 串算 1）三种口径都要满足（取最严）。
COUNT_SCOPES: tuple[str, ...] = (
    "all_of_with_punct_excl_punct_and_words",
    "both_with_and_without_punct",
    "with_punct",
    "without_punct",
)

#: 缺省口径：最严的三口径全满足。
DEFAULT_TITLE_COUNT_SCOPE = "all_of_with_punct_excl_punct_and_words"

#: front-matter 里允许出现的非必填字段。
OPTIONAL_FIELDS: tuple[str, ...] = ("title", "notes", "changelog", "language")


class TemplateError(ValueError):
    """模板不合法；message 里带字段名与期望。"""

    def __init__(self, message: str, *, path: str, code: str = "invalid_template") -> None:
        super().__init__(f"{path}: {message}")
        self.message = message
        self.path = path
        self.code = code


@dataclass(frozen=True)
class InputSlot:
    """一个输入槽位的声明。"""

    name: str
    type: str
    required: bool
    description: str
    default: Any = None

    @property
    def has_default(self) -> bool:
        return self.default is not None


@dataclass(frozen=True)
class Constraints:
    """模板声明的硬约束；后置检查器直接复用这些阈值。"""

    title_candidates: int
    title_max_chars: int
    #: 标题字数的计数口径。all_of_with_punct_excl_punct_and_words 表示
    #: 码点含标点 / 码点不含标点 / 词三种口径都要满足，任一超限即判不通过。
    title_count_scope: str
    body_min_chars: int
    body_max_chars: int
    body_min_points: int
    body_max_points: int
    emoji_max: int
    hashtags_min: int
    hashtags_max: int
    image_suggestions_min: int
    image_suggestions_max: int
    required_cta: str
    hook_types: tuple[rules.HookRule, ...]
    review_level: str
    prohibit_promises: bool
    fee_verbatim: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "title_candidates": self.title_candidates,
            "title_max_chars": self.title_max_chars,
            "title_count_scope": self.title_count_scope,
            "body_min_chars": self.body_min_chars,
            "body_max_chars": self.body_max_chars,
            "body_min_points": self.body_min_points,
            "body_max_points": self.body_max_points,
            "emoji_max": self.emoji_max,
            "hashtags_min": self.hashtags_min,
            "hashtags_max": self.hashtags_max,
            "image_suggestions_min": self.image_suggestions_min,
            "image_suggestions_max": self.image_suggestions_max,
            "required_cta": self.required_cta,
            "hook_types": [rule.as_dict() for rule in self.hook_types],
            "review_level": self.review_level,
            "prohibit_promises": self.prohibit_promises,
            "fee_verbatim": self.fee_verbatim,
        }


@dataclass(frozen=True)
class Template:
    """一个已校验的模板。"""

    path: Path
    rel_path: str
    feature_code: str
    version: str
    slots: tuple[InputSlot, ...]
    output: dict[str, Any]
    constraints: Constraints
    body: str
    raw_front_matter: Mapping[str, Any] = field(default_factory=dict)

    @property
    def required_slots(self) -> tuple[InputSlot, ...]:
        return tuple(s for s in self.slots if s.required and not s.has_default)

    def slot(self, name: str) -> InputSlot:
        for s in self.slots:
            if s.name == name:
                return s
        raise TemplateError(
            f"模板没有名为 {name!r} 的输入槽位", path=self.rel_path, code="unknown_slot"
        )


# --------------------------------------------------------------------------
# 解析
# --------------------------------------------------------------------------


def _split_front_matter(text: str, *, path: str) -> tuple[dict[str, Any], str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized.startswith("\ufeff"):
        normalized = normalized[1:]
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        raise TemplateError(
            "文件必须以 --- 开头的 front-matter 开头",
            path=path,
            code="missing_front_matter",
        )
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing = index
            break
    if closing is None:
        raise TemplateError(
            "front-matter 没有被第二个 --- 行闭合",
            path=path,
            code="unclosed_front_matter",
        )
    header_text = "\n".join(lines[1:closing])
    body = "\n".join(lines[closing + 1 :])
    try:
        header = yaml.safe_load(header_text)
    except yaml.YAMLError as exc:
        raise TemplateError(
            f"front-matter 不是合法 YAML: {exc}",
            path=path,
            code="invalid_yaml",
        ) from exc
    if header is None:
        header = {}
    if not isinstance(header, dict):
        raise TemplateError(
            f"front-matter 必须是 YAML 映射, 实际是 {type(header).__name__}",
            path=path,
            code="invalid_yaml",
        )
    return header, body


def _require_mapping(value: Any, field_name: str, *, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TemplateError(
            f"字段 {field_name!r} 必须是映射, 实际是 {type(value).__name__}",
            path=path,
            code="invalid_field",
        )
    return value


def _require_int(
    value: Any, field_name: str, *, path: str, minimum: int | None = None
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TemplateError(
            f"字段 {field_name!r} 必须是整数, 实际是 {type(value).__name__}",
            path=path,
            code="invalid_field",
        )
    if minimum is not None and value < minimum:
        raise TemplateError(
            f"字段 {field_name!r} 必须 >= {minimum}, 实际是 {value}",
            path=path,
            code="invalid_field",
        )
    return value


def _parse_slots(raw: Any, *, path: str) -> tuple[InputSlot, ...]:
    if not isinstance(raw, list) or not raw:
        raise TemplateError(
            "字段 'inputs' 必须是非空列表",
            path=path,
            code="invalid_field",
        )
    slots: list[InputSlot] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        mapping = _require_mapping(item, f"inputs[{index}]", path=path)
        missing = [k for k in INPUT_REQUIRED_KEYS if k not in mapping]
        if missing:
            raise TemplateError(
                f"inputs[{index}] 缺少必填子字段: {', '.join(missing)}",
                path=path,
                code="missing_field",
            )
        unknown = [k for k in mapping if k not in INPUT_REQUIRED_KEYS + ("default",)]
        if unknown:
            raise TemplateError(
                f"inputs[{index}] 含未知子字段: {', '.join(sorted(unknown))}",
                path=path,
                code="unknown_field",
            )
        name = mapping["name"]
        if not isinstance(name, str) or not name.strip():
            raise TemplateError(
                f"inputs[{index}].name 必须是非空字符串",
                path=path,
                code="invalid_field",
            )
        if name in seen:
            raise TemplateError(
                f"输入槽位名重复: {name!r}",
                path=path,
                code="duplicate_slot",
            )
        seen.add(name)
        slot_type = mapping["type"]
        if slot_type not in INPUT_TYPES:
            raise TemplateError(
                f"inputs[{index}].type 必须是 {', '.join(INPUT_TYPES)} 之一, 实际是 {slot_type!r}",
                path=path,
                code="invalid_field",
            )
        required = mapping["required"]
        if not isinstance(required, bool):
            raise TemplateError(
                f"inputs[{index}].required 必须是布尔值",
                path=path,
                code="invalid_field",
            )
        description = mapping["description"]
        if not isinstance(description, str) or not description.strip():
            raise TemplateError(
                f"inputs[{index}].description 必须是非空字符串",
                path=path,
                code="invalid_field",
            )
        default = mapping.get("default")
        if required and default is None:
            pass
        elif default is not None:
            default = _coerce_default(default, slot_type, name, path=path)
        slots.append(
            InputSlot(
                name=name,
                type=slot_type,
                required=required,
                description=description,
                default=default,
            )
        )
    return tuple(slots)


def _coerce_default(default: Any, slot_type: str, name: str, *, path: str) -> Any:
    if slot_type == "string":
        if not isinstance(default, str):
            raise TemplateError(
                f"槽位 {name!r} 的 default 必须是字符串",
                path=path,
                code="invalid_field",
            )
        return default
    if slot_type == "string[]":
        if not isinstance(default, list) or not all(isinstance(x, str) for x in default):
            raise TemplateError(
                f"槽位 {name!r} 的 default 必须是字符串列表",
                path=path,
                code="invalid_field",
            )
        return list(default)
    if slot_type == "boolean":
        if not isinstance(default, bool):
            raise TemplateError(
                f"槽位 {name!r} 的 default 必须是布尔值",
                path=path,
                code="invalid_field",
            )
        return default
    if slot_type == "integer":
        if isinstance(default, bool) or not isinstance(default, int):
            raise TemplateError(
                f"槽位 {name!r} 的 default 必须是整数",
                path=path,
                code="invalid_field",
            )
        return default
    if slot_type == "number":
        if isinstance(default, bool) or not isinstance(default, (int, float)):
            raise TemplateError(
                f"槽位 {name!r} 的 default 必须是数字",
                path=path,
                code="invalid_field",
            )
        return default
    raise TemplateError(
        f"槽位 {name!r} 的类型 {slot_type!r} 无法识别", path=path, code="invalid_field"
    )


def _parse_hook_types(
    raw: Any, *, path: str, title_candidates: int
) -> tuple[rules.HookRule, ...]:
    """把 constraints.hook_types 解析成 HookRule 规格列表。

    每条必须是映射，且 name/label/priority 齐备、至少声明一条判定依据
    （ends_with / marks / leading_digits / numeral_pattern 之一）。
    类型数量必须等于标题候选数——「每个标题各覆盖一种钩子」是结构约束，
    数量对不上时无法一一对账，直接判模板不合法。
    """
    if not isinstance(raw, list) or not raw:
        raise TemplateError(
            "constraints.hook_types 必须是非空列表",
            path=path,
            code="invalid_field",
        )
    if len(raw) != title_candidates:
        raise TemplateError(
            f"constraints.hook_types 有 {len(raw)} 种钩子，但 title_candidates 是 "
            f"{title_candidates} 个标题；两者必须相等才能一一对账",
            path=path,
            code="invalid_field",
        )
    rules_out: list[rules.HookRule] = []
    seen_names: set[str] = set()
    for idx, item in enumerate(raw):
        where = f"constraints.hook_types[{idx}]"
        if not isinstance(item, Mapping):
            raise TemplateError(
                f"{where} 必须是映射（含 name/label/priority 与判定依据），"
                f"实际是 {type(item).__name__}",
                path=path,
                code="invalid_field",
            )
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise TemplateError(f"{where}.name 必须是非空字符串", path=path, code="invalid_field")
        name = name.strip()
        if name in seen_names:
            raise TemplateError(
                f"{where}.name 重复: {name!r}", path=path, code="invalid_field"
            )
        seen_names.add(name)
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            raise TemplateError(f"{where}.label 必须是非空字符串", path=path, code="invalid_field")
        priority = _require_int(item.get("priority"), f"{where}.priority", path=path, minimum=1)
        ends_with = _require_str_tuple(item.get("ends_with", []), f"{where}.ends_with", path=path)
        marks = _require_str_tuple(item.get("marks", []), f"{where}.marks", path=path)
        leading_digits = item.get("leading_digits", False)
        if not isinstance(leading_digits, bool):
            raise TemplateError(
                f"{where}.leading_digits 必须是布尔值", path=path, code="invalid_field"
            )
        numeral = item.get("numeral_pattern", "")
        if not isinstance(numeral, str):
            raise TemplateError(
                f"{where}.numeral_pattern 必须是字符串", path=path, code="invalid_field"
            )
        if numeral:
            try:
                re.compile(numeral)
            except re.error as exc:
                raise TemplateError(
                    f"{where}.numeral_pattern 不是合法正则: {exc}",
                    path=path,
                    code="invalid_field",
                ) from exc
        if not (ends_with or marks or leading_digits or numeral):
            raise TemplateError(
                f"{where} 没有声明任何判定依据（ends_with/marks/leading_digits/"
                f"numeral_pattern 至少给一个）",
                path=path,
                code="invalid_field",
            )
        rules_out.append(
            rules.HookRule(
                name=name,
                label=label.strip(),
                priority=priority,
                ends_with=ends_with,
                marks=marks,
                leading_digits=leading_digits,
                numeral_pattern=numeral,
            )
        )
    priorities = [rule.priority for rule in rules_out]
    if len(set(priorities)) != len(priorities):
        raise TemplateError(
            f"constraints.hook_types 的 priority 有重复: {priorities}；"
            "优先级必须唯一，否则多命中时无法确定取舍顺序",
            path=path,
            code="invalid_field",
        )
    return tuple(rules_out)


def _require_str_tuple(raw: Any, label: str, *, path: str) -> tuple[str, ...]:
    """把 YAML 里的字符串列表解析成 tuple[str, ...]；允许缺省为空。"""
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        raise TemplateError(
            f"{label} 必须是字符串列表，实际是 {type(raw).__name__}",
            path=path,
            code="invalid_field",
        )
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise TemplateError(
                f"{label} 含空值或非字符串元素", path=path, code="invalid_field"
            )
        out.append(item.strip())
    return tuple(out)


def _parse_constraints(raw: Any, *, path: str) -> Constraints:
    mapping = _require_mapping(raw, "constraints", path=path)
    needed = (
        "title_candidates",
        "title_max_chars",
        "body_min_chars",
        "body_max_chars",
        "body_min_points",
        "body_max_points",
        "emoji_max",
        "hashtags_min",
        "hashtags_max",
        "image_suggestions_min",
        "image_suggestions_max",
        "required_cta",
        "hook_types",
        "review_level",
    )
    missing = [k for k in needed if k not in mapping]
    if missing:
        raise TemplateError(
            f"constraints 缺少必填子字段: {', '.join(missing)}",
            path=path,
            code="missing_field",
        )
    hook_types = _parse_hook_types(
        mapping["hook_types"],
        path=path,
        title_candidates=_require_int(
            mapping["title_candidates"], "constraints.title_candidates", path=path, minimum=1
        ),
    )
    required_cta = mapping["required_cta"]
    if not isinstance(required_cta, str) or not required_cta.strip():
        raise TemplateError(
            "constraints.required_cta 必须是非空字符串",
            path=path,
            code="invalid_field",
        )
    review_level = mapping["review_level"]
    if not isinstance(review_level, str) or not review_level.strip():
        raise TemplateError(
            "constraints.review_level 必须是非空字符串",
            path=path,
            code="invalid_field",
        )
    # 标题字数口径：缺省按最严的「三种都满足」，显式声明时只接受合法取值。
    scope = mapping.get("title_count_scope", DEFAULT_TITLE_COUNT_SCOPE)
    if not isinstance(scope, str) or scope not in COUNT_SCOPES:
        raise TemplateError(
            f"constraints.title_count_scope 取值非法: {scope!r}，合法值: "
            f"{', '.join(COUNT_SCOPES)}",
            path=path,
            code="invalid_field",
        )
    return Constraints(
        title_candidates=_require_int(
            mapping["title_candidates"], "constraints.title_candidates", path=path, minimum=1
        ),
        title_max_chars=_require_int(
            mapping["title_max_chars"], "constraints.title_max_chars", path=path, minimum=1
        ),
        title_count_scope=scope,
        body_min_chars=_require_int(
            mapping["body_min_chars"], "constraints.body_min_chars", path=path, minimum=0
        ),
        body_max_chars=_require_int(
            mapping["body_max_chars"], "constraints.body_max_chars", path=path, minimum=1
        ),
        body_min_points=_require_int(
            mapping["body_min_points"], "constraints.body_min_points", path=path, minimum=1
        ),
        body_max_points=_require_int(
            mapping["body_max_points"], "constraints.body_max_points", path=path, minimum=1
        ),
        emoji_max=_require_int(
            mapping["emoji_max"], "constraints.emoji_max", path=path, minimum=0
        ),
        hashtags_min=_require_int(
            mapping["hashtags_min"], "constraints.hashtags_min", path=path, minimum=0
        ),
        hashtags_max=_require_int(
            mapping["hashtags_max"], "constraints.hashtags_max", path=path, minimum=1
        ),
        image_suggestions_min=_require_int(
            mapping["image_suggestions_min"],
            "constraints.image_suggestions_min",
            path=path,
            minimum=0,
        ),
        image_suggestions_max=_require_int(
            mapping["image_suggestions_max"],
            "constraints.image_suggestions_max",
            path=path,
            minimum=1,
        ),
        required_cta=required_cta.strip(),
        hook_types=hook_types,
        review_level=review_level.strip(),
        prohibit_promises=bool(mapping.get("prohibit_promises", True)),
        fee_verbatim=bool(mapping.get("fee_verbatim", True)),
    )


def _parse_output(raw: Any, *, path: str) -> dict[str, Any]:
    mapping = _require_mapping(raw, "output", path=path)
    missing = [k for k in OUTPUT_REQUIRED_KEYS if k not in mapping]
    if missing:
        raise TemplateError(
            f"output 缺少必填子字段: {', '.join(missing)}",
            path=path,
            code="missing_field",
        )
    for key in OUTPUT_REQUIRED_KEYS:
        value = mapping[key]
        if not isinstance(value, str) or not value.strip():
            raise TemplateError(
                f"output.{key} 必须是非空字符串（字段名或说明）",
                path=path,
                code="invalid_field",
            )
    return dict(mapping)


def parse_template_text(text: str, *, path: str) -> tuple[dict[str, Any], str]:
    """拆分 front-matter 与正文（不校验字段）。"""
    return _split_front_matter(text, path=path)


def load_template(
    template_path: Path | str,
    *,
    root: Path | None = None,
) -> Template:
    """读取并校验一个模板文件；不合法时抛 TemplateError。"""
    path = Path(template_path)
    rel = path.name if root is None else _relative(path, root)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise TemplateError(
            f"模板文件不存在: {path}", path=rel, code="not_found"
        ) from exc
    except UnicodeDecodeError as exc:
        raise TemplateError(
            f"模板文件不是合法 UTF-8: {exc}", path=rel, code="encoding"
        ) from exc
    header, body = _split_front_matter(raw, path=rel)
    missing = [k for k in REQUIRED_FIELDS if k not in header]
    if missing:
        raise TemplateError(
            f"front-matter 缺少必填字段: {', '.join(missing)}",
            path=rel,
            code="missing_field",
        )
    unknown = [k for k in header if k not in REQUIRED_FIELDS + OPTIONAL_FIELDS]
    if unknown:
        raise TemplateError(
            f"front-matter 含未知字段: {', '.join(sorted(unknown))}; "
            f"允许字段: {', '.join(REQUIRED_FIELDS)}",
            path=rel,
            code="unknown_field",
        )
    feature_code = header["feature_code"]
    if not isinstance(feature_code, str) or not feature_code.strip():
        raise TemplateError(
            "front-matter.feature_code 必须是非空字符串",
            path=rel,
            code="invalid_field",
        )
    version = header["version"]
    if not isinstance(version, str) or not version.strip():
        raise TemplateError(
            "front-matter.version 必须是非空字符串",
            path=rel,
            code="invalid_field",
        )
    slots = _parse_slots(header["inputs"], path=rel)
    output = _parse_output(header["output"], path=rel)
    constraints = _parse_constraints(header["constraints"], path=rel)
    if not body.strip():
        raise TemplateError("模板正文为空", path=rel, code="empty_body")
    if constraints.body_min_chars > constraints.body_max_chars:
        raise TemplateError(
            "constraints.body_min_chars 不能大于 body_max_chars",
            path=rel,
            code="invalid_field",
        )
    if constraints.title_max_chars < 1:
        raise TemplateError(
            "constraints.title_max_chars 必须为正整数",
            path=rel,
            code="invalid_field",
        )
    return Template(
        path=path,
        rel_path=rel,
        feature_code=feature_code.strip(),
        version=version.strip(),
        slots=slots,
        output=output,
        constraints=constraints,
        body=body.strip(),
        raw_front_matter=header,
    )


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------

_SLOT_PATTERN = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def render_prompt(template: Template, values: Mapping[str, Any]) -> str:
    """把槽位值渲染进模板正文。

    - 必填槽位缺值时抛 TemplateError；
    - 未声明的槽位名出现在正文里时抛 TemplateError（模板与 inputs 不自洽）；
    - 可选槽位缺值时使用 default；再缺则渲染成空串并在返回文本末尾附说明。
    """
    known = {slot.name for slot in template.slots}
    used = set(_SLOT_PATTERN.findall(template.body))
    unknown = sorted(used - known)
    if unknown:
        raise TemplateError(
            f"模板正文引用了未声明的槽位: {', '.join(unknown)}",
            path=template.rel_path,
            code="unknown_slot",
        )

    resolved: dict[str, str] = {}
    for slot in template.slots:
        if slot.name in values and values[slot.name] is not None:
            value = values[slot.name]
        elif slot.has_default:
            value = slot.default
        elif slot.required:
            raise TemplateError(
                f"缺少必填槽位 {slot.name!r}",
                path=template.rel_path,
                code="missing_slot_value",
            )
        else:
            value = ""
        resolved[slot.name] = _stringify(value)

    rendered = _SLOT_PATTERN.sub(lambda m: resolved[m.group(1)], template.body)
    return rendered


def _stringify(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (list, tuple)):
        return "\n".join(f"- {item}" for item in value)
    return str(value)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _cli(argv: list[str] | None = None) -> int:
    import argparse
    import json

    from app.config import PROJECT_ROOT, load_settings

    parser = argparse.ArgumentParser(
        prog="python -m app.prompts.loader",
        description="校验提示词模板并打印结构化结果（退出码 0 成功 / 2 校验失败）。",
    )
    parser.add_argument("--check", action="store_true", help="只做校验并打印结果")
    parser.add_argument("--template", default=None, help="模板路径，默认取配置里的模板")
    parser.add_argument("--json", default=None, help="把结果写入 JSON 文件")
    parser.add_argument(
        "--values",
        default=None,
        help="槽位值 JSON 文件；给出时会额外渲染一次提示词并报告渲染结果",
    )
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    settings = load_settings()
    template_path = Path(args.template) if args.template else settings.template_path

    report: dict[str, Any] = {
        "template": str(template_path),
        "ok": False,
    }
    try:
        template = load_template(template_path, root=PROJECT_ROOT)
    except TemplateError as exc:
        report["error"] = {"code": exc.code, "message": exc.message, "path": exc.path}
        print(f"ERROR 模板校验失败: {exc}")
        _emit(report, args.json)
        return 2

    report["ok"] = True
    report["feature_code"] = template.feature_code
    report["version"] = template.version
    report["slots"] = [
        {
            "name": s.name,
            "type": s.type,
            "required": s.required,
            "has_default": s.has_default,
        }
        for s in template.slots
    ]
    report["required_slots"] = [s.name for s in template.required_slots]
    report["output"] = template.output
    report["constraints"] = template.constraints.as_dict()

    print(f"OK 模板校验通过: {template.rel_path}")
    print(f"   feature_code: {template.feature_code}   version: {template.version}")
    print(f"   输入槽位 {len(template.slots)} 个: " + ", ".join(s.name for s in template.slots))
    print("   必填槽位: " + ", ".join(s.name for s in template.required_slots))
    c = template.constraints
    print(
        f"   约束: 标题 {c.title_candidates} 个/<= {c.title_max_chars} 字; "
        f"正文 {c.body_min_chars}-{c.body_max_chars} 字/"
        f"{c.body_min_points}-{c.body_max_points} 分点; "
        f"emoji <= {c.emoji_max}; 标签 {c.hashtags_min}-{c.hashtags_max}; "
        f"配图 {c.image_suggestions_min}-{c.image_suggestions_max}; "
        f"结尾引导「{c.required_cta}」; 等级 {c.review_level}"
    )

    if args.values:
        values_path = Path(args.values)
        try:
            values = json.loads(values_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            report["ok"] = False
            report["error"] = {"code": "bad_values", "message": str(exc)}
            print(f"ERROR 槽位值读取失败: {exc}")
            _emit(report, args.json)
            return 2
        try:
            rendered = render_prompt(template, values)
        except TemplateError as exc:
            report["ok"] = False
            report["error"] = {"code": exc.code, "message": exc.message}
            print(f"ERROR 渲染失败: {exc}")
            _emit(report, args.json)
            return 2
        report["rendered_chars"] = len(rendered)
        report["rendered_preview"] = rendered[:200]
        print(f"   渲染成功: {len(rendered)} 字符")

    _emit(report, args.json)
    return 0


def _emit(report: dict[str, Any], out_path: str | None) -> None:
    if not out_path:
        return
    import json

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit(_cli())
