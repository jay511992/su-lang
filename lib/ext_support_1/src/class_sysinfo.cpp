#include "ext_support_1_class_sysinfo.h"

#include "ext_support_1_class_internal.h"

#include <sysinfoapi.h>
#include <lmcons.h>
#include <iphlpapi.h>
#include <pdh.h>
#include <powerbase.h>
#include <tlhelp32.h>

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

struct SysInfoData {
    std::unordered_map<std::string, std::string> text;
    std::unordered_map<std::string, std::int64_t> number;
};

std::wstring RegText(HKEY root, const wchar_t *path, const wchar_t *name) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(root, path, 0, KEY_READ, &key) != ERROR_SUCCESS) {
        return {};
    }
    DWORD type = 0;
    DWORD size = 0;
    std::wstring value;
    if (::RegQueryValueExW(key, name, nullptr, &type, nullptr, &size) == ERROR_SUCCESS &&
        (type == REG_SZ || type == REG_EXPAND_SZ) && size >= sizeof(wchar_t)) {
        value.assign(size / sizeof(wchar_t), L'\0');
        ::RegQueryValueExW(key, name, nullptr, &type,
                           reinterpret_cast<LPBYTE>(value.data()), &size);
        while (!value.empty() && value.back() == L'\0') {
            value.pop_back();
        }
    }
    ::RegCloseKey(key);
    return value;
}

std::int64_t RegNumber(HKEY root, const wchar_t *path, const wchar_t *name) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(root, path, 0, KEY_READ, &key) != ERROR_SUCCESS) {
        return 0;
    }
    DWORD value = 0;
    DWORD size = sizeof(value);
    DWORD type = 0;
    const bool ok = ::RegQueryValueExW(key, name, nullptr, &type,
                                       reinterpret_cast<LPBYTE>(&value), &size) == ERROR_SUCCESS &&
                    type == REG_DWORD;
    ::RegCloseKey(key);
    return ok ? static_cast<std::int64_t>(value) : 0;
}

std::string LocaleText(LCTYPE type) {
    const int size = ::GetLocaleInfoW(LOCALE_USER_DEFAULT, type, nullptr, 0);
    if (size <= 0) {
        return {};
    }
    std::wstring buffer(size, L'\0');
    ::GetLocaleInfoW(LOCALE_USER_DEFAULT, type, buffer.data(), size);
    while (!buffer.empty() && buffer.back() == L'\0') {
        buffer.pop_back();
    }
    return ext_support_1::Utf8(buffer);
}

std::wstring WideDirectory(UINT (WINAPI *getter)(LPWSTR, UINT), wchar_t *buffer, DWORD size) {
    if (getter(buffer, size) == 0) {
        return {};
    }
    return std::wstring(buffer);
}

