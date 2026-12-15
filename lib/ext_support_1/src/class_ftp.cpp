#include "ext_support_1_class_ftp.h"

#include "ext_support_1_class_internal.h"

#include <wininet.h>
#include <fstream>
#include <chrono>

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
    HINTERNET session = nullptr;
    HINTERNET connection = nullptr;
};

bool IsConnected(const std::shared_ptr<State> &state) {
    return state && state->connection != nullptr;
}

void CloseSession(const std::shared_ptr<State> &state) {
    if (!state) {
        return;
    }
    if (state->connection != nullptr) {
        ::InternetCloseHandle(state->connection);
        state->connection = nullptr;
    }
    if (state->session != nullptr) {
        ::InternetCloseHandle(state->session);
        state->session = nullptr;
    }
}

std::int64_t FindSize(const WIN32_FIND_DATAW &data) {
    return (static_cast<std::int64_t>(data.nFileSizeHigh) << 32) | data.nFileSizeLow;
}

std::chrono::system_clock::time_point FindTime(const WIN32_FIND_DATAW &data, bool local) {
    FILETIME value = data.ftLastWriteTime;
    if (local) {
        FILETIME converted{};
        if (::FileTimeToLocalFileTime(&value, &converted)) {
            value = converted;
        }
    }
    return ext_support_1::FileTimeToTimePoint(value);
}

bool FindFirst(const std::shared_ptr<State> &state, const std::wstring &path,
               WIN32_FIND_DATAW &data, HINTERNET &search) {
    if (!IsConnected(state)) {
        return false;
    }
    search = ::FtpFindFirstFileW(state->connection, path.c_str(), &data, 0, 0);
    if (search == nullptr) {
        return false;
    }
    return true;
}

void CollectListing(const std::shared_ptr<State> &state, const std::wstring &pattern,
                   std::vector<std::string> &names, std::vector<std::int32_t> *attributes,
                   std::vector<std::int64_t> *sizes,
                   std::vector<ExtSupport1DateTime> *times, std::int32_t filter) {
    HINTERNET search = nullptr;
    WIN32_FIND_DATAW data{};
    if (!FindFirst(state, pattern, data, search)) {
        return;
    }
    do {
        if (filter != 0 && (data.dwFileAttributes & static_cast<DWORD>(filter)) == 0) {
            continue;
        }
        names.push_back(ext_support_1::Utf8(data.cFileName));
        if (attributes != nullptr) {
            attributes->push_back(static_cast<std::int32_t>(data.dwFileAttributes));
        }
        if (sizes != nullptr) {
            sizes->push_back(FindSize(data));
        }
        if (times != nullptr) {
            times->push_back(FindTime(data, true));
        }
    } while (::InternetFindNextFileW(search, &data));
    ::InternetCloseHandle(search);
}

