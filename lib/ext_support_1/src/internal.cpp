#include "ext_support_1_internal.h"

#include <cstdio>
#include <cwctype>
#include <limits>

namespace ext_support_1 {
namespace {

std::wstring MultiByteToWide(std::string_view value, UINT code_page, DWORD flags) {
    if (value.empty()) {
        return {};
    }
    const int length = ::MultiByteToWideChar(
        code_page, flags, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (length <= 0) {
        return {};
    }
    std::wstring result(static_cast<std::size_t>(length), L'\0');
    if (::MultiByteToWideChar(code_page, flags, value.data(), static_cast<int>(value.size()),
                              result.data(), length) <= 0) {
        return {};
    }
    return result;
}

std::string WideToMultiByte(std::wstring_view value, UINT code_page) {
    if (value.empty()) {
        return {};
    }
    const int length = ::WideCharToMultiByte(
        code_page, 0, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (length <= 0) {
        return {};
    }
    std::string result(static_cast<std::size_t>(length), '\0');
    if (::WideCharToMultiByte(code_page, 0, value.data(), static_cast<int>(value.size()),
                              result.data(), length, nullptr, nullptr) <= 0) {
        return {};
    }
    return result;
}

}  // namespace

std::wstring Utf8ToWide(std::string_view value) {
    std::wstring result = MultiByteToWide(value, CP_UTF8, MB_ERR_INVALID_CHARS);
    if (result.empty() && !value.empty()) {
        result = MultiByteToWide(value, CP_ACP, 0);
    }
    return result;
}

std::string WideToUtf8(std::wstring_view value) {
    return WideToMultiByte(value, CP_UTF8);
}

std::wstring AnsiToWide(std::string_view value) {
    return MultiByteToWide(value, CP_ACP, 0);
}

std::string WideToAnsi(std::wstring_view value) {
    std::string result = WideToMultiByte(value, CP_ACP);
    if (result.empty() && !value.empty()) {
        result = WideToUtf8(value);
    }
    return result;
}

std::string AnsiToUtf8(std::string_view value) {
    return WideToUtf8(AnsiToWide(value));
}

std::string Utf8ToAnsi(std::string_view value) {
    return WideToAnsi(Utf8ToWide(value));
}

std::string AsciiLower(std::string value) {
    for (char &character : value) {
        character = static_cast<char>(std::tolower(static_cast<unsigned char>(character)));
    }
    return value;
}

std::string AsciiUpper(std::string value) {
    for (char &character : value) {
        character = static_cast<char>(std::toupper(static_cast<unsigned char>(character)));
    }
    return value;
}

bool IEquals(std::string_view left, std::string_view right) {
    if (left.size() != right.size()) {
        return false;
    }
    for (std::size_t index = 0; index < left.size(); ++index) {
        if (std::tolower(static_cast<unsigned char>(left[index])) !=
            std::tolower(static_cast<unsigned char>(right[index]))) {
            return false;
        }
    }
    return true;
}

std::string TrimRight(std::string value) {
    while (!value.empty() && (value.back() == ' ' || value.back() == '\t' ||
                              value.back() == '\r' || value.back() == '\n')) {
        value.pop_back();
    }
    return value;
}

std::vector<std::string> SplitLines(std::string_view text) {
    std::vector<std::string> lines;
    if (text.empty()) {
        return lines;
    }
    std::size_t begin = 0;
    while (begin <= text.size()) {
        const std::size_t end = text.find('\n', begin);
        std::string line(text.substr(begin, end == std::string_view::npos
                                                ? text.size() - begin
                                                : end - begin));
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (end == std::string_view::npos) {
            if (!line.empty() || begin < text.size()) {
                lines.push_back(std::move(line));
            }
            break;
        }
        lines.push_back(std::move(line));
        begin = end + 1;
        if (begin == text.size()) {
            break;
        }
    }
    return lines;
}

std::string JoinLines(const std::vector<std::string> &lines) {
    std::string result;
    for (std::size_t index = 0; index < lines.size(); ++index) {
        if (index) {
            result.push_back('\n');
        }
        result += lines[index];
    }
    return result;
}

std::vector<std::string> Utf8Characters(std::string_view text) {
    std::vector<std::string> result;
    std::size_t index = 0;
    while (index < text.size()) {
        const unsigned char lead = static_cast<unsigned char>(text[index]);
        std::size_t width = 1;
        if ((lead & 0x80U) == 0) {
            width = 1;
        } else if ((lead & 0xE0U) == 0xC0U) {
            width = 2;
        } else if ((lead & 0xF0U) == 0xE0U) {
            width = 3;
        } else if ((lead & 0xF8U) == 0xF0U) {
            width = 4;
        }
        if (index + width > text.size()) {
            width = 1;
        }
        result.emplace_back(text.substr(index, width));
        index += width;
    }
    return result;
}

std::int32_t Utf8CharacterCount(std::string_view text) {
    return static_cast<std::int32_t>(Utf8Characters(text).size());
}

std::int32_t GbkLength(const std::string &text) {
    std::int32_t total = 0;
    for (const std::string &character : Utf8Characters(text)) {
        const std::wstring wide = Utf8ToWide(character);
        BOOL used_default = FALSE;
        const int length = wide.empty()
                               ? 0
                               : ::WideCharToMultiByte(936, WC_NO_BEST_FIT_CHARS, wide.data(),
                                                       static_cast<int>(wide.size()), nullptr, 0,
                                                       nullptr, &used_default);
        total += static_cast<std::int32_t>(
            length > 0 && !used_default ? length : character.size());
    }
    return total;
}

std::string NormalizeDirectory(std::string path) {
    std::replace(path.begin(), path.end(), '/', '\\');
    if (path.size() == 2 && path[1] == ':') {
        path.push_back('\\');
    } else if (!path.empty() && path.back() != '\\') {
        path.push_back('\\');
    }
    return path;
}

std::string JoinPath(const std::string &directory, const std::string &name) {
    std::string base = NormalizeDirectory(directory);
    std::string child = name;
    while (!child.empty() && (child.front() == '\\' || child.front() == '/')) {
        child.erase(child.begin());
    }
    return base + child;
}

std::string HexByte(std::uint8_t value) {
    constexpr char digits[] = "0123456789ABCDEF";
    std::string result(2, '0');
    result[0] = digits[(value >> 4U) & 0x0FU];
    result[1] = digits[value & 0x0FU];
    return result;
}

bool IsHex(char value) {
    return (value >= '0' && value <= '9') || (value >= 'a' && value <= 'f') ||
           (value >= 'A' && value <= 'F');
}

std::uint8_t HexValue(char value) {
    if (value >= '0' && value <= '9') {
        return static_cast<std::uint8_t>(value - '0');
    }
    if (value >= 'a' && value <= 'f') {
        return static_cast<std::uint8_t>(value - 'a' + 10);
    }
    return static_cast<std::uint8_t>(value - 'A' + 10);
}

std::string FormatFileTime(const FILETIME &value) {
    SYSTEMTIME time{};
    if (!::FileTimeToSystemTime(&value, &time)) {
        return {};
    }
    char buffer[64]{};
    std::snprintf(buffer, sizeof(buffer), "%04u-%02u-%02u %02u:%02u:%02u",
                  time.wYear, time.wMonth, time.wDay, time.wHour, time.wMinute, time.wSecond);
    return buffer;
}

}  // namespace ext_support_1