std::int32_t ProcessCount() {
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    std::int32_t count = 0;
    if (::Process32FirstW(snapshot, &entry)) {
        do {
            ++count;
        } while (::Process32NextW(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return count;
}

const SysInfoData &Data() {
    static const SysInfoData data = []() {
        SysInfoData result;
        const wchar_t *nt = L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion";
        const std::wstring product = RegText(HKEY_LOCAL_MACHINE, nt, L"ProductName");
        const std::wstring build = RegText(HKEY_LOCAL_MACHINE, nt, L"CurrentBuild");
        const std::wstring edition = RegText(HKEY_LOCAL_MACHINE, nt, L"EditionID");
        result.text["caption"] = ext_support_1::Utf8(product);
        result.text["os_name"] = ext_support_1::Utf8(product);
        result.text["description"] = ext_support_1::Utf8(product + L" " + edition);
        result.text["status"] = "OK";
        result.text["version"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"CurrentVersion"));
        result.text["build_type"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"InstallationType"));
        result.text["last_sp"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"CSDVersion"));
        result.text["serial"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"ProductId"));
        result.text["owner"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"RegisteredOwner"));
        result.text["manufacturer"] = ext_support_1::Utf8(RegText(
            HKEY_LOCAL_MACHINE, L"HARDWARE\\DESCRIPTION\\System\\BIOS", L"BaseBoardManufacturer"));
        result.text["domain"] = ext_support_1::Utf8(RegText(
            HKEY_LOCAL_MACHINE, L"SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters", L"Domain"));
        result.text["country"] = LocaleText(LOCALE_SCOUNTRY);
        result.text["country_code"] = LocaleText(LOCALE_ICOUNTRY);
        result.text["currency"] = LocaleText(LOCALE_SCURRENCY);
        result.text["codepage"] = std::to_string(::GetACP());
        result.text["date_format"] = LocaleText(LOCALE_SSHORTDATE);
        result.text["time_format"] = LocaleText(LOCALE_STIMEFORMAT);
        result.text["language_locale"] = LocaleText(LOCALE_SENGLANGUAGE);
        result.text["other_type"] = ext_support_1::Utf8(edition);
        wchar_t windows[MAX_PATH]{};
        wchar_t system_dir[MAX_PATH]{};
        const std::wstring win = WideDirectory(::GetWindowsDirectoryW, windows, MAX_PATH);
        const std::wstring sys = WideDirectory(::GetSystemDirectoryW, system_dir, MAX_PATH);
        result.text["install_dir"] = ext_support_1::Utf8(RegText(HKEY_LOCAL_MACHINE, nt, L"SystemRoot").empty() ? win : RegText(HKEY_LOCAL_MACHINE, nt, L"SystemRoot"));
        result.text["system_dir"] = ext_support_1::Utf8(sys);
        result.text["system_drive"] = win.size() >= 2 ? ext_support_1::Utf8(win.substr(0, 2)) : std::string();
        result.text["boot_device"] = win.size() >= 2 ? ext_support_1::Utf8(win.substr(0, 2) + L"\\") : std::string();
        result.text["system_device"] = ext_support_1::Utf8(product);
        wchar_t user[256]{};
        DWORD user_size = static_cast<DWORD>(std::size(user));
        if (::GetUserNameW(user, &user_size)) {
            result.text["current_user"] = ext_support_1::Utf8(user);
        }
        TIME_ZONE_INFORMATION zone{};
        if (::GetTimeZoneInformation(&zone) != TIME_ZONE_ID_INVALID) {
            result.text["timezone"] = ext_support_1::Utf8(zone.StandardName);
            result.number["timezone_bias"] = zone.Bias;
        }
        OSVERSIONINFOEXW version{};
        version.dwOSVersionInfoSize = sizeof(version);
        const bool has_version = ::GetVersionExW(reinterpret_cast<LPOSVERSIONINFOW>(&version)) != FALSE;
        result.number["sp_major"] = has_version ? version.wServicePackMajor : 0;
        result.number["sp_minor"] = has_version ? version.wServicePackMinor : 0;
        result.number["is_server"] = has_version && version.wProductType != VER_NT_WORKSTATION ? 1 : 0;
        result.number["is_workstation"] = has_version && version.wProductType == VER_NT_WORKSTATION ? 1 : 0;
        result.number["is_dc"] = has_version && version.wProductType == VER_NT_DOMAIN_CONTROLLER ? 1 : 0;
        result.number["build_number"] = RegNumber(HKEY_LOCAL_MACHINE, nt, L"CurrentBuildNumber");
        result.number["ubr"] = RegNumber(HKEY_LOCAL_MACHINE, nt, L"UBR");
        result.number["sku"] = RegNumber(HKEY_LOCAL_MACHINE, nt, L"CurrentMajorVersionNumber");
        result.number["suite"] = has_version ? version.wSuiteMask : 0;
        result.number["system_type"] = 0;
        result.number["system_language"] = ::GetSystemDefaultLangID();
        result.number["encryption_bits"] = 256;
        result.number["max_processes"] = 0;
        result.number["is_nt"] = 1;
        result.number["is_distributed"] = 0;
        result.number["is_primary"] = 1;
        result.number["debug_support"] = ::IsDebuggerPresent() ? 1 : 0;
        result.number["foreground_boost"] = 0;
        SYSTEM_INFO info{};
        ::GetNativeSystemInfo(&info);
        result.number["page_size"] = info.dwPageSize;
        result.number["max_process_memory"] = static_cast<std::int64_t>(
            reinterpret_cast<std::uintptr_t>(info.lpMaximumApplicationAddress));
        result.number["address_width"] = sizeof(void *) * 8;
        result.text["system_bits"] = sizeof(void *) == 8 ? "64" : "32";
        result.number["pae"] = 0;
#ifdef PF_PAE_ENABLED
        result.number["pae"] = ::IsProcessorFeaturePresent(PF_PAE_ENABLED) ? 1 : 0;
