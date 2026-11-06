"""IDE 调试输出命令的共享名称与调用规则。"""

DEBUG_OUTPUT_TEXT = "输出调试文本"
DEBUG_OUTPUT_ANY = "调试输出"
DEBUG_OUTPUT_COMMANDS = frozenset((DEBUG_OUTPUT_TEXT, DEBUG_OUTPUT_ANY))

# CDB 的文本通道采用系统代码页，使用 ASCII 帧传输 UTF-8 内容以保留中文。
DEBUG_OUTPUT_UTF8_PREFIX = "__SULANG_DEBUG_UTF8__"
