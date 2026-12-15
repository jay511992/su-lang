#include "ext_support_1_class_service.h"

#include "ext_support_1_class_internal.h"

#include <winsvc.h>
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

struct ServiceInfo {
    std::wstring name;
    std::wstring display;
    DWORD state = 0;
    DWORD type = 0;
};

struct ServiceConfig {
    DWORD type = 0;
    DWORD start = 0;
    std::wstring path;
    std::wstring display;
    std::wstring account;
};

SC_HANDLE OpenManager(DWORD access = SC_MANAGER_ALL_ACCESS) {
    return ::OpenSCManagerW(nullptr, nullptr, access);
}

SC_HANDLE OpenNamed(const std::wstring &name, DWORD access) {
    SC_HANDLE manager = OpenManager(SC_MANAGER_CONNECT);
    if (manager == nullptr) {
        return nullptr;
    }
    SC_HANDLE service = ::OpenServiceW(manager, name.c_str(), access);
    ::CloseServiceHandle(manager);
    return service;
}

std::vector<ServiceInfo> Enumerate(DWORD type, DWORD state) {
    std::vector<ServiceInfo> result;
    SC_HANDLE manager = OpenManager(SC_MANAGER_ENUMERATE_SERVICE);
    if (manager == nullptr) {
        return result;
    }
    DWORD needed = 0;
    DWORD count = 0;
    DWORD resume = 0;
    ::EnumServicesStatusExW(manager, SC_ENUM_PROCESS_INFO, type, state, nullptr, 0,
                            &needed, &count, &resume, nullptr);
    if (needed == 0) {
        ::CloseServiceHandle(manager);
        return result;
    }
    std::vector<std::uint8_t> buffer(needed);
    if (!::EnumServicesStatusExW(manager, SC_ENUM_PROCESS_INFO, type, state, buffer.data(),
                                 needed, &needed, &count, &resume, nullptr)) {
        ::CloseServiceHandle(manager);
        return result;
    }
    auto *entries = reinterpret_cast<ENUM_SERVICE_STATUS_PROCESSW *>(buffer.data());
    for (DWORD index = 0; index < count; ++index) {
        ServiceInfo info;
        info.name = entries[index].lpServiceName == nullptr ? L"" : entries[index].lpServiceName;
        info.display = entries[index].lpDisplayName == nullptr ? L"" : entries[index].lpDisplayName;
        info.state = entries[index].ServiceStatusProcess.dwCurrentState;
        info.type = entries[index].ServiceStatusProcess.dwServiceType;
        result.push_back(info);
    }
    ::CloseServiceHandle(manager);
    return result;
}

bool QueryConfig(SC_HANDLE service, ServiceConfig &output) {
    if (service == nullptr) {
        return false;
    }
    DWORD needed = 0;
    ::QueryServiceConfigW(service, nullptr, 0, &needed);
    if (needed == 0) {
        return false;
    }
    std::vector<std::uint8_t> buffer(needed);
    auto *config = reinterpret_cast<LPQUERY_SERVICE_CONFIGW>(buffer.data());
    if (!::QueryServiceConfigW(service, config, needed, &needed)) {
        return false;
    }
    output.type = config->dwServiceType;
    output.start = config->dwStartType;
    output.path = config->lpBinaryPathName == nullptr ? L"" : config->lpBinaryPathName;
    output.display = config->lpDisplayName == nullptr ? L"" : config->lpDisplayName;
    output.account = config->lpServiceStartName == nullptr ? L"" : config->lpServiceStartName;
    return true;
}

std::wstring QueryDescription(SC_HANDLE service) {
    DWORD needed = 0;
    ::QueryServiceConfig2W(service, SERVICE_CONFIG_DESCRIPTION, nullptr, 0, &needed);
    if (needed == 0) {
        return {};
    }
    std::vector<std::uint8_t> buffer(needed);
    if (!::QueryServiceConfig2W(service, SERVICE_CONFIG_DESCRIPTION, buffer.data(), needed, &needed)) {
        return {};
    }
    auto *description = reinterpret_cast<LPSERVICE_DESCRIPTIONW>(buffer.data());
    return description->lpDescription == nullptr ? L"" : description->lpDescription;
}

DWORD QueryState(SC_HANDLE service) {
    SERVICE_STATUS status{};
    return ::QueryServiceStatus(service, &status) ? status.dwCurrentState : 0;
}

bool ChangeStart(SC_HANDLE service, DWORD start) {
    return ::ChangeServiceConfigW(service, SERVICE_NO_CHANGE, start, SERVICE_NO_CHANGE,
                                  nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr) != FALSE;
}

bool ChangePath(SC_HANDLE service, const std::wstring &path) {
    return ::ChangeServiceConfigW(service, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE,
                                  SERVICE_NO_CHANGE, path.c_str(), nullptr, nullptr,
                                  nullptr, nullptr, nullptr, nullptr) != FALSE;
}