std::int64_t DirectorySize(const std::shared_ptr<State> &state, const std::wstring &directory, int depth) {
    if (depth > 8 || !IsConnected(state)) {
        return 0;
    }
    std::vector<std::string> names;
    std::vector<std::int32_t> attributes;
    std::vector<std::int64_t> sizes;
    CollectListing(state, directory + L"/*", names, &attributes, &sizes, nullptr, 0);
    std::int64_t total = 0;
    for (std::size_t index = 0; index < names.size(); ++index) {
        if ((attributes[index] & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            total += DirectorySize(state, directory + L"/" + ext_support_1::Wide(names[index]), depth + 1);
        } else if (index < sizes.size()) {
            total += sizes[index];
        }
    }
    return total;
}

bool FileInfo(const std::shared_ptr<State> &state, const std::wstring &path, WIN32_FIND_DATAW &data) {
    HINTERNET search = nullptr;
    if (!FindFirst(state, path, data, search)) {
        return false;
    }
    ::InternetCloseHandle(search);
    return true;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1FtpHandle ExtSupport1FtpCreate() {
    return Table().Create();
}

bool ExtSupport1FtpRelease(ExtSupport1FtpHandle self) {
    CloseSession(Table().Get(self));
    return Table().Release(self);
}

// @class 类_FTP
// @method 断开FTP服务器
bool ExtSupport1FtpM01(ExtSupport1FtpHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    CloseSession(state);
    return true;
}

// @class 类_FTP
// @method 进度下载
bool ExtSupport1FtpM02(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, std::intptr_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    const bool ok = ::FtpGetFileW(state->connection, ext_support_1::Wide(p1).c_str(),
                                  ext_support_1::Wide(p2).c_str(), FALSE,
                                  FILE_ATTRIBUTE_NORMAL, FTP_TRANSFER_TYPE_BINARY, 0) != FALSE;
    if (ok && p3 != 0) {
        using Progress = void (*)(std::int64_t, std::int64_t);
        reinterpret_cast<Progress>(p3)(100, 100);
    }
    return ok;
}

// @class 类_FTP
// @method 连接FTP服务器
bool ExtSupport1FtpM03(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, const std::string & p3, std::int32_t p4, bool p5) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    (void)p5;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    CloseSession(state);
    state->session = ::InternetOpenW(L"SuLangExtSupport1", INTERNET_OPEN_TYPE_PRECONFIG,
                                     nullptr, nullptr, 0);
    if (state->session == nullptr) {
        return false;
    }
    state->connection = ::InternetConnectW(state->session, ext_support_1::Wide(p1).c_str(),
        p4 > 0 ? static_cast<INTERNET_PORT>(p4) : INTERNET_DEFAULT_FTP_PORT,
        p2.empty() ? nullptr : ext_support_1::Wide(p2).c_str(),
        p3.empty() ? nullptr : ext_support_1::Wide(p3).c_str(),
        INTERNET_SERVICE_FTP, p5 ? INTERNET_FLAG_PASSIVE : 0, 0);
    if (state->connection == nullptr) {
        CloseSession(state);
        return false;
    }
    return true;
}

// @class 类_FTP
// @method 目录创建
bool ExtSupport1FtpM04(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    return IsConnected(state) &&
           ::FtpCreateDirectoryW(state->connection, ext_support_1::Wide(p1).c_str()) != FALSE;
}

// @class 类_FTP
// @method 目录列表
std::int32_t ExtSupport1FtpM05(ExtSupport1FtpHandle self, const std::string & p1, std::int32_t p2, std::vector<std::string> & p3, std::vector<std::int32_t> & p4, std::vector<std::int64_t> & p5, std::vector<ExtSupport1DateTime> & p6) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    (void)p5;
    (void)p6;
    p3.clear();
    p4.clear();
    p5.clear();
    p6.clear();
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return 0;
    }
    CollectListing(state, p1.empty() ? L"*" : ext_support_1::Wide(p1), p3, &p4, &p5, &p6, p2);
    return static_cast<std::int32_t>(p3.size());
}

// @class 类_FTP
// @method 目录取大小
std::int64_t ExtSupport1FtpM06(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    return DirectorySize(Table().Get(self), ext_support_1::Wide(p1), 0);
}

// @class 类_FTP
// @method 目录取时间
ExtSupport1DateTime ExtSupport1FtpM07(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    if (!FileInfo(Table().Get(self), ext_support_1::Wide(p1), data)) {
        return {};
    }
    return FindTime(data, p2);
}

// @class 类_FTP
// @method 目录取属性
std::int32_t ExtSupport1FtpM08(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    if (!FileInfo(Table().Get(self), ext_support_1::Wide(p1), data)) {
        return 0;
    }
    return static_cast<std::int32_t>(data.dwFileAttributes);
}

// @class 类_FTP
// @method 目录删除
bool ExtSupport1FtpM09(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    return IsConnected(state) &&
           ::FtpRemoveDirectoryW(state->connection, ext_support_1::Wide(p1).c_str()) != FALSE;
}

// @class 类_FTP
// @method 目录上传
bool ExtSupport1FtpM10(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    const std::wstring remote = ext_support_1::Wide(p2);
    ::FtpCreateDirectoryW(state->connection, remote.c_str());
    WIN32_FIND_DATAW data{};
    const std::wstring pattern = ext_support_1::Wide(p1) + L"\\*";
    HANDLE search = ::FindFirstFileW(pattern.c_str(), &data);
    if (search == INVALID_HANDLE_VALUE) {
        return false;
    }
    bool ok = true;
    do {
        if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            if (p3) {
                ok = ::FtpCreateDirectoryW(state->connection,
                    (remote + L"/" + data.cFileName).c_str()) != FALSE && ok;
            }
            continue;
        }
        const std::wstring local = ext_support_1::Wide(p1) + L"\\" + data.cFileName;
        const std::wstring target = remote + L"/" + data.cFileName;
        ok = ::FtpPutFileW(state->connection, local.c_str(), target.c_str(),
                           FTP_TRANSFER_TYPE_BINARY, 0) != FALSE && ok;
    } while (::FindNextFileW(search, &data));
    ::FindClose(search);
    return ok;
}

// @class 类_FTP
// @method 目录是否存在
bool ExtSupport1FtpM11(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    return FileInfo(Table().Get(self), ext_support_1::Wide(p1), data);
}

