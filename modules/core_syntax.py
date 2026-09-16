from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from modules.flow_commands import FLOW_COMMAND_REGISTRY
from modules.flow_commands import canonical_flow_command as _registry_canonical_flow_command
from modules.flow_commands import flow_command_source_name as _registry_flow_command_source_name
from modules.flow_commands import flow_command_table_name as _registry_flow_command_table_name


@dataclass(frozen=True, slots=True)
class CoreSyntax:
    name: str
    english_name: str
    signature: str
    description: str
    parameters: tuple[tuple[str, str, str], ...] = ()
    cpp: str = ""
    hidden: bool = False
    paired: str = ""
    category: str = "流程控制"
    systems: tuple[str, ...] = ("Windows", "Linux", "Unix")


_FLOW_SYNTAX: tuple[CoreSyntax, ...] = (
    CoreSyntax("如果", "ife", "〈无返回值〉 如果（逻辑型 条件）", "条件为真时顺序执行，否则转移到对应分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... } else { ... }") ,
    CoreSyntax("如果真", "if", "〈无返回值〉 如果真（逻辑型 条件）", "条件为真时执行后续命令，为假时跳过当前分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... }") ,
    CoreSyntax("否则", "else", "〈无返回值〉 否则（）", "当前面的条件不成立时执行此分支。必须位于如果块内部。", (), "else { ... }"),
    CoreSyntax("否则如果", "elseif", "〈无返回值〉 否则如果（逻辑型 条件）", "前面的条件不成立且本条件成立时执行此分支。", (("条件", "逻辑型（bool）", "决定是否执行此分支"),), "else if (condition) { ... }"),
    CoreSyntax("如果结束", "endif", "〈无返回值〉 如果结束（）", "结束当前如果条件块，继续执行块后的代码。", (), "}" , True, "如果"),
    CoreSyntax("判断", "switch", "〈无返回值〉 判断（逻辑型 条件）", "按顺序匹配条件，只执行第一个成立的判断分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... } else if (nextCondition) { ... }") ,
    CoreSyntax("判断循环首", "while", "〈无返回值〉 判断循环首（逻辑型 条件）", "条件为真时进入循环，否则跳到对应循环尾之后。", (("条件", "逻辑型（bool）", "决定是否进入循环"),), "while (condition) { ... }") ,
    CoreSyntax("判断循环尾", "wend", "〈无返回值〉 判断循环尾（）", "返回对应的判断循环首继续判断。", (), "}", True, "判断循环首"),
    CoreSyntax("循环判断首", "DoWhile", "〈无返回值〉 循环判断首（）", "先执行循环体，再由循环判断尾决定是否继续。", (), "do { ... } while (condition);"),
    CoreSyntax("循环判断尾", "loop", "〈无返回值〉 循环判断尾（逻辑型 条件）", "条件为真时返回循环首，否则退出循环。", (("条件", "逻辑型（bool）", "决定是否继续循环"),), "} while (condition);", True, "循环判断首"),
    CoreSyntax("计次循环首", "counter", "〈无返回值〉 计次循环首（整数型 循环次数，［整数型变量 已循环次数记录变量］）", "重复执行循环体指定次数。", (("循环次数", "整数型（int）", "必须大于等于零"), ("已循环次数记录变量", "整数型（int）", "可省略，记录当前次数")), "for (int count = 1; count <= times; ++count) { ... }"),
    CoreSyntax("计次循环尾", "CounterLoop", "〈无返回值〉 计次循环尾（）", "循环次数未完成时返回计次循环首。", (), "}", True, "计次循环首"),
    CoreSyntax("变量循环首", "for", "〈无返回值〉 变量循环首（整数型 变量起始值，整数型 变量目标值，整数型 变量递增值，［整数型变量 循环变量］）", "使用循环变量按起始值、目标值和递增值执行循环。", (("变量起始值", "整数型（int）", "循环变量初始值"), ("变量目标值", "整数型（int）", "循环结束值"), ("变量递增值", "整数型（int）", "每轮增量，可为负数"), ("循环变量", "整数型（int）", "可省略的循环变量")), "for (int variable = start; variable <= target; variable += step) { ... }"),
    CoreSyntax("变量循环尾", "next", "〈无返回值〉 变量循环尾（）", "递增或递减循环变量后返回变量循环首。", (), "}", True, "变量循环首"),
    CoreSyntax("到循环尾", "continue", "〈无返回值〉 到循环尾（）", "跳转到当前循环体的下一轮。", (), "continue;"),
    CoreSyntax("跳出循环", "break", "〈无返回值〉 跳出循环（）", "跳出当前循环并执行循环后的下一条命令。", (), "break;"),
    CoreSyntax("返回", "return", "〈无返回值〉 返回（［通用型 返回到调用方的值］）", "结束当前子程序，可选地向调用方返回一个值。", (("返回到调用方的值", "通用型（all）", "可省略"),), "return value;"),
    CoreSyntax("结束", "end", "〈无返回值〉 结束（）", "结束当前程序运行。", (), "return 0;"),
)

FLOW_COMMAND_NAMES = frozenset(
    spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all()
)


def canonical_flow_command(name: str) -> str:
    """返回流程命令的标准中文名称，非流程命令返回空字符串。"""
    return _registry_canonical_flow_command(name)


def flow_command_source_name(name: str) -> str:
    """返回源码模式使用的点前缀流程命令名。"""
    return _registry_flow_command_source_name(name)


def flow_command_table_name(name: str) -> str:
    """返回表格模式使用的无点流程命令名。"""
    return _registry_flow_command_table_name(name)


