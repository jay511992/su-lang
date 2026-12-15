#include "ext_support_1_class_env.h"

#include "ext_support_1_class_internal.h"

#include <shellapi.h>
#include <algorithm>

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

std::vector<std::string> EnumerateEnvironment(bool user_scope) {
    std::vector<std::string> result;
    if (user_scope) {
        HKEY key = nullptr;
        if (::RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_READ, &key) != ERROR_SUCCESS) {
            return result;
        }
        for (DWORD index = 0;; ++index) {
            wchar_t name[512]{};
            DWORD name_size = static_cast<DWORD>(std::size(name));
            DWORD type = 0;
            DWORD data_size = 0;
            if (::RegEnumValueW(key, index, name, &name_size, nullptr, &type,
                                nullptr, &data_size) != ERROR_SUCCESS) {
                break;
            }
            std::wstring data(data_size / sizeof(wchar_t) + 1, L'\0');
            name_size = static_cast<DWORD>(std::size(name));
            if (::RegEnumValueW(key, index, name, &name_size, nullptr, &type,
                                reinterpret_cast<LPBYTE>(data.data()), &data_size) == ERROR_SUCCESS) {
                while (!data.empty() && data.back() == L'\0') {
                    data.pop_back();
                }
                result.push_back(ext_support_1::Utf8(name) + "=" + ext_support_1::Utf8(data));
            }
        }
        ::RegCloseKey(key);
        return result;
    }
    wchar_t *block = ::GetEnvironmentStringsW();
    if (block == nullptr) {
        return result;
    }
    for (const wchar_t *current = block; *current != L'\0'; current += ::lstrlenW(current) + 1) {
        const std::wstring item(current);
        if (!item.empty() && item.front() != L'=') {
            result.push_back(ext_support_1::Utf8(item));
        }
    }
    ::FreeEnvironmentStringsW(block);
    return result;
}

void BroadcastEnvironmentChange() {
    DWORD_PTR ignored = 0;
    ::SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0,
                          reinterpret_cast<LPARAM>(L"Environment"),
                          SMTO_ABORTIFHUNG, 200, &ignored);
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1EnvHandle ExtSupport1EnvCreate() {
    return Table().Create();
}

bool ExtSupport1EnvRelease(ExtSupport1EnvHandle self) {
    return Table().Release(self);
}

// @class 类_环境存取
// @method 读环境变量
std::string ExtSupport1EnvM01(ExtSupport1EnvHandle self, bool p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    const std::wstring name = ext_support_1::Wide(p2);
    if (name.empty()) {
        return {};
    }
    if (p1) {
        HKEY key = nullptr;
        if (::RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_READ, &key) != ERROR_SUCCESS) {
            return {};
        }
        DWORD type = 0;
        DWORD size = 0;
        std::wstring value;
        if (::RegQueryValueExW(key, name.c_str(), nullptr, &type, nullptr, &size) == ERROR_SUCCESS &&
            size >= sizeof(wchar_t)) {
            value.assign(size / sizeof(wchar_t), L'\0');
            ::RegQueryValueExW(key, name.c_str(), nullptr, &type,
                               reinterpret_cast<LPBYTE>(value.data()), &size);
            while (!value.empty() && value.back() == L'\0') {
                value.pop_back();
            }
        }
        ::RegCloseKey(key);
        return ext_support_1::Utf8(value);
    }
    const DWORD needed = ::GetEnvironmentVariableW(name.c_str(), nullptr, 0);
    if (needed == 0) {
        return {};
    }
    std::wstring buffer(needed, L'\0');
    ::GetEnvironmentVariableW(name.c_str(), buffer.data(), needed);
    while (!buffer.empty() && buffer.back() == L'\0') {
        buffer.pop_back();
    }
    return ext_support_1::Utf8(buffer);
}

// @class 类_环境存取
// @method 枚举环境变量
std::int32_t ExtSupport1EnvM02(ExtSupport1EnvHandle self, bool p1, std::vector<std::string> & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    p2 = EnumerateEnvironment(p1);
    return static_cast<std::int32_t>(p2.size());
}

