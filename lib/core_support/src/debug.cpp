#include "debug.h"

#include <stdexcept>
#include <windows.h>

namespace
{
std::wstring wide(const std::string &value)
{
    const int size = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    std::wstring result(static_cast<std::size_t>(std::max(0, size)), L'\0');
    if (size > 0)
        MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size);
    return result;
}
} // namespace
void CoreDebugOutput(const std::string &value)
{
    const auto text = wide(value);
    OutputDebugStringW(text.c_str());
}
void CoreDebugBreak()
{
#ifndef NDEBUG
    if (IsDebuggerPresent())
        DebugBreak();
#endif
}
void CoreAssert(bool condition)
{
    if (!condition)
        throw std::runtime_error("核心支持库检查失败");
}
bool CoreIsDebugBuild()
{
#ifdef NDEBUG
    return false;
#else
    return true;
#endif
}
