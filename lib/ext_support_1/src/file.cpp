#include "ext_support_1_file.h"

#include "ext_support_1_internal.h"

#include <shlobj.h>
#include <shellapi.h>

#include <algorithm>
#include <cstdio>
#include <cwchar>
#include <fstream>
#include <unordered_map>
#include <unordered_set>

namespace {

bool EnsureDirectoryTree(const std::wstring &path) {
    if (path.empty()) {
        return false;
    }
    const DWORD attributes = ::GetFileAttributesW(path.c_str());
    if (attributes != INVALID_FILE_ATTRIBUTES) {
        return (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
    }
    const std::size_t slash = path.find_last_of(L"\\/");
    if (slash != std::wstring::npos && slash > 2) {
        EnsureDirectoryTree(path.substr(0, slash));
    }
    return ::CreateDirectoryW(path.c_str(), nullptr) != FALSE ||
           ::GetLastError() == ERROR_ALREADY_EXISTS;
}

std::string ParentDirectoryText(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    while (normalized.size() > 3 && normalized.back() == '\\') {
        normalized.pop_back();
    }
    const std::size_t slash = normalized.find_last_of('\\');
    if (slash == std::string::npos) {
        return {};
    }
    return normalized.substr(0, slash + 1);
}

void ExpandPatterns(const std::string &pattern, std::vector<std::string> &patterns) {
    if (pattern.empty()) {
        patterns.push_back("*");
        return;
    }
    std::size_t begin = 0;
    while (begin <= pattern.size()) {
        const std::size_t end = pattern.find('|', begin);
        std::string item = pattern.substr(begin, end == std::string::npos ? std::string::npos
                                                                         : end - begin);
        if (!item.empty()) {
            patterns.push_back(item);
        }
        if (end == std::string::npos) {
            break;
        }
        begin = end + 1;
    }
    if (patterns.empty()) {
        patterns.push_back("*");
    }
}

void EnumFiles(const std::wstring &directory, const std::string &pattern, bool with_path,
               bool recursive, std::vector<std::string> &files,
               std::unordered_set<std::string> &seen) {
    std::vector<std::string> patterns;
    ExpandPatterns(pattern, patterns);
    std::vector<std::wstring> subdirectories;
    for (const std::string &item : patterns) {
        const std::wstring query = directory + ext_support_1::Utf8ToWide(item);
        WIN32_FIND_DATAW data{};
        HANDLE handle = ::FindFirstFileW(query.c_str(), &data);
        if (handle == INVALID_HANDLE_VALUE) {
            continue;
        }
        do {
            if (std::wcscmp(data.cFileName, L".") == 0 || std::wcscmp(data.cFileName, L"..") == 0) {
                continue;
            }
            const std::wstring name = data.cFileName;
            if ((data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
                if (recursive) {
                    subdirectories.push_back(directory + name + L"\\");
                }
                continue;
            }
            const std::string utf8 = ext_support_1::WideToUtf8(with_path ? directory + name : name);
            if (seen.insert(utf8).second) {
                files.push_back(utf8);
            }
        } while (::FindNextFileW(handle, &data));
        ::FindClose(handle);
    }
    if (recursive) {
        for (const std::wstring &subdirectory : subdirectories) {
            EnumFiles(subdirectory, pattern, with_path, recursive, files, seen);
        }
    }
}

}  // namespace

bool ExtSupport1FileExists(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(ext_support_1::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool ExtSupport1FileIsDirectory(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(ext_support_1::Utf8ToWide(path).c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

bool ExtSupport1FileDelete(const std::string &path) {
    return ::DeleteFileW(ext_support_1::Utf8ToWide(path).c_str()) != FALSE;
}

bool ExtSupport1FileCopy(const std::string &source, const std::string &target,
                    std::int32_t overwrite) {
    return ::CopyFileW(ext_support_1::Utf8ToWide(source).c_str(), ext_support_1::Utf8ToWide(target).c_str(),
                       overwrite != 0) != FALSE;
}

bool ExtSupport1FileRename(const std::string &source, const std::string &target) {
    return ::MoveFileW(ext_support_1::Utf8ToWide(source).c_str(), ext_support_1::Utf8ToWide(target).c_str()) != FALSE;
}

std::int64_t ExtSupport1FileSize(const std::string &path) {
    HANDLE handle = ::CreateFileW(ext_support_1::Utf8ToWide(path).c_str(), FILE_READ_ATTRIBUTES,
                                  FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                                  OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        return -1;
    }
    LARGE_INTEGER size{};
    const bool ok = ::GetFileSizeEx(handle, &size) != FALSE;
    ::CloseHandle(handle);
    return ok ? size.QuadPart : -1;
}

std::string ExtSupport1FileExtension(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    const std::size_t slash = normalized.find_last_of('\\');
    const std::size_t dot = normalized.find_last_of('.');
    if (dot == std::string::npos || (slash != std::string::npos && dot < slash + 1)) {
        return {};
    }
    return normalized.substr(dot);
}

std::string ExtSupport1FileName(const std::string &path, bool with_extension) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    while (!normalized.empty() && normalized.back() == '\\') {
        normalized.pop_back();
    }
    const std::size_t slash = normalized.find_last_of('\\');
    std::string name = slash == std::string::npos ? normalized : normalized.substr(slash + 1);
    if (!with_extension) {
        const std::size_t dot = name.find_last_of('.');
        if (dot != std::string::npos && dot > 0) {
            name.resize(dot);
        }
    }
    return name;
}

std::string ExtSupport1FileDirectory(const std::string &path) {
    return ParentDirectoryText(path);
}

std::string ExtSupport1FileDrive(const std::string &path) {
    if (path.size() >= 2 && path[1] == ':') {
        return path.substr(0, 2);
    }
    return {};
}

std::int32_t ExtSupport1FileCreate(const std::string &path, std::int64_t size) {
    HANDLE handle = ::CreateFileW(ext_support_1::Utf8ToWide(path).c_str(), GENERIC_WRITE,
                                  FILE_SHARE_READ, nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL,
                                  nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        return static_cast<std::int32_t>(::GetLastError());
    }
    LARGE_INTEGER distance{};
    distance.QuadPart = size < 0 ? 0 : size;
    const bool ok = ::SetFilePointerEx(handle, distance, nullptr, FILE_BEGIN) != FALSE &&
                    ::SetEndOfFile(handle) != FALSE;
    const DWORD error = ok ? ERROR_SUCCESS : ::GetLastError();
    ::CloseHandle(handle);
    return ok ? 1 : static_cast<std::int32_t>(error);
}

bool ExtSupport1FileCreateParentDirectory(const std::string &path) {
    const std::string directory = ParentDirectoryText(path);
    if (directory.empty()) {
        return false;
    }
    return EnsureDirectoryTree(ext_support_1::Utf8ToWide(directory));
}

std::vector<std::uint8_t> ExtSupport1FileReadBytes(std::intptr_t handle, std::int32_t length) {
    if (handle == 0 || length <= 0) {
        return {};
    }
    std::vector<std::uint8_t> result(static_cast<std::size_t>(length));
    DWORD read = 0;
    if (!::ReadFile(reinterpret_cast<HANDLE>(handle), result.data(), static_cast<DWORD>(length),
                    &read, nullptr)) {
        return {};
    }
    result.resize(read);
    return result;
}

bool ExtSupport1FileWriteBytes(std::intptr_t handle, const std::vector<std::uint8_t> &data) {
    if (handle == 0) {
        return false;
    }
    DWORD written = 0;
    return ::WriteFile(reinterpret_cast<HANDLE>(handle), data.data(),
                       static_cast<DWORD>(data.size()), &written, nullptr) != FALSE &&
           written == data.size();
}

std::int32_t ExtSupport1FileEnum(const std::string &directory, const std::string &pattern,
                            std::vector<std::string> &files, bool with_path, bool sort,
                            bool recursive) {
    const std::wstring root = ext_support_1::Utf8ToWide(ext_support_1::NormalizeDirectory(directory));
    std::vector<std::string> collected;
    std::unordered_set<std::string> seen;
    EnumFiles(root, pattern, with_path, recursive, collected, seen);
    if (sort) {
        std::sort(collected.begin(), collected.end(), [](const std::string &left,
                                                         const std::string &right) {
            return ext_support_1::AsciiLower(left) < ext_support_1::AsciiLower(right);
        });
    }
    files = std::move(collected);
    return static_cast<std::int32_t>(files.size());
}

bool ExtSupport1FileTimes(const std::string &path, std::string &created, std::string &modified,
                     std::string &accessed) {
    HANDLE handle = ::CreateFileW(ext_support_1::Utf8ToWide(path).c_str(), FILE_READ_ATTRIBUTES,
                                  FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                                  OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        return false;
    }
    FILETIME creation{}, modification{}, access{};
    const bool ok = ::GetFileTime(handle, &creation, &access, &modification) != FALSE;
    ::CloseHandle(handle);
    if (!ok) {
        return false;
    }
    created = ext_support_1::FormatFileTime(creation);
    modified = ext_support_1::FormatFileTime(modification);
    accessed = ext_support_1::FormatFileTime(access);
    return true;
}

std::int32_t ExtSupport1FileAttributes(const std::string &path) {
    const DWORD attributes = ::GetFileAttributesW(ext_support_1::Utf8ToWide(path).c_str());
    return attributes == INVALID_FILE_ATTRIBUTES ? -1 : static_cast<std::int32_t>(attributes);
}

bool ExtSupport1FilePathValid(const std::string &path, bool ignore_extension) {
    if (path.size() < 3 || path[1] != ':' || (path[2] != '\\' && path[2] != '/')) {
        return false;
    }
    const std::string invalid = "<>:\"|?*";
    std::size_t slash = path.find_last_of("\\/");
    if (slash == std::string::npos) {
        return false;
    }
    const std::string name = path.substr(slash + 1);
    if (name.empty() || name == "." || name == "..") {
        return false;
    }
    for (std::size_t index = 3; index < path.size(); ++index) {
        const unsigned char character = static_cast<unsigned char>(path[index]);
        if (character < 32 || invalid.find(static_cast<char>(character)) != std::string::npos) {
            return false;
        }
    }
    if (!ignore_extension) {
        const std::size_t dot = name.find_last_of('.');
        if (dot == std::string::npos || dot == name.size() - 1) {
            return false;
        }
    }
    return true;
}

std::string ExtSupport1FileLongName(const std::string &path) {
    const std::wstring source = ext_support_1::Utf8ToWide(path);
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetLongPathNameW(source.c_str(), buffer.data(),
                                            static_cast<DWORD>(buffer.size()));
    if (length == 0 || length >= buffer.size()) {
        return path;
    }
    buffer.resize(length);
    return ext_support_1::WideToUtf8(buffer);
}

std::string ExtSupport1FileShortName(const std::string &path) {
    const std::wstring source = ext_support_1::Utf8ToWide(path);
    std::wstring buffer(32768, L'\0');
    const DWORD length = ::GetShortPathNameW(source.c_str(), buffer.data(),
                                             static_cast<DWORD>(buffer.size()));
    if (length == 0 || length >= buffer.size()) {
        return path;
    }
    buffer.resize(length);
    return ext_support_1::WideToUtf8(buffer);
}

bool ExtSupport1FileRecycle(const std::string &path, std::int32_t /*options*/) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    std::vector<wchar_t> source(wide.begin(), wide.end());
    source.push_back(L'\0');
    source.push_back(L'\0');
    SHFILEOPSTRUCTW operation{};
    operation.wFunc = FO_DELETE;
    operation.pFrom = source.data();
    operation.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI;
    return ::SHFileOperationW(&operation) == 0 && operation.fAnyOperationsAborted == FALSE;
}

bool ExtSupport1FileLocate(const std::string &path, bool /*edit_mode*/) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    const std::wstring arguments = L"/select,\"" + wide + L"\"";
    const HINSTANCE result = ::ShellExecuteW(nullptr, L"open", L"explorer.exe",
                                             arguments.c_str(), nullptr, SW_SHOWNORMAL);
    return reinterpret_cast<std::intptr_t>(result) > 32;
}

std::int64_t ExtSupport1FileActualSize(const std::string &path) {
    const std::wstring wide = ext_support_1::Utf8ToWide(path);
    const DWORD low = ::GetCompressedFileSizeW(wide.c_str(), nullptr);
    if (low == INVALID_FILE_SIZE && ::GetLastError() != NO_ERROR) {
        return -1;
    }
    LARGE_INTEGER size{};
    size.LowPart = low;
    return size.QuadPart;
}

std::string ExtSupport1FileSizeText(const std::string &path, bool formatted) {
    const std::int64_t size = ExtSupport1FileSize(path);
    if (size < 0) {
        return {};
    }
    if (!formatted) {
        return std::to_string(size);
    }
    const char *units[] = {"B", "KB", "MB", "GB", "TB"};
    double value = static_cast<double>(size);
    std::size_t unit = 0;
    while (value >= 1024.0 && unit < 4) {
        value /= 1024.0;
        ++unit;
    }
    char buffer[64]{};
    std::snprintf(buffer, sizeof(buffer), unit == 0 ? "%.0f %s" : "%.2f %s", value, units[unit]);
    return buffer;
}

std::string ExtSupport1FileMimeType(const std::string &path) {
    std::string extension = ext_support_1::AsciiLower(ExtSupport1FileExtension(path));
    if (!extension.empty() && extension.front() == '.') {
        extension.erase(extension.begin());
    }
    static const std::unordered_map<std::string, std::string> types = {
        {"txt", "text/plain"},
        {"htm", "text/html"},
        {"html", "text/html"},
        {"css", "text/css"},
        {"js", "application/javascript"},
        {"json", "application/json"},
        {"xml", "application/xml"},
        {"png", "image/png"},
        {"jpg", "image/jpeg"},
        {"jpeg", "image/jpeg"},
        {"gif", "image/gif"},
        {"bmp", "image/bmp"},
        {"webp", "image/webp"},
        {"ico", "image/x-icon"},
        {"svg", "image/svg+xml"},
        {"pdf", "application/pdf"},
        {"zip", "application/zip"},
        {"rar", "application/vnd.rar"},
        {"7z", "application/x-7z-compressed"},
        {"gz", "application/gzip"},
        {"mp3", "audio/mpeg"},
        {"wav", "audio/wav"},
        {"mp4", "video/mp4"},
        {"avi", "video/x-msvideo"},
        {"exe", "application/vnd.microsoft.portable-executable"},
        {"dll", "application/vnd.microsoft.portable-executable"},
    };
    const auto found = types.find(extension);
    return found == types.end() ? "application/octet-stream" : found->second;
}

bool ExtSupport1FileInUse(const std::string &path) {
    HANDLE handle = ::CreateFileW(ext_support_1::Utf8ToWide(path).c_str(), GENERIC_READ, 0, nullptr,
                                  OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        return ::GetLastError() == ERROR_SHARING_VIOLATION ||
               ::GetLastError() == ERROR_LOCK_VIOLATION;
    }
    ::CloseHandle(handle);
    return false;
}

bool ExtSupport1FileIs64Bit(const std::string &path) {
    std::ifstream stream(ext_support_1::Utf8ToWide(path).c_str(), std::ios::binary);
    if (!stream) {
        return false;
    }
    std::vector<std::uint8_t> header(0x400);
    stream.read(reinterpret_cast<char *>(header.data()),
                static_cast<std::streamsize>(header.size()));
    const std::streamsize read = stream.gcount();
    if (read < 0x40 || header[0] != 'M' || header[1] != 'Z') {
        return false;
    }
    const std::int32_t offset = *reinterpret_cast<const std::int32_t *>(&header[0x3C]);
    if (offset < 0 || static_cast<std::size_t>(offset) + 6 > static_cast<std::size_t>(read)) {
        return false;
    }
    if (header[offset] != 'P' || header[offset + 1] != 'E') {
        return false;
    }
    const std::uint16_t machine =
        *reinterpret_cast<const std::uint16_t *>(&header[static_cast<std::size_t>(offset) + 4]);
    return machine == 0x8664 || machine == 0xAA64;
}

bool ExtSupport1FileAtEnd(std::intptr_t handle) {
    const std::int64_t position = ExtSupport1FilePosition(handle);
    const std::int64_t length = ExtSupport1FileLength(handle);
    return position >= 0 && length >= 0 && position >= length;
}

std::int64_t ExtSupport1FilePosition(std::intptr_t handle) {
    LARGE_INTEGER distance{};
    LARGE_INTEGER current{};
    if (!::SetFilePointerEx(reinterpret_cast<HANDLE>(handle), distance, &current,
                            FILE_CURRENT)) {
        return -1;
    }
    return current.QuadPart;
}

std::int64_t ExtSupport1FileLength(std::intptr_t handle) {
    LARGE_INTEGER size{};
    if (!::GetFileSizeEx(reinterpret_cast<HANDLE>(handle), &size)) {
        return -1;
    }
    return size.QuadPart;
}

bool ExtSupport1FileSeek(std::intptr_t handle, std::int32_t start, std::int64_t distance) {
    DWORD method = FILE_BEGIN;
    if (start == 1) {
        method = FILE_CURRENT;
    } else if (start == 2) {
        method = FILE_END;
    }
    LARGE_INTEGER move{};
    move.QuadPart = distance;
    return ::SetFilePointerEx(reinterpret_cast<HANDLE>(handle), move, nullptr, method) != FALSE;
}

bool ExtSupport1FileWrite(std::intptr_t handle, const std::vector<std::uint8_t> &data,
                     std::int32_t /*mode*/) {
    if (handle == 0) {
        return false;
    }
    std::size_t written = 0;
    while (written < data.size()) {
        const DWORD chunk = static_cast<DWORD>(
            std::min<std::size_t>(data.size() - written, 0x7FFFFFFFU));
        DWORD actual = 0;
        if (!::WriteFile(reinterpret_cast<HANDLE>(handle), data.data() + written, chunk, &actual,
                         nullptr)) {
            return false;
        }
        written += actual;
        if (actual == 0) {
            break;
        }
    }
    return written == data.size();
}

bool ExtSupport1FileMove(const std::string &source, const std::string &target) {
    return ::MoveFileExW(ext_support_1::Utf8ToWide(source).c_str(), ext_support_1::Utf8ToWide(target).c_str(),
                         MOVEFILE_REPLACE_EXISTING | MOVEFILE_COPY_ALLOWED) != FALSE;
}

bool ExtSupport1FileMoveWide(const std::vector<std::uint8_t> &source,
                        const std::vector<std::uint8_t> &target) {
    return ExtSupport1FileMove(std::string(source.begin(), source.end()),
                          std::string(target.begin(), target.end()));
}

bool ExtSupport1FileCopyWide(const std::vector<std::uint8_t> &source,
                        const std::vector<std::uint8_t> &target, bool overwrite) {
    return ::CopyFileW(ext_support_1::Utf8ToWide(std::string(source.begin(), source.end())).c_str(),
                       ext_support_1::Utf8ToWide(std::string(target.begin(), target.end())).c_str(),
                       overwrite ? FALSE : TRUE) != FALSE;
}

bool ExtSupport1FileDeleteWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1FileDelete(std::string(path.begin(), path.end()));
}

bool ExtSupport1FileExistsWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1FileExists(std::string(path.begin(), path.end()));
}

bool ExtSupport1FileIsDirectoryWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1FileIsDirectory(std::string(path.begin(), path.end()));
}

