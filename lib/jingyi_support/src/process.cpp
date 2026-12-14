#include "jingyi_process.h"

#include "jingyi_internal.h"

#include <psapi.h>
#include <tlhelp32.h>
#include <winternl.h>

#include <algorithm>
#include <cstdio>
#include <cwchar>
#include <vector>

namespace {

HANDLE OpenQuery(std::int32_t pid) {
    HANDLE handle = ::OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE,
                                  static_cast<DWORD>(pid));
    if (handle == nullptr) {
        handle = ::OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, FALSE,
                               static_cast<DWORD>(pid));
    }
    return handle;
}

bool IsDigits(const std::string &value) {
    return !value.empty() && std::all_of(value.begin(), value.end(),
                                         [](unsigned char character) {
                                             return character >= '0' && character <= '9';
                                         });
}

std::int32_t ResolvePid(const std::string &id_or_name) {
    if (IsDigits(id_or_name)) {
        try {
            return static_cast<std::int32_t>(std::stoll(id_or_name));
        } catch (...) {
            return 0;
        }
    }
    return JingYiProcessIdByName(id_or_name, false);
}

std::wstring ProcessPathWide(std::int32_t pid) {
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return {};
    }
    std::wstring buffer(32768, L'\0');
    DWORD size = static_cast<DWORD>(buffer.size());
    const bool ok = ::QueryFullProcessImageNameW(handle, 0, buffer.data(), &size) != FALSE;
    ::CloseHandle(handle);
    if (!ok) {
        return {};
    }
    buffer.resize(size);
    return buffer;
}

}  // namespace

bool JingYiProcessTerminate(std::int32_t pid) {
    const DWORD target = pid == 0 ? ::GetCurrentProcessId() : static_cast<DWORD>(pid);
    HANDLE handle = ::OpenProcess(PROCESS_TERMINATE, FALSE, target);
    if (handle == nullptr) {
        return false;
    }
    const bool ok = ::TerminateProcess(handle, 0) != FALSE;
    ::CloseHandle(handle);
    return ok;
}

bool JingYiProcessExists(const std::string &name, bool case_sensitive) {
    return JingYiProcessIdByName(name, case_sensitive) != 0;
}