// @class 类_FTP
// @method 目录下载
bool ExtSupport1FtpM12(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3, std::vector<std::string> & p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    p4.clear();
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    std::vector<std::string> names;
    std::vector<std::int32_t> attributes;
    CollectListing(state, ext_support_1::Wide(p1) + L"/*", names, &attributes, nullptr, nullptr, 0);
    bool ok = true;
    for (std::size_t index = 0; index < names.size(); ++index) {
        if ((attributes[index] & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            continue;
        }
        const std::wstring remote = ext_support_1::Wide(p1) + L"/" + ext_support_1::Wide(names[index]);
        const std::wstring local = ext_support_1::Wide(p2) + L"\\" + ext_support_1::Wide(names[index]);
        if (::FtpGetFileW(state->connection, remote.c_str(), local.c_str(),
                          p3 ? FALSE : TRUE, FILE_ATTRIBUTE_NORMAL,
                          FTP_TRANSFER_TYPE_BINARY, 0) != FALSE) {
            p4.push_back(names[index]);
        } else {
            ok = false;
        }
    }
    return ok;
}

// @class 类_FTP
// @method 取现行目录
std::string ExtSupport1FtpM13(ExtSupport1FtpHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return {};
    }
    wchar_t buffer[MAX_PATH]{};
    DWORD size = MAX_PATH;
    if (!::FtpGetCurrentDirectoryW(state->connection, buffer, &size)) {
        return {};
    }
    return ext_support_1::Utf8(buffer);
}

// @class 类_FTP
// @method 是否已连接
bool ExtSupport1FtpM14(ExtSupport1FtpHandle self) {
    (void)self;
    return IsConnected(Table().Get(self));
}

// @class 类_FTP
// @method 文件更名
bool ExtSupport1FtpM15(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    return IsConnected(state) &&
           ::FtpRenameFileW(state->connection, ext_support_1::Wide(p1).c_str(),
                            ext_support_1::Wide(p2).c_str()) != FALSE;
}

// @class 类_FTP
// @method 文件取大小
std::int64_t ExtSupport1FtpM16(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    WIN32_FIND_DATAW data{};
    return FileInfo(Table().Get(self), ext_support_1::Wide(p1), data) ? FindSize(data) : 0;
}

// @class 类_FTP
// @method 文件取时间
ExtSupport1DateTime ExtSupport1FtpM17(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    if (!FileInfo(Table().Get(self), ext_support_1::Wide(p1), data)) {
        return {};
    }
    return FindTime(data, p2);
}

// @class 类_FTP
// @method 文件取属性
std::int32_t ExtSupport1FtpM18(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    if (!FileInfo(Table().Get(self), ext_support_1::Wide(p1), data)) {
        return 0;
    }
    return static_cast<std::int32_t>(data.dwFileAttributes);
}

// @class 类_FTP
// @method 文件删除
bool ExtSupport1FtpM19(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    return IsConnected(state) &&
           ::FtpDeleteFileW(state->connection, ext_support_1::Wide(p1).c_str()) != FALSE;
}

// @class 类_FTP
// @method 文件上传
bool ExtSupport1FtpM20(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    return ::FtpPutFileW(state->connection, ext_support_1::Wide(p1).c_str(),
                         ext_support_1::Wide(p2).c_str(),
                         p3 == 1 ? FTP_TRANSFER_TYPE_ASCII : FTP_TRANSFER_TYPE_BINARY, 0) != FALSE;
}

// @class 类_FTP
// @method 文件是否存在
bool ExtSupport1FtpM21(ExtSupport1FtpHandle self, const std::string & p1, bool p2) {
    (void)self;
    (void)p1;
    (void)p2;
    WIN32_FIND_DATAW data{};
    return FileInfo(Table().Get(self), ext_support_1::Wide(p1), data);
}

// @class 类_FTP
// @method 文件下载
bool ExtSupport1FtpM22(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!IsConnected(state)) {
        return false;
    }
    return ::FtpGetFileW(state->connection, ext_support_1::Wide(p1).c_str(),
                         ext_support_1::Wide(p2).c_str(), p3 ? FALSE : TRUE,
                         FILE_ATTRIBUTE_NORMAL, FTP_TRANSFER_TYPE_BINARY, 0) != FALSE;
}

// @class 类_FTP
// @method 置现行目录
bool ExtSupport1FtpM23(ExtSupport1FtpHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    return IsConnected(state) &&
           ::FtpSetCurrentDirectoryW(state->connection, ext_support_1::Wide(p1).c_str()) != FALSE;
}