#endif
        SYSTEM_POWER_STATUS power{};
        result.number["portable"] = ::GetSystemPowerStatus(&power) && power.BatteryFlag != 128 &&
                                    (power.BatteryFlag & 0x0F) != 0 ? 1 : 0;
        MEMORYSTATUSEX memory{};
        memory.dwLength = sizeof(memory);
        if (::GlobalMemoryStatusEx(&memory)) {
            result.number["total_physical"] = static_cast<std::int64_t>(memory.ullTotalPhys);
            result.number["free_physical"] = static_cast<std::int64_t>(memory.ullAvailPhys);
            result.number["total_virtual"] = static_cast<std::int64_t>(memory.ullTotalVirtual);
            result.number["free_virtual"] = static_cast<std::int64_t>(memory.ullAvailVirtual);
            result.number["total_swap"] = static_cast<std::int64_t>(memory.ullTotalPageFile);
            result.number["free_pagefile"] = static_cast<std::int64_t>(memory.ullAvailPageFile);
        }
        result.number["process_count"] = ProcessCount();
        result.number["user_sessions"] = 1;
        const DEP_SYSTEM_POLICY_TYPE policy = ::GetSystemDEPPolicy();
        result.number["dep_policy"] = static_cast<std::int64_t>(policy);
        result.number["dep_available"] = policy != DEPPolicyAlwaysOff ? 1 : 0;
        result.number["dep_device_ok"] = policy != DEPPolicyAlwaysOff ? 1 : 0;
        result.number["dep_32bit"] = policy == DEPPolicyAlwaysOn || policy == DEPPolicyOptIn ? 1 : 0;
        result.number["install_date"] = RegNumber(HKEY_LOCAL_MACHINE, nt, L"InstallDate");
        return result;
    }();
    return data;
}

std::string Text(const char *key) {
    const auto it = Data().text.find(key);
    return it == Data().text.end() ? std::string() : it->second;
}

std::int64_t Number(const char *key) {
    const auto it = Data().number.find(key);
    return it == Data().number.end() ? 0 : it->second;
}

std::chrono::system_clock::time_point UnixTime(std::int64_t seconds) {
    return std::chrono::system_clock::time_point(std::chrono::seconds(seconds));
}

std::chrono::system_clock::time_point ShutdownTime() {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"SYSTEM\\CurrentControlSet\\Control\\Windows",
                        0, KEY_READ, &key) != ERROR_SUCCESS) {
        return {};
    }
    FILETIME value{};
    DWORD size = sizeof(value);
    DWORD type = 0;
    const bool ok = ::RegQueryValueExW(key, L"ShutdownTime", nullptr, &type,
                                       reinterpret_cast<LPBYTE>(&value), &size) == ERROR_SUCCESS &&
                    size == sizeof(value);
    ::RegCloseKey(key);
    return ok ? ext_support_1::FileTimeToTimePoint(value)
              : std::chrono::system_clock::time_point();
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1SysInfoHandle ExtSupport1SysInfoCreate() {
    return Table().Create();
}

bool ExtSupport1SysInfoRelease(ExtSupport1SysInfoHandle self) {
    return Table().Release(self);
}

// @class 类_系统信息
// @method PAE是否启用
bool ExtSupport1SysInfoM01(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("pae") != 0;
}

// @class 类_系统信息
// @method 前台程序加速
std::int32_t ExtSupport1SysInfoM02(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("foreground_boost"));
}

// @class 类_系统信息
// @method 取安装日期
ExtSupport1DateTime ExtSupport1SysInfoM03(ExtSupport1SysInfoHandle self) {
    (void)self;
    return UnixTime(Number("install_date"));
}

// @class 类_系统信息
// @method 取版本
std::string ExtSupport1SysInfoM04(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("version");
}

// @class 类_系统信息
// @method 取标题
std::string ExtSupport1SysInfoM05(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("caption");
}

// @class 类_系统信息
// @method 取操作系统名称
std::string ExtSupport1SysInfoM06(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("os_name");
}

// @class 类_系统信息
// @method 取存储的分页大小
std::int64_t ExtSupport1SysInfoM07(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("page_size");
}

// @class 类_系统信息
// @method 取代码集
std::string ExtSupport1SysInfoM08(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("codepage");
}

// @class 类_系统信息
// @method 取当前时区
std::int32_t ExtSupport1SysInfoM09(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("timezone_bias"));
}

// @class 类_系统信息
// @method 取当前用户
std::string ExtSupport1SysInfoM10(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("current_user");
}