std::int32_t JingYiProcessIdByName(const std::string &name, bool case_sensitive) {
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    std::int32_t result = 0;
    if (::Process32FirstW(snapshot, &entry)) {
        do {
            const std::string current = jingyi::WideToUtf8(entry.szExeFile);
            const bool match = case_sensitive ? current == name : jingyi::IEquals(current, name);
            if (match) {
                result = static_cast<std::int32_t>(entry.th32ProcessID);
                break;
            }
        } while (::Process32NextW(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return result;
}

std::string JingYiProcessNameById(std::int32_t pid) {
    const std::wstring path = ProcessPathWide(pid);
    if (path.empty()) {
        return {};
    }
    const std::size_t slash = path.find_last_of(L"\\/");
    return jingyi::WideToUtf8(slash == std::wstring::npos ? path : path.substr(slash + 1));
}

std::string JingYiProcessPath(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    return jingyi::WideToUtf8(ProcessPathWide(pid));
}

std::int32_t JingYiProcessCurrentId() {
    return static_cast<std::int32_t>(::GetCurrentProcessId());
}

std::int32_t JingYiProcessParentId(const std::string &id_or_name) {
    const std::int32_t pid = ResolvePid(id_or_name);
    if (pid == 0) {
        return -1;
    }
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return -1;
    }
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    std::int32_t parent = -1;
    if (::Process32FirstW(snapshot, &entry)) {
        do {
            if (static_cast<std::int32_t>(entry.th32ProcessID) == pid) {
                parent = static_cast<std::int32_t>(entry.th32ParentProcessID);
                break;
            }
        } while (::Process32NextW(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return parent;
}

std::int32_t JingYiProcessEnum(std::vector<std::string> &names,
                               std::vector<std::int32_t> &ids) {
    names.clear();
    ids.clear();
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    if (::Process32FirstW(snapshot, &entry)) {
        do {
            names.push_back(jingyi::WideToUtf8(entry.szExeFile));
            ids.push_back(static_cast<std::int32_t>(entry.th32ProcessID));
        } while (::Process32NextW(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return static_cast<std::int32_t>(ids.size());
}

std::int32_t JingYiProcessPriority(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return -1;
    }
    const DWORD priority = ::GetPriorityClass(handle);
    ::CloseHandle(handle);
    switch (priority) {
    case HIGH_PRIORITY_CLASS: return 0;
    case ABOVE_NORMAL_PRIORITY_CLASS: return 1;
    case REALTIME_PRIORITY_CLASS: return 2;
    case NORMAL_PRIORITY_CLASS: return 3;
    case BELOW_NORMAL_PRIORITY_CLASS: return 4;
    case IDLE_PRIORITY_CLASS: return 5;
    default: return -1;
    }
}

std::int32_t JingYiProcessThreadCount(const std::string &id_or_name) {
    const std::int32_t pid = ResolvePid(id_or_name);
    if (pid == 0) {
        return -1;
    }
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return -1;
    }
    THREADENTRY32 entry{};
    entry.dwSize = sizeof(entry);
    std::int32_t count = 0;
    if (::Thread32First(snapshot, &entry)) {
        do {
            if (static_cast<std::int32_t>(entry.th32OwnerProcessID) == pid) {
                ++count;
            }
        } while (::Thread32Next(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return count;
}

std::int64_t JingYiProcessMemoryUsage(std::int32_t pid) {
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return 0;
    }
    PROCESS_MEMORY_COUNTERS counters{};
    const bool ok = ::GetProcessMemoryInfo(handle, &counters, sizeof(counters)) != FALSE;
    ::CloseHandle(handle);
    return ok ? static_cast<std::int64_t>(counters.WorkingSetSize) : 0;
}

std::intptr_t JingYiProcessOpen(std::intptr_t handle_or_pid) {
    DWORD pid = static_cast<DWORD>(handle_or_pid);
    if (reinterpret_cast<HWND>(handle_or_pid) != nullptr &&
        ::IsWindow(reinterpret_cast<HWND>(handle_or_pid))) {
        ::GetWindowThreadProcessId(reinterpret_cast<HWND>(handle_or_pid), &pid);
    }
    const DWORD access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_TERMINATE |
                         SYNCHRONIZE;
    HANDLE handle = ::OpenProcess(access, FALSE, pid);
    if (handle == nullptr) {
        handle = ::OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    }
    return reinterpret_cast<std::intptr_t>(handle);
}

bool JingYiProcessClose(std::intptr_t handle) {
    return handle != 0 && ::CloseHandle(reinterpret_cast<HANDLE>(handle)) != FALSE;
}

std::string JingYiProcessStartTime(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return {};
    }
    FILETIME creation{}, exit{}, kernel{}, user{};
    const bool ok = ::GetProcessTimes(handle, &creation, &exit, &kernel, &user) != FALSE;
    ::CloseHandle(handle);
    if (!ok) {
        return {};
    }
    FILETIME local{};
    SYSTEMTIME system{};
    if (!::FileTimeToLocalFileTime(&creation, &local) ||
        !::FileTimeToSystemTime(&local, &system)) {
        return {};
    }
    char buffer[32]{};
    std::snprintf(buffer, sizeof(buffer), "%04d%02d%02d%02d%02d%02d",
                  system.wYear, system.wMonth, system.wDay, system.wHour, system.wMinute,
                  system.wSecond);
    return buffer;
}

bool JingYiProcessElevateDebug(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    HANDLE process = ::OpenProcess(PROCESS_QUERY_INFORMATION, FALSE, static_cast<DWORD>(pid));
    if (process == nullptr) {
        return false;
    }
    HANDLE token = nullptr;
    bool ok = false;
    if (::OpenProcessToken(process, TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, &token)) {
        LUID luid{};
        if (::LookupPrivilegeValueW(nullptr, L"SeDebugPrivilege", &luid)) {
            TOKEN_PRIVILEGES privileges{};
            privileges.PrivilegeCount = 1;
            privileges.Privileges[0].Luid = luid;
            privileges.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED;
            ok = ::AdjustTokenPrivileges(token, FALSE, &privileges, sizeof(privileges), nullptr,
                                         nullptr) != FALSE &&
                 ::GetLastError() == ERROR_SUCCESS;
        }
        ::CloseHandle(token);
    }
    ::CloseHandle(process);
    return ok;
}

bool JingYiProcessIs64Bit(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return false;
    }
    BOOL wow64 = FALSE;
    const bool queried = ::IsWow64Process(handle, &wow64) != FALSE;
    ::CloseHandle(handle);
    if (!queried || wow64) {
        return false;
    }
    BOOL self_wow64 = FALSE;
    ::IsWow64Process(::GetCurrentProcess(), &self_wow64);
    return sizeof(void *) == 8 || self_wow64 != FALSE;
}

std::int32_t JingYiProcessHandleCount(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return -1;
    }
    DWORD count = 0;
    const bool ok = ::GetProcessHandleCount(handle, &count) != FALSE;
    ::CloseHandle(handle);
    return ok ? static_cast<std::int32_t>(count) : -1;
}

std::int32_t JingYiProcessSessionId(std::int32_t pid) {
    DWORD session = 0;
    if (!::ProcessIdToSessionId(static_cast<DWORD>(pid), &session)) {
        return -1;
    }
    return static_cast<std::int32_t>(session);
}

std::string JingYiProcessUserName(std::int32_t pid) {
    HANDLE process = OpenQuery(pid);
    if (process == nullptr) {
        return {};
    }
    HANDLE token = nullptr;
    if (!::OpenProcessToken(process, TOKEN_QUERY, &token)) {
        ::CloseHandle(process);
        return {};
    }
    DWORD size = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &size);
    std::string result;
    if (size > 0) {
        std::vector<std::uint8_t> buffer(size);
        if (::GetTokenInformation(token, TokenUser, buffer.data(), size, &size)) {
            const auto *user = reinterpret_cast<const TOKEN_USER *>(buffer.data());
            wchar_t name[256]{};
            wchar_t domain[256]{};
            DWORD name_length = 256;
            DWORD domain_length = 256;
            SID_NAME_USE use{};
            if (::LookupAccountSidW(nullptr, user->User.Sid, name, &name_length, domain,
                                    &domain_length, &use)) {
                result = jingyi::WideToUtf8(std::wstring(domain, domain_length)) + "\\" +
                         jingyi::WideToUtf8(std::wstring(name, name_length));
            }
        }
    }
    ::CloseHandle(token);
    ::CloseHandle(process);
    return result;
}

namespace {

bool AdjustProcessState(std::int32_t pid, const char *function_name) {
    HMODULE module = ::GetModuleHandleW(L"ntdll.dll");
    if (module == nullptr) {
        return false;
    }
    using NtProcessStatePtr = LONG(WINAPI *)(HANDLE);
    auto function = reinterpret_cast<NtProcessStatePtr>(
        ::GetProcAddress(module, function_name));
    if (function == nullptr) {
        return false;
    }
    HANDLE handle = ::OpenProcess(PROCESS_SUSPEND_RESUME, FALSE, static_cast<DWORD>(pid));
    if (handle == nullptr) {
        return false;
    }
    const LONG status = function(handle);
    ::CloseHandle(handle);
    return status == 0;
}

}  // namespace

void JingYiProcessPause(std::int32_t pid, bool state) {
    AdjustProcessState(pid, state ? "NtSuspendProcess" : "NtResumeProcess");
}

std::vector<std::uint8_t> JingYiProcessPathWide(std::int32_t pid) {
    if (pid == 0) {
        pid = static_cast<std::int32_t>(::GetCurrentProcessId());
    }
    const std::string path = JingYiProcessPath(pid);
    const std::wstring wide = jingyi::Utf8ToWide(path);
    const auto *bytes = reinterpret_cast<const std::uint8_t *>(wide.c_str());
    return std::vector<std::uint8_t>(bytes, bytes + (wide.size() + 1) * sizeof(wchar_t));
}

std::string JingYiProcessCommandLine(std::int32_t pid) {
    using NtQueryInformationProcessPtr = LONG(WINAPI *)(HANDLE, ULONG, PVOID, ULONG, PULONG);
    HMODULE module = ::GetModuleHandleW(L"ntdll.dll");
    if (module == nullptr) {
        return {};
    }
    auto query = reinterpret_cast<NtQueryInformationProcessPtr>(
        ::GetProcAddress(module, "NtQueryInformationProcess"));
    if (query == nullptr) {
        return {};
    }
    HANDLE handle = OpenQuery(pid);
    if (handle == nullptr) {
        return {};
    }
    ULONG size = 0;
    query(handle, 60, nullptr, 0, &size);
    std::string result;
    if (size > 0) {
        std::vector<std::uint8_t> buffer(size + 0x100);
        if (query(handle, 60, buffer.data(), static_cast<ULONG>(buffer.size()), &size) == 0) {
            struct CommandLineInfo {
                UNICODE_STRING text;
            };
            const auto *info = reinterpret_cast<const CommandLineInfo *>(buffer.data());
            if (info->text.Buffer != nullptr && info->text.Length > 0) {
                result = jingyi::WideToUtf8(
                    std::wstring(info->text.Buffer, info->text.Length / sizeof(wchar_t)));
            }
        }
    }
    ::CloseHandle(handle);
    return result;
}

std::int32_t JingYiProcessChildId(std::int32_t pid, const std::string &name) {
    HANDLE snapshot = ::CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    std::int32_t result = 0;
    if (::Process32FirstW(snapshot, &entry)) {
        do {
            if (static_cast<std::int32_t>(entry.th32ParentProcessID) == pid &&
                jingyi::IEquals(jingyi::WideToUtf8(entry.szExeFile), name)) {
                result = static_cast<std::int32_t>(entry.th32ProcessID);
                break;
            }
        } while (::Process32NextW(snapshot, &entry));
    }
    ::CloseHandle(snapshot);
    return result;
}

bool JingYiProcessIdValid(std::int32_t pid) {
    if (pid <= 0) {
        return false;
    }
    HANDLE handle = ::OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE,
                                  static_cast<DWORD>(pid));
    if (handle == nullptr) {
        return false;
    }
    DWORD code = 0;
    const bool alive = ::GetExitCodeProcess(handle, &code) != FALSE && code == STILL_ACTIVE;
    ::CloseHandle(handle);
    return alive;
}