bool StartByName(const std::wstring &name) {
    SC_HANDLE service = OpenNamed(name, SERVICE_START | SERVICE_QUERY_STATUS);
    if (service == nullptr) {
        return false;
    }
    const bool ok = ::StartServiceW(service, 0, nullptr) != FALSE || QueryState(service) == SERVICE_RUNNING;
    ::CloseServiceHandle(service);
    return ok;
}

bool ControlByName(const std::wstring &name, DWORD control) {
    SC_HANDLE service = OpenNamed(name, SERVICE_STOP | SERVICE_PAUSE_CONTINUE | SERVICE_QUERY_STATUS);
    if (service == nullptr) {
        return false;
    }
    SERVICE_STATUS status{};
    const bool ok = ::ControlService(service, control, &status) != FALSE;
    ::CloseServiceHandle(service);
    return ok;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1ServiceHandle ExtSupport1ServiceCreate() {
    return Table().Create();
}

bool ExtSupport1ServiceRelease(ExtSupport1ServiceHandle self) {
    return Table().Release(self);
}

// @class 类_系统服务
// @method 安装服务
bool ExtSupport1ServiceM01(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2, const std::string & p3, const std::string & p4, bool p5, std::int32_t p6, std::int32_t p7, const std::string & p8, const std::string & p9, const std::string & p10) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    (void)p5;
    (void)p6;
    (void)p7;
    (void)p8;
    (void)p9;
    (void)p10;
    SC_HANDLE manager = OpenManager();
    if (manager == nullptr) {
        return false;
    }
    const std::wstring name = ext_support_1::Wide(p1);
    const std::wstring display = ext_support_1::Wide(p2);
    const std::wstring path = ext_support_1::Wide(p3);
    const DWORD type = (p6 != 0 ? static_cast<DWORD>(p6) : SERVICE_WIN32_OWN_PROCESS) |
                       (p5 ? SERVICE_INTERACTIVE_PROCESS : 0);
    const DWORD start = p7 != 0 ? static_cast<DWORD>(p7) : SERVICE_DEMAND_START;
    std::wstring dependencies = ext_support_1::Wide(p8);
    std::replace(dependencies.begin(), dependencies.end(), L',', L'\0');
    dependencies.append(2, L'\0');
    SC_HANDLE service = ::CreateServiceW(manager, name.c_str(), display.c_str(),
        SERVICE_ALL_ACCESS, type, start, SERVICE_ERROR_NORMAL, path.c_str(),
        nullptr, nullptr, p8.empty() ? nullptr : dependencies.c_str(),
        p9.empty() ? nullptr : ext_support_1::Wide(p9).c_str(),
        p10.empty() ? nullptr : ext_support_1::Wide(p10).c_str());
    if (service == nullptr) {
        ::CloseServiceHandle(manager);
        return false;
    }
    if (!p4.empty()) {
        const std::wstring text = ext_support_1::Wide(p4);
        SERVICE_DESCRIPTIONW description{const_cast<LPWSTR>(text.c_str())};
        ::ChangeServiceConfig2W(service, SERVICE_CONFIG_DESCRIPTION, &description);
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
    return true;
}

// @class 类_系统服务
// @method 恢复服务
bool ExtSupport1ServiceM02(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    return StartByName(ext_support_1::Wide(p1));
}

// @class 类_系统服务
// @method 开始服务
bool ExtSupport1ServiceM03(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    return StartByName(ext_support_1::Wide(p1));
}

// @class 类_系统服务
// @method 枚举服务
std::int32_t ExtSupport1ServiceM04(ExtSupport1ServiceHandle self, std::int32_t p1, std::vector<std::string> & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    p2.clear();
    const DWORD type = p1 != 0 ? static_cast<DWORD>(p1) : SERVICE_WIN32;
    for (const auto &info : Enumerate(type, SERVICE_STATE_ALL)) {
        p2.push_back(ext_support_1::Utf8(info.name));
    }
    return static_cast<std::int32_t>(p2.size());
}

// @class 类_系统服务
// @method 枚举服务Ex
std::int32_t ExtSupport1ServiceM05(ExtSupport1ServiceHandle self, std::int32_t p1, std::vector<std::string> & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    p2.clear();
    const DWORD state = p1 != 0 ? static_cast<DWORD>(p1) : SERVICE_STATE_ALL;
    for (const auto &info : Enumerate(SERVICE_WIN32, state)) {
        p2.push_back(ext_support_1::Utf8(info.name));
    }
    return static_cast<std::int32_t>(p2.size());
}

// @class 类_系统服务
// @method 取登录类型
std::string ExtSupport1ServiceM06(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    ServiceConfig config;
    const bool ok = QueryConfig(service, config);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok ? ext_support_1::Utf8(config.account) : std::string();
}

// @class 类_系统服务
// @method 取服务类型
std::int32_t ExtSupport1ServiceM07(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    ServiceConfig config;
    const bool ok = QueryConfig(service, config);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok ? static_cast<std::int32_t>(config.type) : 0;
}

// @class 类_系统服务
// @method 取服务描述
std::string ExtSupport1ServiceM08(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    const std::wstring text = QueryDescription(service);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ext_support_1::Utf8(text);
}

// @class 类_系统服务
// @method 取服务名称
std::string ExtSupport1ServiceM09(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    const std::wstring display = ext_support_1::Wide(p1);
    for (const auto &info : Enumerate(SERVICE_WIN32, SERVICE_STATE_ALL)) {
        if (info.display == display) {
            return ext_support_1::Utf8(info.name);
        }
    }
    return {};
}

// @class 类_系统服务
// @method 取服务数
std::int32_t ExtSupport1ServiceM10(ExtSupport1ServiceHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    const DWORD state = p1 != 0 ? static_cast<DWORD>(p1) : SERVICE_STATE_ALL;
    return static_cast<std::int32_t>(Enumerate(SERVICE_WIN32, state).size());
}

// @class 类_系统服务
// @method 取服务状态
std::int32_t ExtSupport1ServiceM11(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_STATUS);
    const DWORD state = QueryState(service);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return static_cast<std::int32_t>(state);
}

