#include "ext_support_1_directory.h"

#include "ext_support_1_internal.h"

#include <shlobj.h>

#include <algorithm>
#include <cwchar>

namespace {

bool RemoveTree(const std::wstring &path) {
    const DWORD attributes = ::GetFileAttributesW(path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
        return true;
    }
    if ((attributes & FILE_ATTRIBUTE_DIRECTORY) == 0) {
        return ::DeleteFileW(path.c_str()) != FALSE;
    }
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((path + L"\\*").c_str(), &data);
    if (handle != INVALID_HANDLE_VALUE) {
        do {
            if (std::wcscmp(data.cFileName, L".") == 0 || std::wcscmp(data.cFileName, L"..") == 0) {
                continue;
            }
            const std::wstring child = path + L"\\" + data.cFileName;
            if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
                RemoveTree(child);
            } else {
                ::SetFileAttributesW(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                ::DeleteFileW(child.c_str());
            }
        } while (::FindNextFileW(handle, &data));
        ::FindClose(handle);
    }
    return ::RemoveDirectoryW(path.c_str()) != FALSE;
}

std::wstring FolderPath(int csidl) {
    wchar_t buffer[MAX_PATH]{};
    if (SUCCEEDED(::SHGetFolderPathW(nullptr, csidl | CSIDL_FLAG_CREATE, nullptr,
                                     SHGFP_TYPE_CURRENT, buffer))) {
        std::wstring path = buffer;
        if (!path.empty() && path.back() != L'\\') {
            path.push_back(L'\\');
        }
        return path;
    }
    return {};
}

std::wstring SystemPath(UINT kind) {
    wchar_t buffer[MAX_PATH]{};
    const UINT length = kind == 0 ? ::GetWindowsDirectoryW(buffer, MAX_PATH)
                                  : ::GetSystemDirectoryW(buffer, MAX_PATH);
    if (length == 0 || length >= MAX_PATH) {
        return {};
    }
    std::wstring path(buffer, length);
    if (!path.empty() && path.back() != L'\\') {
        path.push_back(L'\\');
    }
    return path;
}

}  // namespace

bool ExtSupport1DirectoryCreate(const std::string &path) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    if (wide.empty()) {
        return false;
    }
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes != INVALID_FILE_ATTRIBUTES) {
        return (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
    }
    const std::size_t slash = wide.find_last_of(L"\\/");
    if (slash != std::wstring::npos && slash > 2) {
        ExtSupport1DirectoryCreate(ext_support_1::WideToUtf8(wide.substr(0, slash)));
    }
    return ::CreateDirectoryW(wide.c_str(), nullptr) != FALSE ||
           ::GetLastError() == ERROR_ALREADY_EXISTS;
}

bool ExtSupport1DirectoryDelete(const std::string &path) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    if (::GetFileAttributesW(wide.c_str()) == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return RemoveTree(wide);
}