std::vector<std::uint8_t> ExtSupport1FileDirectoryWide(const std::vector<std::uint8_t> &path) {
    const std::string text = ExtSupport1FileDirectory(std::string(path.begin(), path.end()));
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::int64_t ExtSupport1FileSizeWide(const std::vector<std::uint8_t> &path) {
    return ExtSupport1FileSize(std::string(path.begin(), path.end()));
}

bool ExtSupport1FileTimesWide(const std::vector<std::uint8_t> &path, std::string &created,
                         std::string &modified, std::string &accessed) {
    return ExtSupport1FileTimes(std::string(path.begin(), path.end()), created, modified, accessed);
}

bool ExtSupport1FileChangeExtension(const std::string &path, const std::string &extension) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    const std::size_t slash = normalized.find_last_of('\\');
    const std::size_t dot = normalized.find_last_of('.');
    std::string base = normalized;
    if (dot != std::string::npos && (slash == std::string::npos || dot > slash)) {
        base = normalized.substr(0, dot);
    }
    std::string suffix = extension;
    if (!suffix.empty() && suffix.front() != '.') {
        suffix.insert(suffix.begin(), '.');
    }
    return ExtSupport1FileMove(path, base + suffix);
}

bool ExtSupport1FileRemoveExtension(const std::string &path) {
    std::string normalized = path;
    std::replace(normalized.begin(), normalized.end(), '/', '\\');
    const std::size_t slash = normalized.find_last_of('\\');
    const std::size_t dot = normalized.find_last_of('.');
    if (dot == std::string::npos || (slash != std::string::npos && dot < slash)) {
        return false;
    }
    return ExtSupport1FileMove(path, normalized.substr(0, dot));
}