// @class 类_环境存取
// @method 取CMD路径
std::string ExtSupport1EnvM03(ExtSupport1EnvHandle self) {
    (void)self;
    wchar_t buffer[MAX_PATH]{};
    const DWORD length = ::GetEnvironmentVariableW(L"ComSpec", buffer, MAX_PATH);
    if (length > 0 && length < MAX_PATH) {
        return ext_support_1::Utf8(buffer);
    }
    wchar_t directory[MAX_PATH]{};
    if (::GetSystemDirectoryW(directory, MAX_PATH) == 0) {
        return {};
    }
    return ext_support_1::Utf8(std::wstring(directory) + L"\\cmd.exe");
}

// @class 类_环境存取
// @method 取环境变量数
std::int32_t ExtSupport1EnvM04(ExtSupport1EnvHandle self, bool p1) {
    (void)self;
    (void)p1;
    return static_cast<std::int32_t>(EnumerateEnvironment(p1).size());
}

// @class 类_环境存取
// @method 取命令行
std::int32_t ExtSupport1EnvM05(ExtSupport1EnvHandle self, std::vector<std::string> & p1) {
    (void)self;
    (void)p1;
    p1.clear();
    int count = 0;
    LPWSTR *arguments = ::CommandLineToArgvW(::GetCommandLineW(), &count);
    if (arguments == nullptr) {
        return 0;
    }
    for (int index = 0; index < count; ++index) {
        p1.push_back(ext_support_1::Utf8(arguments[index] == nullptr ? L"" : arguments[index]));
    }
    ::LocalFree(arguments);
    return count;
}

// @class 类_环境存取
// @method 取运行目录
std::string ExtSupport1EnvM06(ExtSupport1EnvHandle self) {
    (void)self;
    const DWORD needed = ::GetCurrentDirectoryW(0, nullptr);
    if (needed == 0) {
        return {};
    }
    std::wstring buffer(needed, L'\0');
    ::GetCurrentDirectoryW(needed, buffer.data());
    while (!buffer.empty() && buffer.back() == L'\0') {
        buffer.pop_back();
    }
    return ext_support_1::Utf8(buffer);
}

// @class 类_环境存取
// @method 取执行文件名
std::string ExtSupport1EnvM07(ExtSupport1EnvHandle self, bool p1) {
    (void)self;
    (void)p1;
    std::wstring buffer(MAX_PATH, L'\0');
    for (;;) {
        const DWORD length = ::GetModuleFileNameW(nullptr, buffer.data(),
                                                  static_cast<DWORD>(buffer.size()));
        if (length == 0) {
            return {};
        }
        if (length < buffer.size() - 1) {
            buffer.resize(length);
            break;
        }
        buffer.resize(buffer.size() * 2);
    }
    if (!p1) {
        const auto position = buffer.find_last_of(L"\\/");
        if (position != std::wstring::npos) {
            buffer = buffer.substr(position + 1);
        }
    }
    return ext_support_1::Utf8(buffer);
}

// @class 类_环境存取
// @method 删除环境变量
bool ExtSupport1EnvM08(ExtSupport1EnvHandle self, bool p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    const std::wstring name = ext_support_1::Wide(p2);
    if (name.empty()) {
        return false;
    }
    if (p1) {
        HKEY key = nullptr;
        if (::RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_WRITE, &key) != ERROR_SUCCESS) {
            return false;
        }
        const LONG status = ::RegDeleteValueW(key, name.c_str());
        ::RegCloseKey(key);
        if (status == ERROR_SUCCESS) {
            BroadcastEnvironmentChange();
            return true;
        }
        return false;
    }
    return ::SetEnvironmentVariableW(name.c_str(), nullptr) != FALSE;
}

// @class 类_环境存取
// @method 写环境变量
bool ExtSupport1EnvM09(ExtSupport1EnvHandle self, bool p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    const std::wstring name = ext_support_1::Wide(p2);
    const std::wstring value = ext_support_1::Wide(p3);
    if (name.empty()) {
        return false;
    }
    if (p1) {
        HKEY key = nullptr;
        if (::RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_WRITE, &key) != ERROR_SUCCESS) {
            return false;
        }
        const LONG status = ::RegSetValueExW(key, name.c_str(), 0, REG_SZ,
            reinterpret_cast<const BYTE *>(value.c_str()),
            static_cast<DWORD>((value.size() + 1) * sizeof(wchar_t)));
        ::RegCloseKey(key);
        if (status == ERROR_SUCCESS) {
            BroadcastEnvironmentChange();
            return true;
        }
        return false;
    }
    return ::SetEnvironmentVariableW(name.c_str(), value.c_str()) != FALSE;
}