_FLOW_SOURCE_HEAD = re.compile(
    r"^(?P<indent>\s*)\.?\s*"
    r"(?P<command>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)"
    r"(?P<rest>.*)$"
)


def normalize_flow_command_line(line: str) -> str:
    """把一行流程命令规范为“缩进 + 点 + 标准中文命令”。"""
    match = _FLOW_SOURCE_HEAD.match(str(line))
    if match is None:
        return str(line)
    command = canonical_flow_command(match.group("command"))
    if not command:
        return str(line)
    return (
        match.group("indent")
        + flow_command_source_name(command)
        + match.group("rest")
    )


def normalize_table_flow_command_line(line: str) -> str:
    """把一行流程命令规范为表格显示使用的无点中文命令。"""
    match = _FLOW_SOURCE_HEAD.match(str(line))
    if match is None:
        return str(line)
    command = canonical_flow_command(match.group("command"))
    if not command:
        return str(line)
    return match.group("indent") + command + match.group("rest")


_COMMON_FUNCTION_SYNTAX: tuple[CoreSyntax, ...] = (
    CoreSyntax(
        "信息框",
        "message_box",
        "〈无返回值〉 信息框（文本型 提示信息，［整数型 按钮］，［文本型 窗口标题］，［通用型 父窗口］）",
        "显示带有提示信息的消息框；其余参数可以省略。",
        (
            ("提示信息", "文本型（text）", "显示在消息框中的正文"),
            ("按钮", "整数型（int）", "按钮类型，可省略"),
            ("窗口标题", "文本型（text）", "消息框标题，可省略"),
            ("父窗口", "通用型（all）", "父窗口对象，可省略"),
        ),
        "MessageBox(text, title, buttons, parent)",
        category="常用函数",
    ),
)


def _load_documented_syntax() -> tuple[CoreSyntax, ...]:
    """从项目的“系统语法”目录读取算术、比较和位运算说明。"""
    source_root = Path(__file__).resolve().parent.parent / "系统语法"
    installed_root = Path(sys.prefix) / "share" / "sulang-ide" / "system-syntax"
    root = source_root if source_root.is_dir() else installed_root
    result: list[CoreSyntax] = []
    known_names = {item.name for item in (*_FLOW_SYNTAX, *_COMMON_FUNCTION_SYNTAX)}
    aliases = {
        "等于": "eq", "不等于": "ne", "小于": "lt", "大于": "gt",
        "小于或等于": "le", "大于或等于": "ge", "近似等于": "like",
        "并且": "and", "或者": "or", "取反": "not", "相乘": "mul",
        "相除": "div", "整除": "idiv", "求余数": "mod", "相加": "add",
        "相减": "sub", "负": "neg", "取符号": "sgn", "取绝对值": "abs",
        "取整": "int", "绝对取整": "fix", "位取反": "bnot", "位与": "band",
        "位或": "bor", "位异或": "bxor", "左移": "shl", "右移": "shr",
        "合并整数": "makelong", "合并短整数": "makeword",
    }
    for path in sorted(root.glob("*.txt")):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        category_match = re.search(r"命令类别：\s*([^\r\n-]+)", text)
        category = category_match.group(1).strip() if category_match else path.stem
        blocks = re.split(r"\r?\n\s*\r?\n", text)
        for block in blocks:
            call = re.search(r"调用格式：\s*(〈[^〉]*〉\s*.*?（[^\r\n]*?）)", block)
            if not call:
                continue
            signature = call.group(1).strip()
            name_match = re.search(r"〉\s*(.*?)\s*（", signature)
            name = name_match.group(1).strip() if name_match else ""
            if not name or name in known_names:
                continue
            english_match = re.search(r"英文名称：\s*([^\r\n]+)", block)
            english = english_match.group(1).strip() if english_match else aliases.get(name, "")
            if not english:
                digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]
                english = f"su_{digest}"
            description_lines = []
            for line in block.splitlines():
                stripped = line.strip()
                if stripped and not any(stripped.startswith(prefix) for prefix in ("---", "调用格式：", "英文名称：", "参数<", "操作系统需求：", "〈对应命令〉：")):
                    description_lines.append(stripped)
            description = " ".join(description_lines)
            params = tuple((m.group(1), m.group(2), m.group(3).strip() or "参数说明") for m in re.finditer(
                r"参数<\d+>的名称为“([^”]+)”，类型为“([^”]+)”([^\r\n]*)", block))
            cpp = {"算术运算": "使用 C++ 的 +、-、*、/、%、std::abs、std::pow 等运算或 <cmath> 函数。",
                   "逻辑比较": "对应 C++ 的 ==、!=、<、>、<=、>=、&&、|| 和 ! 运算符。",
                   "位运算": "对应 C++ 的 ~、&、|、^、<< 和 >> 位运算符。"}.get(category, "")
            systems_match = re.search(r"操作系统需求：\s*([^\r\n]+)", block)
            systems = tuple(item.strip() for item in re.split(r"[、,，]", systems_match.group(1))) if systems_match else ("Windows", "Linux", "Unix")
            result.append(CoreSyntax(name, english, signature, description,
                                     params, cpp, category=category, systems=systems))
    return tuple(result)


CORE_SYNTAX: tuple[CoreSyntax, ...] = _FLOW_SYNTAX + _COMMON_FUNCTION_SYNTAX + _load_documented_syntax()


def syntax_by_name(name: str) -> CoreSyntax | None:
    normalized = name.strip().lstrip(".").casefold()
    return next((item for item in CORE_SYNTAX
                 if item.name.casefold() == normalized or item.english_name.casefold() == normalized), None)