// @class 类_系统信息
// @method 取多国语言包
std::int32_t ExtSupport1SysInfoM11(ExtSupport1SysInfoHandle self, std::vector<std::string> & p1) {
    (void)self;
    (void)p1;
    p1.clear();
    HKEY key = nullptr;
    if (::RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"SYSTEM\\CurrentControlSet\\Control\\MUI\\UILanguages",
                        0, KEY_READ, &key) == ERROR_SUCCESS) {
        wchar_t name[128]{};
        DWORD index = 0;
        DWORD size = static_cast<DWORD>(std::size(name));
        while (::RegEnumKeyExW(key, index++, name, &size, nullptr, nullptr, nullptr, nullptr) == ERROR_SUCCESS) {
            p1.push_back(ext_support_1::Utf8(name));
            size = static_cast<DWORD>(std::size(name));
        }
        ::RegCloseKey(key);
    }
    return static_cast<std::int32_t>(p1.size());
}

// @class 类_系统信息
// @method 取服务包次版本号
std::int32_t ExtSupport1SysInfoM12(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("sp_minor"));
}

// @class 类_系统信息
// @method 取服务包主版本号
std::int32_t ExtSupport1SysInfoM13(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("sp_major"));
}

// @class 类_系统信息
// @method 取附加版本号
std::int32_t ExtSupport1SysInfoM14(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("ubr"));
}

// @class 类_系统信息
// @method 取附加产品ID
std::string ExtSupport1SysInfoM15(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("serial");
}

// @class 类_系统信息
// @method 取国家
std::string ExtSupport1SysInfoM16(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("country");
}

// @class 类_系统信息
// @method 取国家代码
std::string ExtSupport1SysInfoM17(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("country_code");
}

// @class 类_系统信息
// @method 取货币符号
std::string ExtSupport1SysInfoM18(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("currency");
}

// @class 类_系统信息
// @method 取加密位数
std::int32_t ExtSupport1SysInfoM19(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("encryption_bits"));
}

// @class 类_系统信息
// @method 取建立号码
std::int32_t ExtSupport1SysInfoM20(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("build_number"));
}

// @class 类_系统信息
// @method 取进程数
std::int32_t ExtSupport1SysInfoM21(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("process_count"));
}

// @class 类_系统信息
// @method 取可用虚拟内存
std::int64_t ExtSupport1SysInfoM22(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("free_virtual");
}

// @class 类_系统信息
// @method 取可用页面文件
std::int64_t ExtSupport1SysInfoM23(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("free_pagefile");
}

// @class 类_系统信息
// @method 取描述
std::string ExtSupport1SysInfoM24(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("description");
}

// @class 类_系统信息
// @method 取内部版本类型
std::string ExtSupport1SysInfoM25(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("build_type");
}

// @class 类_系统信息
// @method 取其它类型描述
std::string ExtSupport1SysInfoM26(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("other_type");
}

// @class 类_系统信息
// @method 取嵌套掩码
std::int32_t ExtSupport1SysInfoM27(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("suite"));
}

// @class 类_系统信息
// @method 取日期格式
std::string ExtSupport1SysInfoM28(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("date_format");
}

// @class 类_系统信息
// @method 取剩余物理内存
std::int64_t ExtSupport1SysInfoM29(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("free_physical");
}

// @class 类_系统信息
// @method 取时间格式
std::string ExtSupport1SysInfoM30(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("time_format");
}

// @class 类_系统信息
// @method 取时区
std::string ExtSupport1SysInfoM31(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("timezone");
}

// @class 类_系统信息
// @method 取系统SKU
std::int32_t ExtSupport1SysInfoM32(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("sku"));
}

// @class 类_系统信息
// @method 取系统安装目录
std::string ExtSupport1SysInfoM33(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("install_dir");
}

// @class 类_系统信息
// @method 取系统类型
std::int32_t ExtSupport1SysInfoM34(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("system_type"));
}

// @class 类_系统信息
// @method 取系统目录
std::string ExtSupport1SysInfoM35(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("system_dir");
}

// @class 类_系统信息
// @method 取系统盘
std::string ExtSupport1SysInfoM36(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("system_drive");
}

// @class 类_系统信息
// @method 取系统设备
std::string ExtSupport1SysInfoM37(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("system_device");
}