bool ExtSupport1DirectoryExists(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(ext_support_1::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

std::string ExtSupport1DirectoryParent(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    if (normalized.size() <= 3) {
        return normalized;
    }
    while (normalized.size() > 3 && normalized.back() == '\\') {
        normalized.pop_back();
    }
    const std::size_t slash = normalized.find_last_of('\\');
    if (slash == std::string::npos) {
        return {};
    }
    return normalized.substr(0, slash + 1);
}

std::string ExtSupport1DirectoryRuntime() {
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetModuleFileNameW(nullptr, buffer.data(),
                                              static_cast<DWORD>(buffer.size()));
    if (length == 0) {
        return {};
    }
    buffer.resize(length);
    const std::size_t slash = buffer.find_last_of(L"\\/");
    if (slash != std::wstring::npos) {
        buffer.resize(slash + 1);
    }
    return ext_support_1::WideToUtf8(buffer);
}

std::string ExtSupport1DirectoryTemp() {
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetTempPathW(static_cast<DWORD>(buffer.size()), buffer.data());
    if (length == 0) {
        return {};
    }
    buffer.resize(length);
    return ext_support_1::WideToUtf8(buffer);
}

std::string ExtSupport1DirectoryCurrent() {
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetCurrentDirectoryW(static_cast<DWORD>(buffer.size()), buffer.data());
    if (length == 0 || length >= buffer.size()) {
        return {};
    }
    buffer.resize(length);
    std::string result = ext_support_1::WideToUtf8(buffer);
    if (!result.empty() && result.back() != '\\') {
        result.push_back('\\');
    }
    return result;
}

std::string ExtSupport1DirectoryDesktop() {
    return ext_support_1::WideToUtf8(FolderPath(CSIDL_DESKTOPDIRECTORY));
}

std::string ExtSupport1DirectorySpecial(std::int32_t type, std::int32_t csidl) {
    if (csidl != 0) {
        return ext_support_1::WideToUtf8(FolderPath(csidl));
    }
    switch (type) {
    case 1: return ext_support_1::WideToUtf8(FolderPath(CSIDL_PERSONAL));
    case 2: return ext_support_1::WideToUtf8(FolderPath(CSIDL_FAVORITES));
    case 3: return ext_support_1::WideToUtf8(FolderPath(CSIDL_DESKTOPDIRECTORY));
    case 4: return ext_support_1::WideToUtf8(FolderPath(CSIDL_FONTS));
    case 5: return ext_support_1::WideToUtf8(FolderPath(CSIDL_STARTMENU));
    case 6: return ext_support_1::WideToUtf8(FolderPath(CSIDL_PROGRAMS));
    case 7: return ext_support_1::WideToUtf8(FolderPath(CSIDL_STARTUP));
    case 8: return ext_support_1::WideToUtf8(FolderPath(CSIDL_APPDATA));
    case 9: return ext_support_1::WideToUtf8(SystemPath(0));
    case 10: return ext_support_1::WideToUtf8(SystemPath(1));
    case 11: return ExtSupport1DirectoryTemp();
    case 12: return ext_support_1::WideToUtf8(FolderPath(CSIDL_INTERNET_CACHE));
    case 13: return ext_support_1::WideToUtf8(FolderPath(CSIDL_DRIVES));
    default: return {};
    }
}

std::int32_t ExtSupport1DirectoryEnum(const std::string &path,
                                 std::vector<std::string> &directories,
                                 bool with_path, bool sort) {
    const std::wstring root = ext_support_1::Utf8ToWide(path);
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((root + L"\\*").c_str(), &data);
    if (handle == INVALID_HANDLE_VALUE) {
        directories.clear();
        return 0;
    }
    std::vector<std::string> collected;
    do {
        if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0 ||
            std::wcscmp(data.cFileName, L".") == 0 || std::wcscmp(data.cFileName, L"..") == 0) {
            continue;
        }
        collected.push_back(ext_support_1::WideToUtf8(with_path ? root + L"\\" + data.cFileName
                                                         : data.cFileName));
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    if (sort) {
        std::sort(collected.begin(), collected.end(), [](const std::string &left,
                                                         const std::string &right) {
            return ext_support_1::AsciiLower(left) < ext_support_1::AsciiLower(right);
        });
    }
    directories = std::move(collected);
    return static_cast<std::int32_t>(directories.size());
}

bool ExtSupport1DirectoryIsEmpty(const std::string &path) {
    const std::wstring root = ext_support_1::Utf8ToWide(path);
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((root + L"\\*").c_str(), &data);
    if (handle == INVALID_HANDLE_VALUE) {
        return false;
    }
    bool empty = true;
    do {
        if (std::wcscmp(data.cFileName, L".") != 0 && std::wcscmp(data.cFileName, L"..") != 0) {
            empty = false;
            break;
        }
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    return empty;
}

std::string ExtSupport1DirectoryFullPath(const std::string &path) {
    const std::wstring source = ext_support_1::Utf8ToWide(path);
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetFullPathNameW(source.c_str(), static_cast<DWORD>(buffer.size()),
                                            buffer.data(), nullptr);
    if (length == 0 || length >= buffer.size()) {
        return path;
    }
    buffer.resize(length);
    return ext_support_1::WideToUtf8(buffer);
}

std::string ExtSupport1DirectoryTailName(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    while (!normalized.empty() && normalized.back() == '\\') {
        normalized.pop_back();
    }
    const std::size_t slash = normalized.find_last_of('\\');
    return slash == std::string::npos ? normalized : normalized.substr(slash + 1);
}

std::int32_t ExtSupport1DirectoryFileCount(const std::string &path) {
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((ext_support_1::Utf8ToWide(path) + L"\\*").c_str(), &data);
    if (handle == INVALID_HANDLE_VALUE) {
        return -1;
    }
    std::int32_t count = 0;
    do {
        if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0) {
            ++count;
        }
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    return count;
}

std::int32_t ExtSupport1DirectorySubdirectoryCount(const std::string &path) {
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((ext_support_1::Utf8ToWide(path) + L"\\*").c_str(), &data);
    if (handle == INVALID_HANDLE_VALUE) {
        return -1;
    }
    std::int32_t count = 0;
    do {
        if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0 &&
            std::wcscmp(data.cFileName, L".") != 0 && std::wcscmp(data.cFileName, L"..") != 0) {
            ++count;
        }
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    return count;
}

std::string ExtSupport1DirectorySystem32() {
    return ext_support_1::WideToUtf8(SystemPath(1));
}

std::string ExtSupport1DirectoryWindows() {
    return ext_support_1::WideToUtf8(SystemPath(0));
}

std::string ExtSupport1DirectorySysWow64() {
    wchar_t buffer[MAX_PATH]{};
    const UINT length = ::GetSystemWow64DirectoryW(buffer, MAX_PATH);
    if (length == 0 || length >= MAX_PATH) {
        return ExtSupport1DirectorySystem32();
    }
    std::wstring path(buffer, length);
    if (!path.empty() && path.back() != L'\\') {
        path.push_back(L'\\');
    }
    return ext_support_1::WideToUtf8(path);
}

std::vector<std::uint8_t> ExtSupport1DirectoryCurrentWide() {
    const std::string text = ExtSupport1DirectoryCurrent();
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> ExtSupport1DirectoryRuntimeWide() {
    const std::string text = ExtSupport1DirectoryRuntime();
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string ExtSupport1DirectorySpecialEx(std::int32_t type) {
    return ExtSupport1DirectorySpecial(type, 0);
}

bool ExtSupport1DirectoryDeleteWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1DirectoryDelete(std::string(path.begin(), path.end()));
}

bool ExtSupport1DirectoryExistsWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1DirectoryExists(std::string(path.begin(), path.end()));
}

bool ExtSupport1DirectoryIsEmptyWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1DirectoryIsEmpty(std::string(path.begin(), path.end()));
}

bool ExtSupport1DirectoryHasSubdirectory(const std::string &path) {
    return ExtSupport1DirectorySubdirectoryCount(path) > 0;
}

bool ExtSupport1DirectoryHasSubdirectoryWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1DirectoryHasSubdirectory(std::string(path.begin(), path.end()));
}

std::string ExtSupport1DirectoryAppend(const std::string &directory, const std::string &child) {
    return ext_support_1::JoinPath(directory, child);
}

std::vector<std::uint8_t> ExtSupport1DirectoryAppendWide(const std::vector<std::uint8_t> &directory,
                                                    const std::vector<std::uint8_t> &child) {
    const std::string text = ExtSupport1DirectoryAppend(
        std::string(directory.begin(), directory.end()),
        std::string(child.begin(), child.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> ExtSupport1DirectoryTailNameWide(const std::vector<std::uint8_t> &path) {
    const std::string text = ExtSupport1DirectoryTailName(std::string(path.begin(), path.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string ExtSupport1DirectoryProcess(const std::string &path) {
    return ext_support_1::NormalizeDirectory(path);
}

std::vector<std::uint8_t> ExtSupport1DirectoryFullPathWide(const std::vector<std::uint8_t> &path) {
    const std::string text = ExtSupport1DirectoryFullPath(std::string(path.begin(), path.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

bool ExtSupport1DirectorySetSystem(const std::string &path) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return ::SetFileAttributesW(wide.c_str(), attributes | FILE_ATTRIBUTE_SYSTEM) != FALSE;
}

bool ExtSupport1DirectoryClearSystem(const std::string &path) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return ::SetFileAttributesW(wide.c_str(), attributes & ~FILE_ATTRIBUTE_SYSTEM) != FALSE;
}

bool ExtSupport1DirectoryHasSystem(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(ext_support_1::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_SYSTEM) != 0;
}

bool ExtSupport1DirectoryIsValid(const std::string &path, bool forbid_root) {
    if (path.empty()) {
        return false;
    }
    for (std::size_t index = 0; index < path.size(); ++index) {
        const unsigned char value = static_cast<unsigned char>(path[index]);
        if (value < 0x20U) {
            return false;
        }
        if (path[index] == ':' && index == 1) {
            continue;
        }
        const std::string invalid = "<>:\"|?*";
        if (invalid.find(path[index]) != std::string::npos) {
            return false;
        }
    }
    if (forbid_root && path.size() <= 3) {
        return false;
    }
    return true;
}

bool ExtSupport1DirectoryRename(const std::string &path, const std::string &new_path) {
    return ::MoveFileW(ext_support_1::Utf8ToWide(path).c_str(),
                       ext_support_1::Utf8ToWide(new_path).c_str()) != FALSE;
}

void ExtSupport1DirectoryClearStrong(const std::string &path) {
    const std::wstring root = ext_support_1::Utf8ToWide(path);
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((root + L"\\*").c_str(), &data);
    if (handle == INVALID_HANDLE_VALUE) {
        return;
    }
    std::vector<std::wstring> children;
    do {
        if (std::wcscmp(data.cFileName, L".") == 0 || std::wcscmp(data.cFileName, L"..") == 0) {
            continue;
        }
        children.push_back(root + L"\\" + data.cFileName);
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    for (const std::wstring &child : children) {
        RemoveTree(child);
    }
}

std::int32_t ExtSupport1DirectoryEnumRecursive(const std::string &path,
                                          std::vector<std::string> &directories,
                                          bool with_path, bool recursive) {
    directories.clear();
    std::vector<std::string> level;
    ExtSupport1DirectoryEnum(path, level, true, false);
    for (const std::string &full : level) {
        directories.push_back(with_path ? full : ExtSupport1DirectoryTailName(full));
        if (recursive) {
            std::vector<std::string> nested;
            ExtSupport1DirectoryEnumRecursive(full, nested, with_path, true);
            directories.insert(directories.end(), nested.begin(), nested.end());
        }
    }
    return static_cast<std::int32_t>(directories.size());
}
