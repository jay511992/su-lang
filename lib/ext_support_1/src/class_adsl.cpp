#include "ext_support_1_class_adsl.h"

#include "ext_support_1_class_internal.h"

#include <ras.h>
#include <raserror.h>
#include <wininet.h>
#include <iphlpapi.h>
#include <lmcons.h>
#include <regex>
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

struct State {
    std::unordered_map<std::int32_t, HRASCONN> connections;
    std::int32_t next_id = 1;
};

std::vector<std::wstring> EntryNames() {
    std::vector<std::wstring> result;
    DWORD size = 0;
    DWORD count = 0;
    ::RasEnumEntriesW(nullptr, nullptr, nullptr, &size, &count);
    if (size == 0) {
        return result;
    }
    std::vector<std::uint8_t> buffer(size);
    auto *entries = reinterpret_cast<LPRASENTRYNAMEW>(buffer.data());
    entries[0].dwSize = sizeof(RASENTRYNAMEW);
    if (::RasEnumEntriesW(nullptr, nullptr, entries, &size, &count) == ERROR_SUCCESS) {
        for (DWORD index = 0; index < count; ++index) {
            result.push_back(entries[index].szEntryName);
        }
    }
    return result;
}

std::vector<RASCONNW> ActiveConnections() {
    std::vector<RASCONNW> result;
    DWORD size = sizeof(RASCONNW);
    DWORD count = 0;
    std::vector<RASCONNW> buffer(1);
    buffer[0].dwSize = sizeof(RASCONNW);
    if (::RasEnumConnectionsW(buffer.data(), &size, &count) == ERROR_BUFFER_TOO_SMALL) {
        buffer.resize(size / sizeof(RASCONNW) + 1);
        for (auto &entry : buffer) {
            entry.dwSize = sizeof(RASCONNW);
        }
        count = 0;
        if (::RasEnumConnectionsW(buffer.data(), &size, &count) != ERROR_SUCCESS) {
            return result;
        }
    }
    for (DWORD index = 0; index < count && index < buffer.size(); ++index) {
        result.push_back(buffer[index]);
    }
    return result;
}

bool Dial(const std::wstring &entry, const std::wstring &user,
          const std::wstring &password, HRASCONN &connection) {
    RASDIALPARAMSW params{};
    params.dwSize = sizeof(params);
    const std::size_t entry_size = std::min(entry.size(), static_cast<std::size_t>(RAS_MaxEntryName));
    for (std::size_t index = 0; index < entry_size; ++index) {
        params.szEntryName[index] = entry[index];
    }
    const std::size_t user_size = std::min(user.size(), static_cast<std::size_t>(UNLEN));
    for (std::size_t index = 0; index < user_size; ++index) {
        params.szUserName[index] = user[index];
    }
    const std::size_t password_size = std::min(password.size(), static_cast<std::size_t>(PWLEN));
    for (std::size_t index = 0; index < password_size; ++index) {
        params.szPassword[index] = password[index];
    }
    return ::RasDialW(nullptr, nullptr, &params, 0, nullptr, &connection) == ERROR_SUCCESS;
}

bool HangUpAll() {
    bool ok = true;
    for (const auto &connection : ActiveConnections()) {
        ok = ::RasHangUpW(connection.hrasconn) == ERROR_SUCCESS && ok;
    }
    return ok;
}

std::string ExternalIp() {
    HINTERNET session = ::InternetOpenW(L"SuLangExtSupport1", INTERNET_OPEN_TYPE_PRECONFIG,
                                        nullptr, nullptr, 0);
    if (session == nullptr) {
        return {};
    }
    HINTERNET request = ::InternetOpenUrlW(session, L"http://myip.ipip.net", nullptr, 0,
                                           INTERNET_FLAG_NO_CACHE_WRITE | INTERNET_FLAG_RELOAD, 0);
    std::string text;
    if (request != nullptr) {
        char buffer[1024]{};
        DWORD read = 0;
        while (::InternetReadFile(request, buffer, sizeof(buffer) - 1, &read) && read > 0) {
            text.append(buffer, read);
        }
        ::InternetCloseHandle(request);
    }
    ::InternetCloseHandle(session);
    static const std::regex pattern(R"((\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}))");
    std::smatch match;
    return std::regex_search(text, match, pattern) ? match[1].str() : std::string();
}

