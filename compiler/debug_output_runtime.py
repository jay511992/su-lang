"""生成仅在 IDE 调试构建中启用的 C++ 输出适配器。"""

from __future__ import annotations

from modules.debug_output import DEBUG_OUTPUT_ANY, DEBUG_OUTPUT_TEXT, DEBUG_OUTPUT_UTF8_PREFIX


def debug_output_statement(name: str, arguments: list[str]) -> str:
    """把调试输出调用转换为仅调试构建使用的语句。"""
    if not arguments or any(not item.strip() for item in arguments):
        return ""
    calls = ", ".join(arguments)
    function = "text" if name == DEBUG_OUTPUT_TEXT else "any"
    if name not in {DEBUG_OUTPUT_TEXT, DEBUG_OUTPUT_ANY}:
        return ""
    return f"eide_debug_output::{function}({calls});"


RUNTIME_HEADER = r'''#pragma once
#include <any>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <iterator>
#include <sstream>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>
#if defined(_WIN32) && defined(_MSC_VER)
#include <windows.h>
#endif

namespace eide_debug_output {
inline std::string quote_text(std::string_view value) {
    // 保留文本类型的双引号，并将控制字符显示为转义，避免拆成多条输出。
    std::string result = "\"";
    for (char character : value) {
        switch (character) {
        case '"': result += "\\\""; break;
        case '\\': result += "\\\\"; break;
        case '\n': result += "\\n"; break;
        case '\r': result += "\\r"; break;
        case '\t': result += "\\t"; break;
        case '\0': result += "\\0"; break;
        default: result += character; break;
        }
    }
    return result + '"';
}

template <typename T>
std::string to_text(const T& value) {
    using V = std::remove_cvref_t<T>;
    if constexpr (std::is_same_v<V, bool>) {
        return value ? "真" : "假";
    } else if constexpr (std::is_same_v<V, char> || std::is_same_v<V, signed char>
                         || std::is_same_v<V, unsigned char>) {
        return std::to_string(static_cast<int>(value));
    } else if constexpr (std::is_same_v<V, std::any>) {
        if (!value.has_value()) return "空";
        if (value.type() == typeid(std::string)) return to_text(std::any_cast<std::string>(value));
        if (value.type() == typeid(std::string_view)) return to_text(std::any_cast<std::string_view>(value));
        if (value.type() == typeid(const char*)) return to_text(std::any_cast<const char*>(value));
        if (value.type() == typeid(char*)) return to_text(std::any_cast<char*>(value));
        if (value.type() == typeid(int)) return to_text(std::any_cast<int>(value));
        if (value.type() == typeid(long long)) return to_text(std::any_cast<long long>(value));
        if (value.type() == typeid(double)) return to_text(std::any_cast<double>(value));
        if (value.type() == typeid(float)) return to_text(std::any_cast<float>(value));
        if (value.type() == typeid(bool)) return to_text(std::any_cast<bool>(value));
        if (value.type() == typeid(std::vector<std::uint8_t>))
            return to_text(std::any_cast<std::vector<std::uint8_t>>(value));
        return std::string("<") + value.type().name() + ">";
    } else if constexpr (std::is_same_v<V, std::chrono::system_clock::time_point>) {
        return std::to_string(std::chrono::duration_cast<std::chrono::seconds>(
            value.time_since_epoch()).count());
    } else if constexpr (std::is_convertible_v<T, std::string_view>) {
        if constexpr (std::is_pointer_v<V>) {
            if (value == nullptr) return "空";
        }
        return quote_text(std::string_view(value));
    } else if constexpr (requires { std::begin(value); std::end(value); }) {
        std::string result = "[";
        bool first = true;
        for (const auto& item : value) {
            if (!first) result += ", ";
            result += to_text(item);
            first = false;
        }
        return result + "]";
    } else if constexpr (requires(std::ostream& stream) { stream << value; }) {
        std::ostringstream stream;
        stream << value;
        return stream.str();
    } else {
        return "<不可显示的值>";
    }
}

template <typename... Args>
void any(const Args&... values) {
    std::string line;
    bool first = true;
    ((line += (std::exchange(first, false) ? "" : "   |   ") + to_text(values)), ...);
    const std::string output = "[调试输出] " + line + '\n';
#if defined(_WIN32) && defined(_MSC_VER)
    // CDB 的目标使用独立控制台，调试文本通过调试事件送回 IDE，避免混入标准输出。
    if (::IsDebuggerPresent()) {
        // 系统代码页可能无法表示中文标记，按 UTF-8 字节编码为 ASCII 帧。
        constexpr char digits[] = "0123456789abcdef";
        std::string frame = "@SULANG_DEBUG_UTF8_PREFIX@";
        for (unsigned char byte : output) {
            frame += digits[byte >> 4];
            frame += digits[byte & 15];
        }
        frame += '\n';
        ::OutputDebugStringA(frame.c_str());
        return;
    }
#endif
    std::cout << output << std::flush;
}

template <typename... Args>
void text(const Args&... values) {
    static_assert((std::is_convertible_v<Args, std::string_view> && ...),
                  "输出调试文本的所有参数必须为文本型");
    any(values...);
}
}
'''.replace("@SULANG_DEBUG_UTF8_PREFIX@", DEBUG_OUTPUT_UTF8_PREFIX)
