#include "system.h"
#include "text.h"
#include "environment.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstring>
#include <filesystem>
#include <limits>
#include <string>
#include <thread>
#include <windows.h>

namespace
{
HCURSOR previous_cursor = nullptr;
std::wstring wide(const std::string &value)
{
    if (value.empty())
        return {};
    const int size =
        MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (size <= 0)
        return {};
    std::wstring result(static_cast<std::size_t>(size), L'\0');
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), static_cast<int>(value.size()), result.data(),
                        size);
    return result;
}
std::string utf8(const std::wstring &value)
{
    if (value.empty())
        return {};
    const int size =
        WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    std::string result(static_cast<std::size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size, nullptr,
                        nullptr);
    return result;
}
std::filesystem::path path_from_utf8(const std::string &value)
{
    return std::filesystem::path(wide(value));
}
std::string path_to_utf8(const std::filesystem::path &value)
{
    return utf8(value.native());
}
} // namespace

bool CoreRun(const std::string &command_line, bool wait, std::int32_t show_mode)
{
    auto command = wide(command_line);
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    startup.dwFlags = STARTF_USESHOWWINDOW;
    startup.wShowWindow = static_cast<WORD>(show_mode <= 0 ? SW_SHOWNORMAL : show_mode);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(nullptr, command.data(), nullptr, nullptr, FALSE, 0, nullptr, nullptr, &startup, &process))
        return false;
    if (wait)
        WaitForSingleObject(process.hProcess, INFINITE);
    DWORD exit_code = 0;
    if (wait)
        GetExitCodeProcess(process.hProcess, &exit_code);
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return !wait || exit_code == 0;
}
std::string CoreClipboardText()
{
    if (!OpenClipboard(nullptr))
        return {};
    std::string result;
    if (const auto handle = GetClipboardData(CF_UNICODETEXT); handle != nullptr)
    {
        if (const auto text = static_cast<const wchar_t *>(GlobalLock(handle)); text != nullptr)
        {
            result = utf8(text);
            GlobalUnlock(handle);
        }
    }
    CloseClipboard();
    return result;
}
bool CoreSetClipboardText(const std::string &value)
{
    const auto text = wide(value);
    if (!OpenClipboard(nullptr))
        return false;
    bool success = false;
    if (EmptyClipboard())
    {
        const auto bytes = (text.size() + 1) * sizeof(wchar_t);
        const auto handle = GlobalAlloc(GMEM_MOVEABLE, bytes);
        if (handle != nullptr)
        {
            if (auto *target = GlobalLock(handle); target != nullptr)
            {
                std::memcpy(target, text.c_str(), bytes);
                GlobalUnlock(handle);
                success = SetClipboardData(CF_UNICODETEXT, handle) != nullptr;
            }
            if (!success)
                GlobalFree(handle);
        }
    }
    CloseClipboard();
    return success;
}
bool CoreClipboardHasText()
{
    return IsClipboardFormatAvailable(CF_UNICODETEXT) || IsClipboardFormatAvailable(CF_TEXT);
}
void CoreClearClipboard()
{
    if (OpenClipboard(nullptr))
    {
        EmptyClipboard();
        CloseClipboard();
    }
}
std::int32_t CoreScreenWidth()
{
    return GetSystemMetrics(SM_CXSCREEN);
}
std::int32_t CoreScreenHeight()
{
    return GetSystemMetrics(SM_CYSCREEN);
}
std::int32_t CoreCursorX()
{
    POINT point{};
    return GetCursorPos(&point) ? point.x : 0;
}
std::int32_t CoreCursorY()
{
    POINT point{};
    return GetCursorPos(&point) ? point.y : 0;
}
std::int32_t CoreColorCount()
{
    HDC context = GetDC(nullptr);
    if (!context)
        return 0;
    const int bits = GetDeviceCaps(context, BITSPIXEL) * GetDeviceCaps(context, PLANES);
    ReleaseDC(nullptr, context);
    if (bits >= 31)
        return std::numeric_limits<std::int32_t>::max();
    return 1 << bits;
}
std::int32_t CoreMessageBox(const std::string &message, std::int32_t buttons, const std::string &title)
{
    return MessageBoxW(nullptr, wide(message).c_str(), wide(title).c_str(), static_cast<UINT>(buttons));
}
void CoreBeep()
{
    MessageBeep(MB_OK);
}
std::int64_t CoreTickCount()
{
    return static_cast<std::int64_t>(GetTickCount64());
}
void CoreSetWaitCursor()
{
    previous_cursor = SetCursor(LoadCursorW(nullptr, MAKEINTRESOURCEW(32514)));
}
void CoreRestoreCursor()
{
    if (previous_cursor)
    {
        SetCursor(previous_cursor);
        previous_cursor = nullptr;
    }
}
void CoreSleep(std::int32_t milliseconds)
{
    std::this_thread::sleep_for(std::chrono::milliseconds(std::max<std::int32_t>(0, milliseconds)));
}
std::string CoreReadIni(const std::string &file, const std::string &section, const std::string &key,
                          const std::string &default_value)
{
    std::wstring buffer(32768, L'\0');
    const auto size = GetPrivateProfileStringW(wide(section).c_str(), wide(key).c_str(), wide(default_value).c_str(),
                                               buffer.data(), static_cast<DWORD>(buffer.size()), wide(file).c_str());
    buffer.resize(size);
    return utf8(buffer);
}
bool CoreWriteIni(const std::string &file, const std::string &section, const std::string &key,
                    const std::string &value)
{
    return WritePrivateProfileStringW(wide(section).c_str(), wide(key).c_str(), wide(value).c_str(),
                                      wide(file).c_str()) != FALSE;
}
std::vector<std::string> CoreIniSections(const std::string &file)
{
    std::wstring buffer(65536, L'\0');
    const auto size =
        GetPrivateProfileSectionNamesW(buffer.data(), static_cast<DWORD>(buffer.size()), wide(file).c_str());
    std::vector<std::string> result;
    for (std::size_t index = 0; index < size && buffer[index] != L'\0';)
    {
        std::wstring item = &buffer[index];
        result.push_back(utf8(item));
        index += item.size() + 1;
    }
    return result;
}
std::int32_t CoreOperatingSystem()
{
    return 1;
}
std::string CoreApplicationName(std::int32_t kind)
{
    const auto path = path_from_utf8(CoreExecutablePath());
    if (kind == 1)
        return path_to_utf8(path.filename());
    if (kind == 2)
        return path_to_utf8(path.parent_path());
    return path_to_utf8(path);
}
std::string CoreOperatingSystemText()
{
    SYSTEM_INFO info{};
    GetNativeSystemInfo(&info);
    return std::string("Windows ") + (info.wProcessorArchitecture == PROCESSOR_ARCHITECTURE_AMD64   ? "x64"
                                      : info.wProcessorArchitecture == PROCESSOR_ARCHITECTURE_ARM64 ? "ARM64"
                                                                                                    : "x86");
}
std::int32_t CoreLastError()
{
    return static_cast<std::int32_t>(GetLastError());
}
sulang::core::ByteArray CoreUnifiedText(const std::string &value, bool is_wide, bool append_zero)
{
    auto result = is_wide ? CoreTextToUtf16(value) : CoreTextToUtf8(value);
    if (append_zero)
    {
        result.push_back(0);
        if (is_wide)
            result.push_back(0);
    }
    return result;
}
std::int32_t CoreUnifiedTextLength(const std::string &value, bool is_wide)
{
    return static_cast<std::int32_t>((is_wide ? CoreTextToUtf16(value) : CoreTextToUtf8(value)).size());
}
