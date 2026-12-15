#include "ext_support_1_system.h"

#include "ext_support_1_internal.h"

#include <iphlpapi.h>
#include <psapi.h>
#include <shlobj.h>

#include <cstdio>
#include <cstring>
#include <thread>
#include <vector>

namespace {

std::string ReadRegistryString(HKEY root, const wchar_t *path, const wchar_t *name) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(root, path, 0, KEY_READ, &key) != ERROR_SUCCESS) {
        return {};
    }
    DWORD type = 0;
    DWORD size = 0;
    std::string result;
    if (::RegQueryValueExW(key, name, nullptr, &type, nullptr, &size) == ERROR_SUCCESS &&
        (type == REG_SZ || type == REG_EXPAND_SZ) && size >= sizeof(wchar_t)) {
        std::wstring value(size / sizeof(wchar_t), L'\0');
        if (::RegQueryValueExW(key, name, nullptr, &type,
                               reinterpret_cast<LPBYTE>(value.data()), &size) == ERROR_SUCCESS) {
            while (!value.empty() && value.back() == L'\0') {
                value.pop_back();
            }
            result = ext_support_1::WideToUtf8(value);
        }
    }
    ::RegCloseKey(key);
    return result;
}

std::int32_t ReadRegistryDword(HKEY root, const wchar_t *path, const wchar_t *name) {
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
    return ok ? static_cast<std::int32_t>(value) : 0;
}

}  // namespace

std::string ExtSupport1SystemComputerName() {
    wchar_t buffer[MAX_COMPUTERNAME_LENGTH + 1]{};
    DWORD size = static_cast<DWORD>(std::size(buffer));
    if (!::GetComputerNameW(buffer, &size)) {
        return {};
    }
    return ext_support_1::WideToUtf8(std::wstring(buffer, size));
}

std::string ExtSupport1SystemUserName() {
    wchar_t buffer[256]{};
    DWORD size = static_cast<DWORD>(std::size(buffer));
    if (!::GetUserNameW(buffer, &size)) {
        return {};
    }
    if (size > 0 && buffer[size - 1] == L'\0') {
        --size;
    }
    return ext_support_1::WideToUtf8(std::wstring(buffer, size));
}

bool ExtSupport1SystemLocalIPs(std::vector<std::string> &addresses) {
    ULONG size = 0;
    if (::GetAdaptersInfo(nullptr, &size) != ERROR_BUFFER_OVERFLOW) {
        return false;
    }
    std::vector<std::uint8_t> buffer(size);
    auto *info = reinterpret_cast<IP_ADAPTER_INFO *>(buffer.data());
    if (::GetAdaptersInfo(info, &size) != ERROR_SUCCESS) {
        return false;
    }
    addresses.clear();
    for (IP_ADAPTER_INFO *adapter = info; adapter != nullptr; adapter = adapter->Next) {
        for (IP_ADDR_STRING *address = &adapter->IpAddressList; address != nullptr;
             address = address->Next) {
            const std::string value = address->IpAddress.String;
            if (!value.empty() && value != "0.0.0.0" && value.rfind("127.", 0) != 0) {
                if (std::find(addresses.begin(), addresses.end(), value) == addresses.end()) {
                    addresses.push_back(value);
                }
            }
        }
    }
    return !addresses.empty();
}

std::string ExtSupport1SystemMacAddress(const std::string & /*target_ip*/) {
    ULONG size = 0;
    if (::GetAdaptersInfo(nullptr, &size) != ERROR_BUFFER_OVERFLOW) {
        return {};
    }
    std::vector<std::uint8_t> buffer(size);
    auto *info = reinterpret_cast<IP_ADAPTER_INFO *>(buffer.data());
    if (::GetAdaptersInfo(info, &size) != ERROR_SUCCESS) {
        return {};
    }
    constexpr char digits[] = "0123456789ABCDEF";
    for (IP_ADAPTER_INFO *adapter = info; adapter != nullptr; adapter = adapter->Next) {
        if (adapter->Type == IF_TYPE_SOFTWARE_LOOPBACK || adapter->AddressLength != 6) {
            continue;
        }
        std::string result;
        for (UINT index = 0; index < adapter->AddressLength; ++index) {
            if (index) {
                result.push_back(':');
            }
            result.push_back(digits[(adapter->Address[index] >> 4U) & 0x0FU]);
            result.push_back(digits[adapter->Address[index] & 0x0FU]);
        }
        return result;
    }
    return {};
}

