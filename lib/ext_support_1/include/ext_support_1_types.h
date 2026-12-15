#pragma once
#include <cstdint>
#include <string>
#include <vector>

#if defined(_MSC_VER)
#if defined(_M_X64)
#pragma comment(lib, "jingyi_support_x64.lib")
#elif defined(_M_IX86)
#pragma comment(lib, "jingyi_support_x86.lib")
#endif
#endif

// 扩展支持库1（兼容精易模块）公共类型约定：
// - 文本统一使用 UTF-8 std::string，与 SuLang 运行时一致。
// - 字节集使用 std::vector<std::uint8_t>。
// - 句柄、地址使用 std::intptr_t，避免 64 位句柄被 int 截断。
// - 数组输出参数使用 std::vector<...>&。
using JingYiText = std::string;
using JingYiBytes = std::vector<std::uint8_t>;
using JingYiHandle = std::intptr_t;
