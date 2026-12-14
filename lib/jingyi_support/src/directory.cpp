#include "jingyi_directory.h"

#include "jingyi_internal.h"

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

bool JingYiDirectoryCreate(const std::string &path) {
    const std::wstring wide = jingyi::Utf8ToWide(path);
    if (wide.empty()) {
        return false;
    }
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes != INVALID_FILE_ATTRIBUTES) {
        return (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
    }
    const std::size_t slash = wide.find_last_of(L"\\/");
    if (slash != std::wstring::npos && slash > 2) {
        JingYiDirectoryCreate(jingyi::WideToUtf8(wide.substr(0, slash)));
    }
    return ::CreateDirectoryW(wide.c_str(), nullptr) != FALSE ||
           ::GetLastError() == ERROR_ALREADY_EXISTS;
}

bool JingYiDirectoryDelete(const std::string &path) {
    const std::wstring wide = jingyi::Utf8ToWide(path);
    if (::GetFileAttributesW(wide.c_str()) == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return RemoveTree(wide);
}

bool JingYiDirectoryExists(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(jingyi::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

std::string JingYiDirectoryParent(const std::string &path) {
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

std::string JingYiDirectoryRuntime() {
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
    return jingyi::WideToUtf8(buffer);
}

std::string JingYiDirectoryTemp() {
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetTempPathW(static_cast<DWORD>(buffer.size()), buffer.data());
    if (length == 0) {
        return {};
    }
    buffer.resize(length);
    return jingyi::WideToUtf8(buffer);
}

std::string JingYiDirectoryCurrent() {
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetCurrentDirectoryW(static_cast<DWORD>(buffer.size()), buffer.data());
    if (length == 0 || length >= buffer.size()) {
        return {};
    }
    buffer.resize(length);
    std::string result = jingyi::WideToUtf8(buffer);
    if (!result.empty() && result.back() != '\\') {
        result.push_back('\\');
    }
    return result;
}

std::string JingYiDirectoryDesktop() {
    return jingyi::WideToUtf8(FolderPath(CSIDL_DESKTOPDIRECTORY));
}

std::string JingYiDirectorySpecial(std::int32_t type, std::int32_t csidl) {
    if (csidl != 0) {
        return jingyi::WideToUtf8(FolderPath(csidl));
    }
    switch (type) {
    case 1: return jingyi::WideToUtf8(FolderPath(CSIDL_PERSONAL));
    case 2: return jingyi::WideToUtf8(FolderPath(CSIDL_FAVORITES));
    case 3: return jingyi::WideToUtf8(FolderPath(CSIDL_DESKTOPDIRECTORY));
    case 4: return jingyi::WideToUtf8(FolderPath(CSIDL_FONTS));
    case 5: return jingyi::WideToUtf8(FolderPath(CSIDL_STARTMENU));
    case 6: return jingyi::WideToUtf8(FolderPath(CSIDL_PROGRAMS));
    case 7: return jingyi::WideToUtf8(FolderPath(CSIDL_STARTUP));
    case 8: return jingyi::WideToUtf8(FolderPath(CSIDL_APPDATA));
    case 9: return jingyi::WideToUtf8(SystemPath(0));
    case 10: return jingyi::WideToUtf8(SystemPath(1));
    case 11: return JingYiDirectoryTemp();
    case 12: return jingyi::WideToUtf8(FolderPath(CSIDL_INTERNET_CACHE));
    case 13: return jingyi::WideToUtf8(FolderPath(CSIDL_DRIVES));
    default: return {};
    }
}

std::int32_t JingYiDirectoryEnum(const std::string &path,
                                 std::vector<std::string> &directories,
                                 bool with_path, bool sort) {
    const std::wstring root = jingyi::Utf8ToWide(path);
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
        collected.push_back(jingyi::WideToUtf8(with_path ? root + L"\\" + data.cFileName
                                                         : data.cFileName));
    } while (::FindNextFileW(handle, &data));
    ::FindClose(handle);
    if (sort) {
        std::sort(collected.begin(), collected.end(), [](const std::string &left,
                                                         const std::string &right) {
            return jingyi::AsciiLower(left) < jingyi::AsciiLower(right);
        });
    }
    directories = std::move(collected);
    return static_cast<std::int32_t>(directories.size());
}

bool JingYiDirectoryIsEmpty(const std::string &path) {
    const std::wstring root = jingyi::Utf8ToWide(path);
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

std::string JingYiDirectoryFullPath(const std::string &path) {
    const std::wstring source = jingyi::Utf8ToWide(path);
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetFullPathNameW(source.c_str(), static_cast<DWORD>(buffer.size()),
                                            buffer.data(), nullptr);
    if (length == 0 || length >= buffer.size()) {
        return path;
    }
    buffer.resize(length);
    return jingyi::WideToUtf8(buffer);
}

std::string JingYiDirectoryTailName(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    while (!normalized.empty() && normalized.back() == '\\') {
        normalized.pop_back();
    }
    const std::size_t slash = normalized.find_last_of('\\');
    return slash == std::string::npos ? normalized : normalized.substr(slash + 1);
}

std::int32_t JingYiDirectoryFileCount(const std::string &path) {
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((jingyi::Utf8ToWide(path) + L"\\*").c_str(), &data);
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

std::int32_t JingYiDirectorySubdirectoryCount(const std::string &path) {
    WIN32_FIND_DATAW data{};
    HANDLE handle = ::FindFirstFileW((jingyi::Utf8ToWide(path) + L"\\*").c_str(), &data);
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

std::string JingYiDirectorySystem32() {
    return jingyi::WideToUtf8(SystemPath(1));
}

std::string JingYiDirectoryWindows() {
    return jingyi::WideToUtf8(SystemPath(0));
}

std::string JingYiDirectorySysWow64() {
    wchar_t buffer[MAX_PATH]{};
    const UINT length = ::GetSystemWow64DirectoryW(buffer, MAX_PATH);
    if (length == 0 || length >= MAX_PATH) {
        return JingYiDirectorySystem32();
    }
    std::wstring path(buffer, length);
    if (!path.empty() && path.back() != L'\\') {
        path.push_back(L'\\');
    }
    return jingyi::WideToUtf8(path);
}

std::vector<std::uint8_t> JingYiDirectoryCurrentWide() {
    const std::string text = JingYiDirectoryCurrent();
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> JingYiDirectoryRuntimeWide() {
    const std::string text = JingYiDirectoryRuntime();
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string JingYiDirectorySpecialEx(std::int32_t type) {
    return JingYiDirectorySpecial(type, 0);
}

bool JingYiDirectoryDeleteWide(const std::vector<std::uint8_t> &path) {
    return JingYiDirectoryDelete(std::string(path.begin(), path.end()));
}

bool JingYiDirectoryExistsWide(const std::vector<std::uint8_t> &path) {
    return JingYiDirectoryExists(std::string(path.begin(), path.end()));
}

bool JingYiDirectoryIsEmptyWide(const std::vector<std::uint8_t> &path) {
    return JingYiDirectoryIsEmpty(std::string(path.begin(), path.end()));
}

bool JingYiDirectoryHasSubdirectory(const std::string &path) {
    return JingYiDirectorySubdirectoryCount(path) > 0;
}

bool JingYiDirectoryHasSubdirectoryWide(const std::vector<std::uint8_t> &path) {
    return JingYiDirectoryHasSubdirectory(std::string(path.begin(), path.end()));
}

std::string JingYiDirectoryAppend(const std::string &directory, const std::string &child) {
    return jingyi::JoinPath(directory, child);
}

std::vector<std::uint8_t> JingYiDirectoryAppendWide(const std::vector<std::uint8_t> &directory,
                                                    const std::vector<std::uint8_t> &child) {
    const std::string text = JingYiDirectoryAppend(
        std::string(directory.begin(), directory.end()),
        std::string(child.begin(), child.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> JingYiDirectoryTailNameWide(const std::vector<std::uint8_t> &path) {
    const std::string text = JingYiDirectoryTailName(std::string(path.begin(), path.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string JingYiDirectoryProcess(const std::string &path) {
    return jingyi::NormalizeDirectory(path);
}

std::vector<std::uint8_t> JingYiDirectoryFullPathWide(const std::vector<std::uint8_t> &path) {
    const std::string text = JingYiDirectoryFullPath(std::string(path.begin(), path.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

bool JingYiDirectorySetSystem(const std::string &path) {
    const std::wstring wide = jingyi::Utf8ToWide(path);
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return ::SetFileAttributesW(wide.c_str(), attributes | FILE_ATTRIBUTE_SYSTEM) != FALSE;
}

bool JingYiDirectoryClearSystem(const std::string &path) {
    const std::wstring wide = jingyi::Utf8ToWide(path);
    const DWORD attributes = ::GetFileAttributesW(wide.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
        return false;
    }
    return ::SetFileAttributesW(wide.c_str(), attributes & ~FILE_ATTRIBUTE_SYSTEM) != FALSE;
}

bool JingYiDirectoryHasSystem(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(jingyi::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_SYSTEM) != 0;
}

bool JingYiDirectoryIsValid(const std::string &path, bool forbid_root) {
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

bool JingYiDirectoryRename(const std::string &path, const std::string &new_path) {
    return ::MoveFileW(jingyi::Utf8ToWide(path).c_str(),
                       jingyi::Utf8ToWide(new_path).c_str()) != FALSE;
}

void JingYiDirectoryClearStrong(const std::string &path) {
    const std::wstring root = jingyi::Utf8ToWide(path);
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

std::int32_t JingYiDirectoryEnumRecursive(const std::string &path,
                                          std::vector<std::string> &directories,
                                          bool with_path, bool recursive) {
    directories.clear();
    std::vector<std::string> level;
    JingYiDirectoryEnum(path, level, true, false);
    for (const std::string &full : level) {
        directories.push_back(with_path ? full : JingYiDirectoryTailName(full));
        if (recursive) {
            std::vector<std::string> nested;
            JingYiDirectoryEnumRecursive(full, nested, with_path, true);
            directories.insert(directories.end(), nested.begin(), nested.end());
        }
    }
    return static_cast<std::int32_t>(directories.size());
}