std::int32_t ExtSupport1SystemOsKind() {
    using RtlGetVersionFn = LONG(WINAPI *)(OSVERSIONINFOW *);
    OSVERSIONINFOW info{};
    info.dwOSVersionInfoSize = sizeof(info);
    const HMODULE module = ::GetModuleHandleW(L"ntdll.dll");
    const auto function = module == nullptr
                              ? nullptr
                              : reinterpret_cast<RtlGetVersionFn>(
                                    ::GetProcAddress(module, "RtlGetVersion"));
    if (function != nullptr && function(&info) == 0) {
        if (info.dwMajorVersion >= 10) {
            return 12;
        }
        if (info.dwMajorVersion == 6 && info.dwMinorVersion == 3) {
            return 11;
        }
        if (info.dwMajorVersion == 6 && info.dwMinorVersion == 2) {
            return 10;
        }
        if (info.dwMajorVersion == 6 && info.dwMinorVersion == 1) {
            return 9;
        }
        if (info.dwMajorVersion == 6 && info.dwMinorVersion == 0) {
            return 8;
        }
        if (info.dwMajorVersion == 5 && info.dwMinorVersion == 2) {
            return 7;
        }
        if (info.dwMajorVersion == 5 && info.dwMinorVersion == 1) {
            return 6;
        }
        if (info.dwMajorVersion == 5 && info.dwMinorVersion == 0) {
            return 5;
        }
        if (info.dwMajorVersion == 4) {
            return 4;
        }
    }
    return 0;
}

std::string ExtSupport1SystemRunDos(const std::string &command) {
    const std::string ansi = ext_support_1::Utf8ToAnsi(command);
    FILE *pipe = _popen(ansi.c_str(), "r");
    if (pipe == nullptr) {
        return {};
    }
    std::string output;
    char buffer[4096];
    while (std::fgets(buffer, static_cast<int>(sizeof(buffer)), pipe) != nullptr) {
        output += buffer;
    }
    _pclose(pipe);
    return ext_support_1::AnsiToUtf8(output);
}

std::string ExtSupport1SystemExpandEnvironment(const std::string &name) {
    const std::wstring source = ext_support_1::Utf8ToWide(name);
    const DWORD required = ::ExpandEnvironmentStringsW(source.c_str(), nullptr, 0);
    if (required == 0) {
        return name;
    }
    std::wstring buffer(required, L'\0');
    if (::ExpandEnvironmentStringsW(source.c_str(), buffer.data(), required) == 0) {
        return name;
    }
    while (!buffer.empty() && buffer.back() == L'\0') {
        buffer.pop_back();
    }
    return ext_support_1::WideToUtf8(buffer);
}

bool ExtSupport1SystemDiskSpace(const std::string &drive, std::int64_t &used_mb,
                           std::int64_t &free_mb, std::int64_t &total_mb) {
    std::string root = drive.empty() ? "C:\\" : drive;
    if (root.size() == 2 && root[1] == ':') {
        root.push_back('\\');
    }
    ULARGE_INTEGER available{}, total{}, free{};
    if (!::GetDiskFreeSpaceExW(ext_support_1::Utf8ToWide(root).c_str(), &available, &total, &free)) {
        return false;
    }
    constexpr std::uint64_t megabyte = 1024ULL * 1024ULL;
    used_mb = static_cast<std::int64_t>((total.QuadPart - free.QuadPart) / megabyte);
    free_mb = static_cast<std::int64_t>(free.QuadPart / megabyte);
    total_mb = static_cast<std::int64_t>(total.QuadPart / megabyte);
    return true;
}

std::string ExtSupport1SystemCpuName() {
    return ReadRegistryString(HKEY_LOCAL_MACHINE,
                              L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0",
                              L"ProcessorNameString");
}

