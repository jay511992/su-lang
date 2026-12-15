#include "ext_support_1_class_log.h"

#include "ext_support_1_class_internal.h"

#include <fstream>
#include <cstdio>

#pragma comment(lib, "kernel32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "psapi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "rasapi32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "comctl32.lib")

namespace {

struct State {};

std::string LevelPrefix(std::int32_t level) {
    switch (level) {
        case 1: return "[信息] ";
        case 2: return "[警告] ";
        case 3: return "[错误] ";
        case 4: return "[致命] ";
        default: return "[调试] ";
    }
}

std::string LogFilePath() {
    wchar_t module_path[MAX_PATH]{};
    ::GetModuleFileNameW(nullptr, module_path, MAX_PATH);
    std::wstring path(module_path);
    const auto slash = path.find_last_of(L"\\/");
    if (slash != std::wstring::npos) {
        path = path.substr(0, slash + 1);
    } else {
        path.clear();
    }
    return ext_support_1::Utf8(path) + "sulang_log.txt";
}

bool AppendLogFile(const std::string &text) {
    const std::wstring path = ext_support_1::Wide(LogFilePath());
    HANDLE file = ::CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ, nullptr,
                                OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return false;
    }
    DWORD written = 0;
    const BOOL ok = ::WriteFile(file, text.data(), static_cast<DWORD>(text.size()), &written, nullptr);
    ::CloseHandle(file);
    return ok != FALSE;
}

std::string Decorate(const std::string &content, std::int32_t level) {
    SYSTEMTIME now{};
    ::GetLocalTime(&now);
    char stamp[64]{};
    std::snprintf(stamp, sizeof(stamp), "%04d-%02d-%02d %02d:%02d:%02d ",
                  now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond);
    return std::string(stamp) + LevelPrefix(level) + content + "\r\n";
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1LogHandle ExtSupport1LogCreate() {
    return Table().Create();
}

bool ExtSupport1LogRelease(ExtSupport1LogHandle self) {
    return Table().Release(self);
}

// @class 类_日志输出
// @method 输出编辑框
void ExtSupport1LogM01(ExtSupport1LogHandle self, std::int32_t p1, const std::string & p2, std::int32_t p3, bool p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    if (p1 == 0) {
        return;
    }
    const std::string text = Decorate(p2, p3);
    HWND window = reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1));
    const std::wstring wide = ext_support_1::Wide(text);
    ::SendMessageW(window, EM_SETSEL, static_cast<WPARAM>(-1), static_cast<LPARAM>(-1));
    ::SendMessageW(window, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(wide.c_str()));
    if (p4) {
        AppendLogFile(text);
    }
}

// @class 类_日志输出
// @method 输出调试器
void ExtSupport1LogM02(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    const std::string text = Decorate(p1, p2);
    ::OutputDebugStringW(ext_support_1::Wide(text).c_str());
    if (p3) {
        AppendLogFile(text);
    }
}

// @class 类_日志输出
// @method 输出控制台
bool ExtSupport1LogM03(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2, const std::string & p3, bool p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    const std::string text = Decorate(p1, p2);
    if (::GetConsoleWindow() == nullptr && !::AllocConsole()) {
        return false;
    }
    if (!p3.empty()) {
        ::SetConsoleTitleW(ext_support_1::Wide(p3).c_str());
    }
    HANDLE output = ::GetStdHandle(STD_OUTPUT_HANDLE);
    if (output == INVALID_HANDLE_VALUE || output == nullptr) {
        return false;
    }
    const std::wstring wide = ext_support_1::Wide(text);
    DWORD written = 0;
    const BOOL ok = ::WriteConsoleW(output, wide.data(), static_cast<DWORD>(wide.size()), &written, nullptr);
    if (ok == FALSE || p4) {
        return AppendLogFile(text) || ok != FALSE;
    }
    return true;
}

// @class 类_日志输出
// @method 输出文件
bool ExtSupport1LogM04(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    const std::string text = Decorate(p1, p2);
    const bool ok = AppendLogFile(text);
    if (p3) {
        ::MessageBoxW(nullptr, ext_support_1::Wide(text).c_str(), L"日志", MB_OK | MB_ICONINFORMATION);
    }
    return ok;
}

// @class 类_日志输出
// @method 输出易调试
void ExtSupport1LogM05(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    const std::string text = Decorate(p1, p2);
    ::OutputDebugStringW(ext_support_1::Wide(text).c_str());
    if (p3) {
        AppendLogFile(text);
    }
}

// @class 类_日志输出
// @method 文件路径
std::string ExtSupport1LogM06(ExtSupport1LogHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    std::string directory = p1;
    std::string filename = p2;
    if (directory.empty()) {
        directory = ".";
    }
    if (filename.empty()) {
        SYSTEMTIME now{};
        ::GetLocalTime(&now);
        char name[64]{};
        std::snprintf(name, sizeof(name), "%04d%02d%02d.log", now.wYear, now.wMonth, now.wDay);
        filename = name;
    }
    return ext_support_1::NormalizeDirectory(directory) + filename;
}