// @class 类_系统信息
// @method 取系统套件
std::int32_t ExtSupport1SysInfoM38(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("suite"));
}

// @class 类_系统信息
// @method 取系统位数
std::string ExtSupport1SysInfoM39(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("system_bits");
}

// @class 类_系统信息
// @method 取系统语言
std::int32_t ExtSupport1SysInfoM40(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("system_language"));
}

// @class 类_系统信息
// @method 取现行时间
ExtSupport1DateTime ExtSupport1SysInfoM41(ExtSupport1SysInfoHandle self) {
    (void)self;
    return std::chrono::system_clock::now();
}

// @class 类_系统信息
// @method 取序列号
std::string ExtSupport1SysInfoM42(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("serial");
}

// @class 类_系统信息
// @method 取引导设备
std::string ExtSupport1SysInfoM43(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("boot_device");
}

// @class 类_系统信息
// @method 取用户会话数
std::int32_t ExtSupport1SysInfoM44(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("user_sessions"));
}

// @class 类_系统信息
// @method 取语言环境
std::string ExtSupport1SysInfoM45(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("language_locale");
}

// @class 类_系统信息
// @method 取域名称
std::string ExtSupport1SysInfoM46(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("domain");
}

// @class 类_系统信息
// @method 取制造商
std::string ExtSupport1SysInfoM47(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("manufacturer");
}

// @class 类_系统信息
// @method 取注册用户名
std::string ExtSupport1SysInfoM48(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("owner");
}

// @class 类_系统信息
// @method 取状态
std::string ExtSupport1SysInfoM49(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("status");
}

// @class 类_系统信息
// @method 取总交换空间
std::int64_t ExtSupport1SysInfoM50(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("total_swap");
}

// @class 类_系统信息
// @method 取总物理内存
std::int64_t ExtSupport1SysInfoM51(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("total_physical");
}

// @class 类_系统信息
// @method 取总虚拟内存
std::int64_t ExtSupport1SysInfoM52(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("total_virtual");
}

// @class 类_系统信息
// @method 取最大进程内存
std::int64_t ExtSupport1SysInfoM53(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("max_process_memory");
}

// @class 类_系统信息
// @method 取最大进程数
std::int32_t ExtSupport1SysInfoM54(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("max_processes"));
}

// @class 类_系统信息
// @method 取最后服务包
std::string ExtSupport1SysInfoM55(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Text("last_sp");
}

// @class 类_系统信息
// @method 取最后关机时间
ExtSupport1DateTime ExtSupport1SysInfoM56(ExtSupport1SysInfoHandle self) {
    (void)self;
    return ShutdownTime();
}

// @class 类_系统信息
// @method 是否便携式系统
bool ExtSupport1SysInfoM57(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("portable") != 0;
}

// @class 类_系统信息
// @method 是否分布式系统
bool ExtSupport1SysInfoM58(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_distributed") != 0;
}

// @class 类_系统信息
// @method 是否为NT系统
bool ExtSupport1SysInfoM59(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_nt") != 0;
}

// @class 类_系统信息
// @method 是否为服务器
bool ExtSupport1SysInfoM60(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_server") != 0;
}

// @class 类_系统信息
// @method 是否为工作站
bool ExtSupport1SysInfoM61(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_workstation") != 0;
}

// @class 类_系统信息
// @method 是否为域控制器
bool ExtSupport1SysInfoM62(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_dc") != 0;
}

// @class 类_系统信息
// @method 是否支持调试
bool ExtSupport1SysInfoM63(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("debug_support") != 0;
}

// @class 类_系统信息
// @method 是否主系统
bool ExtSupport1SysInfoM64(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("is_primary") != 0;
}

// @class 类_系统信息
// @method 数据执行保护_设备正常
bool ExtSupport1SysInfoM65(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("dep_device_ok") != 0;
}

// @class 类_系统信息
// @method 数据执行保护_是否有效
bool ExtSupport1SysInfoM66(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("dep_available") != 0;
}

// @class 类_系统信息
// @method 数据执行保护_支持32位程序
bool ExtSupport1SysInfoM67(ExtSupport1SysInfoHandle self) {
    (void)self;
    return Number("dep_32bit") != 0;
}

// @class 类_系统信息
// @method 数据执行保护_支持方式
std::int32_t ExtSupport1SysInfoM68(ExtSupport1SysInfoHandle self) {
    (void)self;
    return static_cast<std::int32_t>(Number("dep_policy"));
}