std::int32_t ExtSupport1FileDeleteByType(const std::string &directory,
                                    const std::string &extension, bool recursive,
                                    std::int32_t /*deleted_count*/) {
    std::string pattern = extension;
    if (pattern.find('*') == std::string::npos &&
        pattern.find('?') == std::string::npos) {
        pattern = "*." + pattern;
    }
    std::vector<std::string> files;
    if (ExtSupport1FileEnum(directory, pattern, files, true, false, recursive) <= 0) {
        return 0;
    }
    std::int32_t deleted = 0;
    for (const std::string &file : files) {
        if (ExtSupport1FileDelete(file)) {
            ++deleted;
        }
    }
    return deleted;
}

bool ExtSupport1FileIsValidName(const std::string &name) {
    if (name.empty() || name == "." || name == "..") {
        return false;
    }
    const std::string invalid = "<>:\"/\\|?*";
    for (char character : name) {
        const unsigned char value = static_cast<unsigned char>(character);
        if (value < 32 || invalid.find(character) != std::string::npos) {
            return false;
        }
    }
    if (name.back() == ' ' || name.back() == '.') {
        return false;
    }
    const std::size_t dot = name.find('.');
    std::string stem = ext_support_1::AsciiUpper(name.substr(0, dot));
    while (!stem.empty() && stem.back() == ' ') {
        stem.pop_back();
    }
    static const char *reserved[] = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3",
                                     "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                                     "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6",
                                     "LPT7", "LPT8", "LPT9"};
    for (const char *word : reserved) {
        if (stem == word) {
            return false;
        }
    }
    return true;
}

