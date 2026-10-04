from __future__ import annotations

import re
from dataclasses import dataclass

from modules.code_punctuation import normalize_code_punctuation
from modules.debug_output import DEBUG_OUTPUT_ANY, DEBUG_OUTPUT_TEXT
from modules.flow_commands import FLOW_COMMAND_REGISTRY
from modules.flow_commands import canonical_flow_command as _registry_canonical_flow_command
from modules.flow_commands import flow_command_source_name as _registry_flow_command_source_name
from modules.flow_commands import flow_command_table_name as _registry_flow_command_table_name
from modules.system_keywords import SYSTEM_KEYWORDS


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


CORE_SYNTAX_CATEGORIES = ("流程控制", "系统关键词", "数据类型", "核心函数")


_FLOW_SYNTAX: tuple[CoreSyntax, ...] = (
    CoreSyntax("如果", "ife", "〈无返回值〉 如果（逻辑型 条件）", "条件为真时顺序执行，否则转移到对应分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... } else { ... }") ,
    CoreSyntax("如果真", "if", "〈无返回值〉 如果真（逻辑型 条件）", "条件为真时执行后续命令，为假时跳过当前分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... }") ,
    # 内部结构节点保留解析和参数元数据，不作为面板或候选入口。
    CoreSyntax("否则", "else", "〈无返回值〉 否则（）", "当前面的条件不成立时执行此分支。必须位于如果块内部。", (), "else { ... }", hidden=True),
    CoreSyntax("否则如果", "elseif", "〈无返回值〉 否则如果（逻辑型 条件）", "前面的条件不成立且本条件成立时执行此分支。", (("条件", "逻辑型（bool）", "决定是否执行此分支"),), "else if (condition) { ... }", hidden=True),
    CoreSyntax("如果结束", "endif", "〈无返回值〉 如果结束（）", "结束当前如果条件块，继续执行块后的代码。", (), "}" , True, "如果"),
    CoreSyntax("如果真结束", "", "〈无返回值〉 如果真结束", "结束当前如果真条件块，继续执行块外代码。", (), "}", True, "如果真"),
    CoreSyntax("判断", "switch", "〈无返回值〉 判断（逻辑型 条件）", "按顺序匹配条件，只执行第一个成立的判断分支。", (("条件", "逻辑型（bool）", "决定是否执行当前分支"),), "if (condition) { ... } else if (nextCondition) { ... }") ,
    CoreSyntax("判断开始", "", "〈无返回值〉 判断开始（逻辑型 条件）", "开始条件分支链，可追加任意多个判断分支。", (("条件", "逻辑型（bool）", "首分支条件"),), "if (condition) { ... }", hidden=True),
    CoreSyntax("默认", "", "〈无返回值〉 默认", "前面的判断均不成立时执行，必须是最后一个分支。", (), "else { ... }", hidden=True),
    CoreSyntax("判断结束", "", "〈无返回值〉 判断结束", "结束判断开始建立的分支链。", (), "}", True, "判断开始"),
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

_DATA_TYPE_SYNTAX: tuple[CoreSyntax, ...] = (
    CoreSyntax("无返回值", "void", "无返回值（void）", "用于不返回结果的子程序。", cpp="void", category="数据类型"),
    CoreSyntax("逻辑型", "bool", "逻辑型（bool）", "保存真或假两种逻辑状态。", cpp="bool", category="数据类型"),
    CoreSyntax("字节型", "std::uint8_t", "字节型（std::uint8_t）", "保存 8 位无符号整数。", cpp="std::uint8_t", category="数据类型"),
    CoreSyntax("短整数型", "std::int16_t", "短整数型（std::int16_t）", "保存 16 位有符号整数。", cpp="std::int16_t", category="数据类型"),
    CoreSyntax("整数型", "int", "整数型（int）", "保存常用有符号整数。", cpp="int", category="数据类型"),
    CoreSyntax("长整数型", "long long", "长整数型（long long）", "保存长有符号整数。", cpp="long long", category="数据类型"),
    CoreSyntax("小数型", "double", "小数型（double）", "保存双精度浮点数。", cpp="double", category="数据类型"),
    CoreSyntax("双精度小数型", "long double", "双精度小数型（long double）", "保存扩展精度浮点数。", cpp="long double", category="数据类型"),
    CoreSyntax("文本型", "std::string", "文本型（std::string）", "保存 UTF-8 文本。", cpp="std::string", category="数据类型"),
    CoreSyntax("日期时间型", "std::chrono::system_clock::time_point", "日期时间型（std::chrono::system_clock::time_point）", "保存系统时钟时间点。", cpp="std::chrono::system_clock::time_point", category="数据类型"),
    CoreSyntax("字节集", "std::vector<std::uint8_t>", "字节集（std::vector<std::uint8_t>）", "保存可变长度的字节序列。", cpp="std::vector<std::uint8_t>", category="数据类型"),
    CoreSyntax("子程序指针", "std::function<void()>", "子程序指针（std::function<void()>）", "保存可调用的无参数子程序。", cpp="std::function<void()>", category="数据类型"),
    CoreSyntax("通用型", "std::any", "通用型（std::any）", "供系统接口保存类型不固定的值。", cpp="std::any", category="数据类型"),
)

_SYSTEM_KEYWORD_SYNTAX: tuple[CoreSyntax, ...] = tuple(
    CoreSyntax(
        item.name,
        item.cpp,
        item.name if item.kind == "literal" else (
            f"{item.name} 条件" if item.kind == "prefix" else f"左值 {item.name} 右值"
        ),
        item.description,
        cpp=item.cpp,
        category="系统关键词",
    )
    for item in SYSTEM_KEYWORDS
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
    """把流程命令规范为易语言源码样式。

    流程结构命令使用点前缀，普通控制命令保留无点写法；带参数命令
    使用“命令 + 空格 + 半角括号”，否则和如果结束不输出空参数括号。
    """
    match = _FLOW_SOURCE_HEAD.match(str(line))
    if match is None:
        return str(line)
    command = canonical_flow_command(match.group("command"))
    if not command:
        return str(line)
    spec = FLOW_COMMAND_REGISTRY.spec(command)
    # 结构流程命令使用点前缀；普通控制命令（返回、循环跳转等）保持
    # 易语言常用的无点写法。
    prefix = "." if spec and spec.role.value in {"start", "branch", "tail"} else ""
    rest = _normalize_command_arguments(match.group("rest"))
    if spec and spec.key in {"else", "if_end", "if_true_end", "judge_default", "judge_finish"} and _empty_arguments(rest):
        rest = ""
    return match.group("indent") + prefix + command + rest


def normalize_table_flow_command_line(line: str) -> str:
    """把一行流程命令规范为表格显示使用的无点中文命令。"""
    match = _FLOW_SOURCE_HEAD.match(str(line))
    if match is None:
        return str(line)
    command = canonical_flow_command(match.group("command"))
    if not command:
        return str(line)
    spec = FLOW_COMMAND_REGISTRY.spec(command)
    rest = _normalize_command_arguments(match.group("rest"))
    if spec and spec.key in {"else", "if_end", "if_true_end", "judge_default", "judge_finish"} and _empty_arguments(rest):
        rest = ""
    return match.group("indent") + command + rest


_COMMAND_ARGUMENTS = re.compile(
    r"^\s*[（(](?P<arguments>.*?)[）)](?P<comment>\s*(?://|').*)?$"
)


def _normalize_command_arguments(rest: str) -> str:
    """统一命令括号及参数中的代码标点。"""
    # 编辑器逐键规范流程命令时不能插入新空格，否则光标列会在删除键
    # 生效前发生位移。完整空格格式由格式化器和源码序列化入口负责。
    value = normalize_code_punctuation(str(rest)).strip()
    if not value:
        return ""
    match = _COMMAND_ARGUMENTS.match(value)
    if match is None:
        return f" {value}"
    comment = match.group("comment") or ""
    return f" ({match.group('arguments')}){comment}"


def _empty_arguments(rest: str) -> bool:
    """返回规范化参数是否为空，允许尾随源码注释。"""
    match = re.match(r"^\s*\(\s*\)(?:\s*(?://|').*)?$", rest)
    return match is not None


_CORE_FUNCTION_SYNTAX: tuple[CoreSyntax, ...] = (
    CoreSyntax(DEBUG_OUTPUT_TEXT, "", "〈无返回值〉 输出调试文本（文本型 内容，［文本型 更多内容…］）",
               "运行调试时将一个或多个文本值写入 IDE 底部输出框；普通编译忽略。",
               (("内容", "文本型（std::string）", "至少一个文本值，可继续追加"),),
               cpp="仅 IDE 调试构建启用；普通构建不生成调用。", category="核心函数"),
    CoreSyntax(DEBUG_OUTPUT_ANY, "", "〈无返回值〉 调试输出（通用型 内容，［通用型 更多内容…］）",
               "运行调试时将一个或多个任意类型值转换为文本并写入 IDE 底部输出框；普通编译忽略。",
               (("内容", "通用型（all）", "至少一个值，可继续追加"),),
               cpp="仅 IDE 调试构建启用；普通构建不生成调用。", category="核心函数"),
)

CORE_SYNTAX: tuple[CoreSyntax, ...] = (
    _FLOW_SYNTAX + _SYSTEM_KEYWORD_SYNTAX + _DATA_TYPE_SYNTAX + _CORE_FUNCTION_SYNTAX
)


def syntax_by_name(name: str) -> CoreSyntax | None:
    normalized = name.strip().lstrip(".").casefold()
    return next((item for item in CORE_SYNTAX
                 if item.name.casefold() == normalized
                 or item.category != "系统关键词" and item.english_name.casefold() == normalized), None)