std::int32_t ExtSupport1SystemCpuClock() {
    return ReadRegistryDword(HKEY_LOCAL_MACHINE,
                             L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0", L"~MHz");
}

std::int64_t ExtSupport1SystemUptime() {
    return static_cast<std::int64_t>(::GetTickCount64());
}

std::int32_t ExtSupport1SystemDiskType(const std::string &drive) {
    std::string root = drive.empty() ? "C:\\" : drive;
    if (root.size() == 2 && root[1] == ':') {
        root.push_back('\\');
    }
    switch (::GetDriveTypeW(ext_support_1::Utf8ToWide(root).c_str())) {
    case DRIVE_REMOVABLE: return 1;
    case DRIVE_FIXED: return 2;
    case DRIVE_REMOTE: return 3;
    case DRIVE_CDROM: return 4;
    case DRIVE_RAMDISK: return 5;
    default: return 0;
    }
}

std::string ExtSupport1SystemVolumeLabel(const std::string &drive) {
    std::string root = drive.empty() ? "C:\\" : drive;
    if (root.size() == 2 && root[1] == ':') {
        root.push_back('\\');
    }
    wchar_t label[MAX_PATH + 1]{};
    if (!::GetVolumeInformationW(ext_support_1::Utf8ToWide(root).c_str(), label,
                                 static_cast<DWORD>(std::size(label)), nullptr, nullptr, nullptr,
                                 nullptr, 0)) {
        return {};
    }
    return ext_support_1::WideToUtf8(label);
}

bool ExtSupport1SystemIs64Bit() {
    BOOL wow64 = FALSE;
    if (::IsWow64Process(::GetCurrentProcess(), &wow64) && wow64) {
        return true;
    }
    return sizeof(void *) == 8;
}

std::int32_t ExtSupport1SystemCpuDataWidth() {
    SYSTEM_INFO info{};
    ::GetNativeSystemInfo(&info);
    switch (info.wProcessorArchitecture) {
    case PROCESSOR_ARCHITECTURE_INTEL: return 32;
    case PROCESSOR_ARCHITECTURE_AMD64:
    case PROCESSOR_ARCHITECTURE_ARM64: return 64;
    case PROCESSOR_ARCHITECTURE_ARM: return 32;
    default: return static_cast<std::int32_t>(sizeof(void *) * 8);
    }
}

namespace {

BOOL CALLBACK CountMonitorProc(HMONITOR, HDC, LPRECT, LPARAM data) {
    if (data != 0) {
        ++*reinterpret_cast<std::int32_t *>(data);
    }
    return TRUE;
}

BOOL CALLBACK CollectMonitorProc(HMONITOR monitor, HDC, LPRECT, LPARAM data) {
    if (data != 0) {
        reinterpret_cast<std::vector<HMONITOR> *>(data)->push_back(monitor);
    }
    return TRUE;
}

}  // namespace

std::int32_t ExtSupport1SystemScreenCount() {
    std::int32_t count = 0;
    ::EnumDisplayMonitors(nullptr, nullptr, CountMonitorProc,
                          reinterpret_cast<LPARAM>(&count));
    return count;
}

std::int32_t ExtSupport1SystemDpi() {
    HDC dc = ::GetDC(nullptr);
    if (dc == nullptr) {
        return 0;
    }
    const int dpi = ::GetDeviceCaps(dc, LOGPIXELSX);
    ::ReleaseDC(nullptr, dc);
    return dpi;
}

void ExtSupport1SystemScreenResolution(std::int32_t display_index, std::int32_t &color_depth,
                                  std::int32_t &width, std::int32_t &height,
                                  std::int32_t &refresh_rate) {
    std::vector<HMONITOR> monitors;
    ::EnumDisplayMonitors(nullptr, nullptr, CollectMonitorProc,
                          reinterpret_cast<LPARAM>(&monitors));
    RECT rect{};
    if (display_index >= 0 && static_cast<std::size_t>(display_index) < monitors.size()) {
        MONITORINFO info{};
        info.cbSize = sizeof(info);
        if (::GetMonitorInfoW(monitors[static_cast<std::size_t>(display_index)], &info)) {
            rect = info.rcMonitor;
        }
    } else {
        rect.right = ::GetSystemMetrics(SM_CXSCREEN);
        rect.bottom = ::GetSystemMetrics(SM_CYSCREEN);
    }
    width = rect.right - rect.left;
    height = rect.bottom - rect.top;
    HDC dc = ::GetDC(nullptr);
    if (dc != nullptr) {
        color_depth = ::GetDeviceCaps(dc, BITSPIXEL);
        ::ReleaseDC(nullptr, dc);
    }
    DEVMODEW mode{};
    mode.dmSize = sizeof(mode);
    refresh_rate = ::EnumDisplaySettingsW(nullptr, ENUM_CURRENT_SETTINGS, &mode) != FALSE
                       ? static_cast<std::int32_t>(mode.dmDisplayFrequency)
                       : 0;
}

std::string ExtSupport1SystemVersion(std::int32_t &major, std::int32_t &minor, bool with_name,
                                bool with_bits, bool with_sp, bool with_build) {
    using RtlGetVersionPtr = LONG(WINAPI *)(OSVERSIONINFOW *);
    HMODULE module = ::GetModuleHandleW(L"ntdll.dll");
    if (module == nullptr) {
        return {};
    }
    auto function = reinterpret_cast<RtlGetVersionPtr>(
        ::GetProcAddress(module, "RtlGetVersion"));
    if (function == nullptr) {
        return {};
    }
    OSVERSIONINFOW info{};
    info.dwOSVersionInfoSize = sizeof(info);
    if (function(&info) != 0) {
        return {};
    }
    major = static_cast<std::int32_t>(info.dwMajorVersion);
    minor = static_cast<std::int32_t>(info.dwMinorVersion);
    std::string text = std::to_string(info.dwMajorVersion) + "." +
                       std::to_string(info.dwMinorVersion);
    if (with_sp && info.szCSDVersion[0] != L'\0') {
        text += " ";
        text += ext_support_1::WideToUtf8(info.szCSDVersion);
    }
    if (with_build) {
        text += " (Build " + std::to_string(info.dwBuildNumber) + ")";
    }
    if (with_bits) {
        text += ExtSupport1SystemIs64Bit() ? " 64位" : " 32位";
    }
    if (with_name) {
        const std::string name = ReadRegistryString(
            HKEY_LOCAL_MACHINE,
            L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion", L"ProductName");
        if (!name.empty()) {
            text += " " + name;
        }
    }
    return text;
}

std::string ExtSupport1SystemLanguageName() {
    wchar_t buffer[LOCALE_NAME_MAX_LENGTH]{};
    if (::GetUserDefaultLocaleName(buffer, LOCALE_NAME_MAX_LENGTH) == 0) {
        return {};
    }
    return ext_support_1::WideToUtf8(buffer);
}

std::int32_t ExtSupport1SystemIdleTime() {
    LASTINPUTINFO info{};
    info.cbSize = sizeof(info);
    if (!::GetLastInputInfo(&info)) {
        return 0;
    }
    return static_cast<std::int32_t>(::GetTickCount64() - info.dwTime);
}

std::string ExtSupport1SystemInfo() {
    std::int32_t major = 0;
    std::int32_t minor = 0;
    const std::string version = ExtSupport1SystemVersion(major, minor, true, true, false, true);
    std::int64_t used = 0;
    std::int64_t free = 0;
    std::int64_t total = 0;
    MEMORYSTATUSEX status{};
    status.dwLength = sizeof(status);
    if (::GlobalMemoryStatusEx(&status)) {
        constexpr std::uint64_t megabyte = 1024ULL * 1024ULL;
        total = static_cast<std::int64_t>(status.ullTotalPhys / megabyte);
        free = static_cast<std::int64_t>(status.ullAvailPhys / megabyte);
        used = total - free;
    }
    std::string memory;
    if (total > 0) {
        memory = "内存 " + std::to_string(used) + "/" + std::to_string(total) + " MB";
    }
    return version + "\r\nCPU " + ExtSupport1SystemCpuName() + "\r\n" + memory;
}