bool ExtSupport1FileExecute(const std::string &path, const std::string &parameters,
                       std::int32_t show) {
    const std::wstring file = ext_support_1::Utf8ToWide(path);
    const std::wstring arguments = ext_support_1::Utf8ToWide(parameters);
    const HINSTANCE result = ::ShellExecuteW(nullptr, L"open", file.c_str(),
                                             arguments.empty() ? nullptr : arguments.c_str(),
                                             nullptr, show);
    return reinterpret_cast<std::intptr_t>(result) > 32;
}

std::int32_t ExtSupport1FileTextEncoding(const std::string &path) {
    std::ifstream stream(ext_support_1::Utf8ToWide(path).c_str(), std::ios::binary);
    if (!stream) {
        return 0;
    }
    unsigned char bom[3]{};
    stream.read(reinterpret_cast<char *>(bom), 3);
    const std::streamsize read = stream.gcount();
    if (read >= 3 && bom[0] == 0xEF && bom[1] == 0xBB && bom[2] == 0xBF) {
        return 65001;
    }
    if (read >= 2 && bom[0] == 0xFF && bom[1] == 0xFE) {
        return 1200;
    }
    if (read >= 2 && bom[0] == 0xFE && bom[1] == 0xFF) {
        return 1201;
    }
    stream.clear();
    stream.seekg(0, std::ios::beg);
    std::string content(65536, '\0');
    stream.read(content.data(), static_cast<std::streamsize>(content.size()));
    content.resize(static_cast<std::size_t>(stream.gcount()));
    if (content.empty()) {
        return 0;
    }
    bool ascii = true;
    bool valid_utf8 = true;
    std::size_t index = 0;
    while (index < content.size()) {
        const unsigned char value = static_cast<unsigned char>(content[index]);
        if (value < 0x80) {
            ++index;
            continue;
        }
        ascii = false;
        std::size_t extra = 0;
        if ((value & 0xE0U) == 0xC0U) {
            extra = 1;
        } else if ((value & 0xF0U) == 0xE0U) {
            extra = 2;
        } else if ((value & 0xF8U) == 0xF0U) {
            extra = 3;
        } else {
            valid_utf8 = false;
            break;
        }
        if (index + extra >= content.size()) {
            valid_utf8 = false;
            break;
        }
        for (std::size_t offset = 1; offset <= extra; ++offset) {
            if ((static_cast<unsigned char>(content[index + offset]) & 0xC0U) != 0x80U) {
                valid_utf8 = false;
                break;
            }
        }
        if (!valid_utf8) {
            break;
        }
        index += extra + 1;
    }
    if (ascii || valid_utf8) {
        return 65001;
    }
    return 0;
}
