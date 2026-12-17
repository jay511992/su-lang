"""逐项比较界面支持库参考签名与当前 DUI 注册接口。"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model.component_events import event_definition
from model.form_events import FORM_EVENT_DEFINITIONS
from model.window_form import component_definitions
from modules.header_parser import HeaderParser
from modules.loader import ModuleLoader

REFERENCE = ROOT / "支持库" / "界面组件支持库"
COMMON_REFERENCE = REFERENCE.with_name("界面组件支持库-通用属性.txt")
_COMMON_PROPERTY = re.compile(r"^([^:：]+)[:：]\s*数据类型为[:：]\s*([^。]+)", re.MULTILINE)
_PROPERTY = re.compile(
    r'成员(?:属性)?<\d+>的中文名称为“([^”]+)”，(?:英文名称为“[^”]+”，)?类型为“([^”（]+)'
)
_COMMAND = re.compile(r'调用格式：\s*〈([^〉]+)〉\s*对象．([^\s（]+)\s*（([^）]*)）')
_EVENT = re.compile(
    r'(?ms)^\s*事件名称：([^\n]+)\n(.*?)(?=^\s*(?:事件\s+\d+\s*[：:]|调用格式：|事件名称：|成员属性“)|\Z)'
)
_EVENT_ARGUMENT = re.compile(r'事件参数<\d+>的名称为“([^”]+)”，类型为“([^”（]+)')
_EVENT_RETURN = re.compile(r'所需返回数据的类型为“([^”（]+)')
_REFERENCE_NAMES = {
    "选择框": "复选框",
}
_FILE_NAMES = {"影响框": "影像框", "驱动器选择框": "驱动器框"}


def _source_method(result: str, text: str) -> str:
    args = "，".join(part.strip() for part in text.split("，") if part.strip())
    return f"{result}（{args}）"


def _event_signature(result: str, parameters: list[tuple[str, str]]) -> str:
    return _source_method(result, "，".join(f"{datatype} {name}" for name, datatype in parameters))


def _reference_signatures(source: str) -> dict[str, dict[str, str]]:
    properties = dict(_PROPERTY.findall(source))
    methods = {name: _source_method(result, args) for result, name, args in _COMMAND.findall(source)}
    events = {}
    for label, block in _EVENT.findall(source):
        returns = _EVENT_RETURN.search(block)
        events.setdefault(label.strip(), _event_signature(
            returns[1] if returns else "无返回值", _EVENT_ARGUMENT.findall(block)
        ))
    return {"属性或成员": properties, "方法": methods, "事件": events}


def report() -> str:
    ModuleLoader().discover([ROOT / "lib"])
    by_name = {item.display_name: item for item in component_definitions()}
    value_types = {
        item.display_name: item for item in HeaderParser().parse_file(
            ROOT / "lib" / "dui_sdk" / "include" / "dui_font.h",
        ).types
    }
    records: list[str] = []
    common_signatures = dict(_COMMON_PROPERTY.findall(COMMON_REFERENCE.read_text(encoding="utf-8-sig")))
    totals = {"声明签名相同": 0, "声明签名差异": 0, "缺参考声明": 0}
    for path in sorted(REFERENCE.glob("*.txt"), key=lambda item: item.stem):
        name = _FILE_NAMES.get(path.stem, path.stem)
        definition = by_name.get(_REFERENCE_NAMES.get(name, name))
        source = _reference_signatures(path.read_text(encoding="gb18030"))
        current: dict[str, dict[str, str]] = {"属性或成员": {}, "方法": {}, "事件": {}}
        if definition is not None:
            current["属性或成员"] = {p.display_name: p.type_name for p in definition.property_interfaces}
            # 已注册组件的通用属性按独立通用文档核对，覆盖旧版逐组件文档的重复条目。
            for label, signature in common_signatures.items():
                if label in current["属性或成员"]:
                    source["属性或成员"][label] = signature
                else:
                    source["属性或成员"].pop(label, None)
            for method in definition.method_interfaces:
                args = []
                for parameter in method.parameters:
                    datatype = parameter.type_name + ("数组" if parameter.is_array else "")
                    mode = "传址 " if parameter.is_by_ref else ""
                    argument = f"{mode}{datatype} {parameter.name}"
                    args.append(f"［{argument}］" if parameter.is_optional else argument)
                if method.repeat_last_parameter:
                    args.append("...")
                current["方法"][method.display_name] = _source_method(
                    method.return_display_type or "无返回值", "，".join(args),
                )
            for key in definition.events:
                event = event_definition(key)
                if event is not None:
                    current["事件"][event.display_name] = _event_signature(event.return_type, [
                        (p.name, ("传址 " if p.is_by_ref else "") + p.type_name + ("数组" if p.is_array else ""))
                        for p in event.parameters
                    ])
        elif name == "窗口":
            current["事件"] = {
                item.event.display_name: _event_signature(item.event.return_type, [
                    (p.name, p.type_name) for p in item.event.parameters
                ]) for item in FORM_EVENT_DEFINITIONS
            }
        elif name in value_types:
            current["属性或成员"] = {
                item.display_name: item.display_type for item in value_types[name].members
            }
        records.extend([f"## {name}", "", "| 类别 | 名称 | 原文签名 | 当前声明 | 结果 |",
                        "| --- | --- | --- | --- | --- |"])
        for category, values in source.items():
            for label, signature in values.items():
                actual = current[category].get(label)
                status = "缺参考声明" if actual is None else (
                    "声明签名相同" if actual == signature else "声明签名差异"
                )
                totals[status] += 1
                records.append(f"| {category} | {label} | {signature} | {actual or '—'} | {status} |")
            extras = sorted(current[category].keys() - values.keys())
            if extras:
                records.extend(["", f"SuLang 自有{category}入口：{'、'.join(extras)}。", ""])
        records.append("")
    result = "，".join(f"{key} {count} 项" for key, count in totals.items())
    return "\n".join([
        "# DUI 参考接口逐项对照", "",
        "按参考目录的 GB18030 文档提取成员、命令和事件。已注册组件的共用属性遵循《界面组件支持库-通用属性》。",
        "方法栏保留文档调用格式中的可空和变长语法。语义描述、返回约定和文档正文仍以原文件为准。",
        f"共 **{sum(totals.values())}** 项。{result}。", "", *records,
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="输出 Markdown 路径")
    args = parser.parse_args()
    args.output.write_text(report(), encoding="utf-8")


if __name__ == "__main__":
    main()