// @class 类_系统服务
// @method 取启动类型
std::int32_t ExtSupport1ServiceM12(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    ServiceConfig config;
    const bool ok = QueryConfig(service, config);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok ? static_cast<std::int32_t>(config.start) : 0;
}

// @class 类_系统服务
// @method 取文件路径
std::string ExtSupport1ServiceM13(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    ServiceConfig config;
    const bool ok = QueryConfig(service, config);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok ? ext_support_1::Utf8(config.path) : std::string();
}

// @class 类_系统服务
// @method 取显示名称
std::string ExtSupport1ServiceM14(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_CONFIG);
    ServiceConfig config;
    const bool ok = QueryConfig(service, config);
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok ? ext_support_1::Utf8(config.display) : std::string();
}

// @class 类_系统服务
// @method 取指定服务信息
void ExtSupport1ServiceM15(ExtSupport1ServiceHandle self, const std::string & p1, std::int32_t p2, std::vector<std::string> & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    p3.clear();
    const DWORD wanted = p2 != 0 ? static_cast<DWORD>(p2) : SERVICE_STATE_ALL;
    for (const auto &info : Enumerate(SERVICE_WIN32, wanted)) {
        if (!p1.empty() && info.name != ext_support_1::Wide(p1)) {
            continue;
        }
        p3.push_back(ext_support_1::Utf8(info.name));
        p3.push_back(ext_support_1::Utf8(info.display));
        p3.push_back(std::to_string(info.state));
        p3.push_back(std::to_string(info.type));
    }
}

// @class 类_系统服务
// @method 是否存在
bool ExtSupport1ServiceM16(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_QUERY_STATUS);
    if (service == nullptr) {
        return false;
    }
    ::CloseServiceHandle(service);
    return true;
}

// @class 类_系统服务
// @method 停止服务
bool ExtSupport1ServiceM17(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    return ControlByName(ext_support_1::Wide(p1), SERVICE_CONTROL_STOP);
}

// @class 类_系统服务
// @method 卸载服务
bool ExtSupport1ServiceM18(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), DELETE);
    if (service == nullptr) {
        return false;
    }
    const bool ok = ::DeleteService(service) != FALSE;
    ::CloseServiceHandle(service);
    return ok;
}

// @class 类_系统服务
// @method 暂停服务
bool ExtSupport1ServiceM19(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    return ControlByName(ext_support_1::Wide(p1), SERVICE_CONTROL_PAUSE);
}

// @class 类_系统服务
// @method 置服务描述
bool ExtSupport1ServiceM20(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_CHANGE_CONFIG);
    if (service == nullptr) {
        return false;
    }
    const std::wstring text = ext_support_1::Wide(p2);
    SERVICE_DESCRIPTIONW description{const_cast<LPWSTR>(text.c_str())};
    const bool ok = ::ChangeServiceConfig2W(service, SERVICE_CONFIG_DESCRIPTION, &description) != FALSE;
    ::CloseServiceHandle(service);
    return ok;
}

// @class 类_系统服务
// @method 置启动类型
bool ExtSupport1ServiceM21(ExtSupport1ServiceHandle self, const std::string & p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_CHANGE_CONFIG);
    const bool ok = ChangeStart(service, static_cast<DWORD>(p2));
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok;
}

// @class 类_系统服务
// @method 置文件路径
bool ExtSupport1ServiceM22(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    SC_HANDLE service = OpenNamed(ext_support_1::Wide(p1), SERVICE_CHANGE_CONFIG);
    const bool ok = ChangePath(service, ext_support_1::Wide(p2));
    if (service != nullptr) {
        ::CloseServiceHandle(service);
    }
    return ok;
}

// @class 类_系统服务
// @method 重启服务
bool ExtSupport1ServiceM23(ExtSupport1ServiceHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    const std::wstring name = ext_support_1::Wide(p1);
    SC_HANDLE probe = OpenNamed(name, SERVICE_QUERY_STATUS);
    const DWORD state = QueryState(probe);
    if (probe != nullptr) {
        ::CloseServiceHandle(probe);
    }
    if (state == SERVICE_RUNNING) {
        ControlByName(name, SERVICE_CONTROL_STOP);
    }
    return StartByName(name);
}