std::int32_t RegisterConnection(const std::shared_ptr<State> &state, HRASCONN connection) {
    if (!state) {
        return 0;
    }
    const std::int32_t id = state->next_id++;
    state->connections.emplace(id, connection);
    return id;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1AdslHandle ExtSupport1AdslCreate() {
    return Table().Create();
}

bool ExtSupport1AdslRelease(ExtSupport1AdslHandle self) {
    auto state = Table().Get(self);
    if (state) {
        for (const auto &entry : state->connections) {
            ::RasHangUpW(entry.second);
        }
        state->connections.clear();
    }
    return Table().Release(self);
}

// @class ADSL拨号类
// @method _取本机IP
std::int32_t ExtSupport1AdslM01(ExtSupport1AdslHandle self, std::vector<std::string> & p1) {
    (void)self;
    (void)p1;
    p1.clear();
    DWORD size = 0;
    ::GetIpAddrTable(nullptr, &size, TRUE);
    if (size == 0) {
        return 0;
    }
    std::vector<std::uint8_t> buffer(size);
    auto *table = reinterpret_cast<MIB_IPADDRTABLE *>(buffer.data());
    if (::GetIpAddrTable(table, &size, TRUE) != NO_ERROR) {
        return 0;
    }
    for (DWORD index = 0; index < table->dwNumEntries; ++index) {
        const DWORD address = table->table[index].dwAddr;
        p1.push_back(std::to_string(address & 0xFF) + "." +
                     std::to_string((address >> 8) & 0xFF) + "." +
                     std::to_string((address >> 16) & 0xFF) + "." +
                     std::to_string((address >> 24) & 0xFF));
    }
    return static_cast<std::int32_t>(p1.size());
}

// @class ADSL拨号类
// @method 拨号
std::int32_t ExtSupport1AdslM02(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HRASCONN connection = nullptr;
    if (!Dial(ext_support_1::Wide(p1), ext_support_1::Wide(p2), ext_support_1::Wide(p3), connection)) {
        return 0;
    }
    return RegisterConnection(Table().Get(self), connection);
}

// @class ADSL拨号类
// @method 拨号_cmd
void ExtSupport1AdslM03(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HRASCONN connection = nullptr;
    if (Dial(ext_support_1::Wide(p1), ext_support_1::Wide(p2), ext_support_1::Wide(p3), connection)) {
        RegisterConnection(Table().Get(self), connection);
    }
}

// @class ADSL拨号类
// @method 创建新拨号连接
bool ExtSupport1AdslM04(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3, std::int32_t p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    const std::wstring name = ext_support_1::Wide(p1);
    RASENTRYW entry{};
    entry.dwSize = sizeof(entry);
    DWORD size = sizeof(entry);
    const DWORD status = ::RasGetEntryPropertiesW(nullptr, name.c_str(),
        reinterpret_cast<LPRASENTRYW>(&entry), &size, nullptr, nullptr);
    (void)status;
    entry.dwSize = sizeof(entry);
    entry.dwfOptions |= RASEO_RemoteDefaultGateway;
    entry.dwType = p4 == 1 ? RASET_Vpn : RASET_Broadband;
    if (entry.dwType == RASET_Broadband) {
        entry.dwfOptions |= RASEO_RequireEncryptedPw;
    }
    const DWORD result = ::RasSetEntryPropertiesW(nullptr, name.c_str(),
        reinterpret_cast<LPRASENTRYW>(&entry), sizeof(entry), nullptr, 0);
    if (result != ERROR_SUCCESS) {
        return false;
    }
    RASCREDENTIALSW credentials{};
    credentials.dwSize = sizeof(credentials);
    credentials.dwMask = RASCM_UserName | RASCM_Password;
    const std::wstring user = ext_support_1::Wide(p2);
    const std::wstring password = ext_support_1::Wide(p3);
    for (std::size_t index = 0; index < user.size() && index < UNLEN; ++index) {
        credentials.szUserName[index] = user[index];
    }
    for (std::size_t index = 0; index < password.size() && index < PWLEN; ++index) {
        credentials.szPassword[index] = password[index];
    }
    return ::RasSetCredentialsW(nullptr, name.c_str(), &credentials, FALSE) == ERROR_SUCCESS;
}

// @class ADSL拨号类
// @method 断开
bool ExtSupport1AdslM05(ExtSupport1AdslHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    if (state->connections.empty()) {
        return HangUpAll();
    }
    bool ok = true;
    for (const auto &entry : state->connections) {
        ok = ::RasHangUpW(entry.second) == ERROR_SUCCESS && ok;
    }
    state->connections.clear();
    return ok;
}

// @class ADSL拨号类
// @method 断开_cmd
bool ExtSupport1AdslM06(ExtSupport1AdslHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    const std::wstring name = ext_support_1::Wide(p1);
    for (const auto &connection : ActiveConnections()) {
        if (std::wstring(connection.szEntryName) == name) {
            return ::RasHangUpW(connection.hrasconn) == ERROR_SUCCESS;
        }
    }
    return false;
}

// @class ADSL拨号类
// @method 断开所有连接
void ExtSupport1AdslM07(ExtSupport1AdslHandle self) {
    (void)self;
    HangUpAll();
    auto state = Table().Get(self);
    if (state) {
        state->connections.clear();
    }
}

// @class ADSL拨号类
// @method 连接是否存在
bool ExtSupport1AdslM08(ExtSupport1AdslHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    const std::wstring name = ext_support_1::Wide(p1);
    for (const auto &entry : EntryNames()) {
        if (entry == name) {
            return true;
        }
    }
    return false;
}

// @class ADSL拨号类
// @method 取宽带用户名密码
bool ExtSupport1AdslM09(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    const std::wstring name = ext_support_1::Wide(p1);
    RASCREDENTIALSW credentials{};
    credentials.dwSize = sizeof(credentials);
    credentials.dwMask = RASCM_UserName | RASCM_Password;
    if (::RasGetCredentialsW(nullptr, name.c_str(), &credentials) != ERROR_SUCCESS) {
        return false;
    }
    return credentials.szUserName[0] != L'\0';
}

// @class ADSL拨号类
// @method 取连接名称
std::string ExtSupport1AdslM10(ExtSupport1AdslHandle self, std::int32_t p1, std::vector<std::string> & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    p2.clear();
    const auto names = EntryNames();
    for (const auto &entry : names) {
        p2.push_back(ext_support_1::Utf8(entry));
    }
    if (p1 <= 0 || static_cast<std::size_t>(p1) > names.size()) {
        return {};
    }
    return ext_support_1::Utf8(names[static_cast<std::size_t>(p1 - 1)]);
}

// @class ADSL拨号类
// @method 取连接数量
std::int32_t ExtSupport1AdslM11(ExtSupport1AdslHandle self) {
    (void)self;
    return static_cast<std::int32_t>(EntryNames().size());
}

// @class ADSL拨号类
// @method 取连接状态
bool ExtSupport1AdslM12(ExtSupport1AdslHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    const std::wstring name = ext_support_1::Wide(p1);
    for (const auto &connection : ActiveConnections()) {
        if (std::wstring(connection.szEntryName) == name) {
            RASCONNSTATUSW status{};
            status.dwSize = sizeof(status);
            return ::RasGetConnectStatusW(connection.hrasconn, &status) == ERROR_SUCCESS &&
                   status.rasconnstate == RASCS_Connected;
        }
    }
    return false;
}

// @class ADSL拨号类
// @method 取外网IP
std::string ExtSupport1AdslM13(ExtSupport1AdslHandle self) {
    (void)self;
    return ExternalIp();
}

// @class ADSL拨号类
// @method 删除拨号连接
void ExtSupport1AdslM14(ExtSupport1AdslHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    ::RasDeleteEntryW(nullptr, ext_support_1::Wide(p1).c_str());
}

// @class ADSL拨号类
// @method 设置拨号连接
bool ExtSupport1AdslM15(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    RASCREDENTIALSW credentials{};
    credentials.dwSize = sizeof(credentials);
    credentials.dwMask = RASCM_UserName | RASCM_Password;
    const std::wstring user = ext_support_1::Wide(p2);
    const std::wstring password = ext_support_1::Wide(p3);
    for (std::size_t index = 0; index < user.size() && index < UNLEN; ++index) {
        credentials.szUserName[index] = user[index];
    }
    for (std::size_t index = 0; index < password.size() && index < PWLEN; ++index) {
        credentials.szPassword[index] = password[index];
    }
    return ::RasSetCredentialsW(nullptr, ext_support_1::Wide(p1).c_str(), &credentials, FALSE) == ERROR_SUCCESS;
}

// @class ADSL拨号类
// @method 重拨
std::string ExtSupport1AdslM16(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HangUpAll();
    auto state = Table().Get(self);
    if (state) {
        state->connections.clear();
    }
    HRASCONN connection = nullptr;
    if (!Dial(ext_support_1::Wide(p1), ext_support_1::Wide(p2), ext_support_1::Wide(p3), connection)) {
        return {};
    }
    RegisterConnection(state, connection);
    return ExternalIp();
}

// @class ADSL拨号类
// @method 重拨_cmd
void ExtSupport1AdslM17(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HangUpAll();
    HRASCONN connection = nullptr;
    if (Dial(ext_support_1::Wide(p1), ext_support_1::Wide(p2), ext_support_1::Wide(p3), connection)) {
        RegisterConnection(Table().Get(self), connection);
    }
}
