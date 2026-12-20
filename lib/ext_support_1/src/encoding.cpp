#include "ext_support_1_encoding.h"

#include "ext_support_1_internal.h"

#include <array>
#include <cctype>
#include <cstdio>
#include <cstring>
#include <fstream>

namespace {

constexpr char kBase64[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

std::uint32_t Utf8Codepoint(std::string_view text, std::size_t &index) {
    const unsigned char lead = static_cast<unsigned char>(text[index]);
    if ((lead & 0x80U) == 0) {
        ++index;
        return lead;
    }
    int width = 1;
    std::uint32_t value = 0;
    if ((lead & 0xE0U) == 0xC0U) {
        width = 2;
        value = lead & 0x1FU;
    } else if ((lead & 0xF0U) == 0xE0U) {
        width = 3;
        value = lead & 0x0FU;
    } else if ((lead & 0xF8U) == 0xF0U) {
        width = 4;
        value = lead & 0x07U;
    } else {
        ++index;
        return 0xFFFDU;
    }
    if (index + static_cast<std::size_t>(width) > text.size()) {
        ++index;
        return 0xFFFDU;
    }
    for (int offset = 1; offset < width; ++offset) {
        const unsigned char continuation = static_cast<unsigned char>(text[index + offset]);
        if ((continuation & 0xC0U) != 0x80U) {
            ++index;
            return 0xFFFDU;
        }
        value = (value << 6U) | (continuation & 0x3FU);
    }
    index += static_cast<std::size_t>(width);
    return value;
}

std::string Utf8FromCodepoint(std::uint32_t value) {
    std::string result;
    if (value <= 0x7FU) {
        result.push_back(static_cast<char>(value));
    } else if (value <= 0x7FFU) {
        result.push_back(static_cast<char>(0xC0U | (value >> 6U)));
        result.push_back(static_cast<char>(0x80U | (value & 0x3FU)));
    } else if (value <= 0xFFFFU) {
        result.push_back(static_cast<char>(0xE0U | (value >> 12U)));
        result.push_back(static_cast<char>(0x80U | ((value >> 6U) & 0x3FU)));
        result.push_back(static_cast<char>(0x80U | (value & 0x3FU)));
    } else {
        result.push_back(static_cast<char>(0xF0U | (value >> 18U)));
        result.push_back(static_cast<char>(0x80U | ((value >> 12U) & 0x3FU)));
        result.push_back(static_cast<char>(0x80U | ((value >> 6U) & 0x3FU)));
        result.push_back(static_cast<char>(0x80U | (value & 0x3FU)));
    }
    return result;
}

std::vector<std::uint32_t> Utf8Codepoints(std::string_view text) {
    std::vector<std::uint32_t> result;
    std::size_t index = 0;
    while (index < text.size()) {
        result.push_back(Utf8Codepoint(text, index));
    }
    return result;
}

std::vector<std::uint8_t> Rc4(std::vector<std::uint8_t> data, const std::string &key) {
    if (key.empty()) {
        return data;
    }
    std::array<std::uint8_t, 256> state{};
    for (std::size_t index = 0; index < state.size(); ++index) {
        state[index] = static_cast<std::uint8_t>(index);
    }
    std::uint8_t j = 0;
    for (std::size_t index = 0; index < state.size(); ++index) {
        j = static_cast<std::uint8_t>(j + state[index] + static_cast<std::uint8_t>(key[index % key.size()]));
        std::swap(state[index], state[j]);
    }
    std::uint8_t i = 0;
    j = 0;
    for (std::uint8_t &value : data) {
        i = static_cast<std::uint8_t>(i + 1);
        j = static_cast<std::uint8_t>(j + state[i]);
        std::swap(state[i], state[j]);
        value ^= state[static_cast<std::uint8_t>(state[i] + state[j])];
    }
    return data;
}

}  // namespace

std::string ExtSupport1Base64Encode(const std::vector<std::uint8_t> &data) {
    std::string result;
    result.reserve(((data.size() + 2) / 3) * 4);
    for (std::size_t index = 0; index < data.size(); index += 3) {
        const std::uint32_t first = data[index];
        const std::uint32_t second = index + 1 < data.size() ? data[index + 1] : 0;
        const std::uint32_t third = index + 2 < data.size() ? data[index + 2] : 0;
        const std::uint32_t value = (first << 16U) | (second << 8U) | third;
        result.push_back(kBase64[(value >> 18U) & 0x3FU]);
        result.push_back(kBase64[(value >> 12U) & 0x3FU]);
        result.push_back(index + 1 < data.size() ? kBase64[(value >> 6U) & 0x3FU] : '=');
        result.push_back(index + 2 < data.size() ? kBase64[value & 0x3FU] : '=');
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1Base64Decode(const std::string &text, bool trim_right) {
    std::string input = trim_right ? ext_support_1::TrimRight(text) : text;
    std::vector<std::uint8_t> result;
    std::uint32_t buffer = 0;
    int bits = 0;
    for (const char character : input) {
        if (character == '=') {
            break;
        }
        const char *found = std::strchr(kBase64, character);
        if (found == nullptr) {
            continue;
        }
        buffer = (buffer << 6U) | static_cast<std::uint32_t>(found - kBase64);
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            result.push_back(static_cast<std::uint8_t>((buffer >> bits) & 0xFFU));
        }
    }
    return result;
}

std::string ExtSupport1UrlEncode(const std::string &text, bool keep_alnum, bool utf8) {
    const std::string source = utf8 ? text : ext_support_1::Utf8ToAnsi(text);
    const std::string digits = "0123456789ABCDEF";
    std::string result;
    for (const unsigned char character : source) {
        const bool unreserved = character == '-' || character == '_' || character == '.' ||
                                character == '~';
        const bool alnum = (character >= 'A' && character <= 'Z') ||
                           (character >= 'a' && character <= 'z') ||
                           (character >= '0' && character <= '9');
        if (unreserved || (keep_alnum && alnum)) {
            result.push_back(static_cast<char>(character));
        } else {
            result.push_back('%');
            result.push_back(digits[(character >> 4U) & 0x0FU]);
            result.push_back(digits[character & 0x0FU]);
        }
    }
    return result;
}

std::string ExtSupport1UrlDecode(const std::string &text, bool utf8) {
    std::vector<std::uint8_t> bytes;
    for (std::size_t index = 0; index < text.size(); ++index) {
        const char character = text[index];
        if (character == '+') {
            bytes.push_back(' ');
        } else if (character == '%' && index + 2 < text.size() &&
                   ext_support_1::IsHex(text[index + 1]) && ext_support_1::IsHex(text[index + 2])) {
            bytes.push_back(static_cast<std::uint8_t>(
                (ext_support_1::HexValue(text[index + 1]) << 4U) | ext_support_1::HexValue(text[index + 2])));
            index += 2;
        } else {
            bytes.push_back(static_cast<std::uint8_t>(character));
        }
    }
    const std::string raw(bytes.begin(), bytes.end());
    return utf8 ? raw : ext_support_1::AnsiToUtf8(raw);
}

std::vector<std::uint8_t> ExtSupport1Utf8Encode(const std::string &text,
                                          const std::vector<std::uint8_t> &wide) {
    if (!wide.empty()) {
        return wide;
    }
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> ExtSupport1Utf8Decode(const std::vector<std::uint8_t> &data,
                                           std::string text_data) {
    text_data = ext_support_1::WideToUtf8(ext_support_1::Utf8ToWide(std::string(data.begin(), data.end())));
    return std::vector<std::uint8_t>(text_data.begin(), text_data.end());
}

std::vector<std::uint8_t> ExtSupport1Utf8ToUnicode(const std::vector<std::uint8_t> &data) {
    const std::wstring wide = ext_support_1::Utf8ToWide(std::string(data.begin(), data.end()));
    std::vector<std::uint8_t> result;
    result.reserve(wide.size() * 2);
    for (const wchar_t character : wide) {
        result.push_back(static_cast<std::uint8_t>(character & 0xFF));
        result.push_back(static_cast<std::uint8_t>((character >> 8) & 0xFF));
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1UnicodeToUtf8(const std::vector<std::uint8_t> &data) {
    std::wstring wide;
    wide.reserve(data.size() / 2);
    for (std::size_t index = 0; index + 1 < data.size(); index += 2) {
        wide.push_back(static_cast<wchar_t>(data[index] | (data[index + 1] << 8)));
    }
    const std::string text = ext_support_1::WideToUtf8(wide);
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::vector<std::uint8_t> ExtSupport1AnsiToUnicode(const std::string &text, bool /*non_standard*/) {
    const std::wstring wide = ext_support_1::Utf8ToWide(text);
    std::vector<std::uint8_t> result;
    result.reserve(wide.size() * 2);
    for (const wchar_t character : wide) {
        result.push_back(static_cast<std::uint8_t>(character & 0xFF));
        result.push_back(static_cast<std::uint8_t>((character >> 8) & 0xFF));
    }
    return result;
}

std::string ExtSupport1UnicodeToAnsi(const std::vector<std::uint8_t> &data) {
    std::wstring wide;
    wide.reserve(data.size() / 2);
    for (std::size_t index = 0; index + 1 < data.size(); index += 2) {
        wide.push_back(static_cast<wchar_t>(data[index] | (data[index + 1] << 8)));
    }
    return ext_support_1::WideToUtf8(wide);
}

std::vector<std::uint8_t> ExtSupport1Rc4Encrypt(const std::vector<std::uint8_t> &plain,
                                           const std::string &key) {
    return Rc4(plain, key);
}

std::vector<std::uint8_t> ExtSupport1Rc4Decrypt(const std::vector<std::uint8_t> &cipher,
                                           const std::string &key) {
    return Rc4(cipher, key);
}

std::vector<std::uint8_t> ExtSupport1OctalDecode(const std::string &text) {
    std::vector<std::uint8_t> result;
    for (std::size_t index = 0; index < text.size(); ++index) {
        if (text[index] != '\\' || index + 1 >= text.size()) {
            result.push_back(static_cast<std::uint8_t>(text[index]));
            continue;
        }
        const char next = text[index + 1];
        if (next >= '0' && next <= '7') {
            int value = 0;
            std::size_t cursor = index + 1;
            int count = 0;
            while (cursor < text.size() && count < 3 && text[cursor] >= '0' &&
                   text[cursor] <= '7') {
                value = value * 8 + (text[cursor] - '0');
                ++cursor;
                ++count;
            }
            result.push_back(static_cast<std::uint8_t>(value & 0xFF));
            index = cursor - 1;
        } else if (next == 'n') {
            result.push_back('\n');
            ++index;
        } else if (next == 'r') {
            result.push_back('\r');
            ++index;
        } else if (next == 't') {
            result.push_back('\t');
            ++index;
        } else if (next == '\\' || next == '"' || next == '\'') {
            result.push_back(static_cast<std::uint8_t>(next));
            ++index;
        } else if (next == 'x' && index + 3 < text.size() && ext_support_1::IsHex(text[index + 2]) &&
                   ext_support_1::IsHex(text[index + 3])) {
            result.push_back(static_cast<std::uint8_t>(
                (ext_support_1::HexValue(text[index + 2]) << 4U) | ext_support_1::HexValue(text[index + 3])));
            index += 3;
        } else {
            result.push_back('\\');
        }
    }
    return result;
}

std::string ExtSupport1UnicodeEntityEncode(const std::vector<std::uint8_t> &data, bool semicolon) {
    const std::string text(data.begin(), data.end());
    const std::vector<std::uint32_t> codepoints = Utf8Codepoints(text);
    std::string result;
    for (const std::uint32_t codepoint : codepoints) {
        result += "&#";
        result += std::to_string(codepoint);
        if (semicolon) {
            result.push_back(';');
        }
    }
    return result;
}

std::string ExtSupport1Usc2ToAnsi(const std::string &text) {
    std::string result;
    for (std::size_t index = 0; index < text.size();) {
        std::size_t digits = 0;
        if (text[index] == '%' && index + 5 < text.size() && text[index + 1] == 'u') {
            digits = index + 2;
        } else if (text[index] == '\\' && index + 5 < text.size() && text[index + 1] == 'u') {
            digits = index + 2;
        } else if ((text[index] == 'U' || text[index] == 'u') && index + 5 < text.size() &&
                   text[index + 1] == '+') {
            digits = index + 2;
        }
        if (digits != 0) {
            bool valid = true;
            std::uint32_t value = 0;
            for (std::size_t offset = 0; offset < 4; ++offset) {
                if (!ext_support_1::IsHex(text[digits + offset])) {
                    valid = false;
                    break;
                }
                value = (value << 4U) | ext_support_1::HexValue(text[digits + offset]);
            }
            if (valid) {
                result += Utf8FromCodepoint(value);
                index = digits + 4;
                continue;
            }
        }
        result.push_back(text[index]);
        ++index;
    }
    return result;
}

std::string ExtSupport1AnsiToUsc2(const std::string &text, bool keep_brackets, bool keep_symbols,
                             const std::string &prefix) {
    const std::vector<std::uint32_t> codepoints = Utf8Codepoints(text);
    std::string result;
    for (const std::uint32_t codepoint : codepoints) {
        const bool bracket = codepoint == '{' || codepoint == '}' || codepoint == '[' ||
                             codepoint == ']' || codepoint == '(' || codepoint == ')';
        const bool symbol = codepoint >= 0x21 && codepoint <= 0x7E &&
                            !std::isalnum(static_cast<unsigned char>(codepoint));
        if ((keep_brackets && bracket) || (keep_symbols && symbol)) {
            result += Utf8FromCodepoint(codepoint);
            continue;
        }
        char buffer[16]{};
        std::snprintf(buffer, sizeof(buffer), "%04X", codepoint & 0xFFFFU);
        result += prefix;
        result += buffer;
    }
    return result;
}

namespace {

int CodePageFromName(std::string name) {
    name = ext_support_1::AsciiLower(name);
    if (name.find("utf") != std::string::npos) {
        return CP_UTF8;
    }
    if (name.find("big5") != std::string::npos) {
        return 950;
    }
    if (name.find("gb") != std::string::npos || name.find("936") != std::string::npos) {
        return 936;
    }
    return CP_ACP;
}

std::vector<std::uint8_t> ConvertCodePage(const std::vector<std::uint8_t> &data, int from,
                                          int to) {
    if (data.empty() || from == to) {
        return data;
    }
    const int wide_length = ::MultiByteToWideChar(
        from, 0, reinterpret_cast<const char *>(data.data()), static_cast<int>(data.size()),
        nullptr, 0);
    if (wide_length <= 0) {
        return {};
    }
    std::wstring wide(static_cast<std::size_t>(wide_length), L'\0');
    if (::MultiByteToWideChar(from, 0, reinterpret_cast<const char *>(data.data()),
                              static_cast<int>(data.size()), wide.data(), wide_length) <= 0) {
        return {};
    }
    const int output_length = ::WideCharToMultiByte(
        to, 0, wide.data(), static_cast<int>(wide.size()), nullptr, 0, nullptr, nullptr);
    if (output_length <= 0) {
        return {};
    }
    std::vector<std::uint8_t> result(static_cast<std::size_t>(output_length));
    if (::WideCharToMultiByte(to, 0, wide.data(), static_cast<int>(wide.size()),
                              reinterpret_cast<char *>(result.data()), output_length,
                              nullptr, nullptr) <= 0) {
        return {};
    }
    return result;
}

std::string MapChinese(const std::string &text, DWORD map_flag) {
    if (text.empty()) {
        return {};
    }
    const std::wstring wide = ext_support_1::Utf8ToWide(text);
    const int length = ::LCMapStringW(LOCALE_SYSTEM_DEFAULT, map_flag, wide.data(),
                                      static_cast<int>(wide.size()), nullptr, 0);
    if (length <= 0) {
        return text;
    }
    std::wstring mapped(static_cast<std::size_t>(length), L'\0');
    if (::LCMapStringW(LOCALE_SYSTEM_DEFAULT, map_flag, wide.data(),
                       static_cast<int>(wide.size()), mapped.data(), length) <= 0) {
        return text;
    }
    return ext_support_1::WideToUtf8(mapped);
}

}  // namespace

std::vector<std::uint8_t> ExtSupport1AnsiToUtf8(const std::string &text) {
    const std::string converted = ext_support_1::AnsiToUtf8(text);
    return std::vector<std::uint8_t>(converted.begin(), converted.end());
}

std::vector<std::uint8_t> ExtSupport1AnsiToUtf8Object(const std::string &text) {
    return ExtSupport1AnsiToUtf8(text);
}

bool ExtSupport1AnsiToUtf8File(const std::string &text, const std::string &path) {
    if (path.empty()) {
        return false;
    }
    const std::vector<std::uint8_t> data = ExtSupport1AnsiToUtf8(text);
    std::ofstream stream(ext_support_1::Utf8ToWide(path).c_str(), std::ios::binary | std::ios::trunc);
    if (!stream) {
        return false;
    }
    stream.write(reinterpret_cast<const char *>(data.data()),
                 static_cast<std::streamsize>(data.size()));
    return stream.good();
}

std::string ExtSupport1Utf8ToGbk(const std::string &text) {
    return ext_support_1::Utf8ToAnsi(text);
}

std::string ExtSupport1GbkToUtf8(const std::string &text) {
    return ext_support_1::AnsiToUtf8(text);
}

std::string ExtSupport1Utf8ToAnsiEx(const std::vector<std::uint8_t> &data) {
    return ext_support_1::Utf8ToAnsi(std::string(data.begin(), data.end()));
}

std::string ExtSupport1Utf8ToAnsiObject(const std::vector<std::uint8_t> &data) {
    return ExtSupport1Utf8ToAnsiEx(data);
}

std::string ExtSupport1AnsiToAscii(const std::string &text) {
    std::string result;
    for (const char character : text) {
        if (static_cast<unsigned char>(character) < 0x80U) {
            result.push_back(character);
        }
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1AsciiToUnicode(const std::string &text) {
    return ExtSupport1AnsiToUnicode(text);
}

std::vector<std::uint8_t> ExtSupport1Base64ToImage(const std::string &text) {
    return ExtSupport1Base64Decode(text);
}

std::vector<std::uint8_t> ExtSupport1Base64EncodeA(const std::vector<std::uint8_t> &data,
                                             std::int32_t /*flags*/) {
    const std::string encoded = ExtSupport1Base64Encode(data);
    return std::vector<std::uint8_t>(encoded.begin(), encoded.end());
}

std::vector<std::uint8_t> ExtSupport1Base64DecodeA(const std::vector<std::uint8_t> &data,
                                             std::int32_t /*flags*/) {
    return ExtSupport1Base64Decode(std::string(data.begin(), data.end()));
}

std::string ExtSupport1UrlEncodeFast(const std::vector<std::uint8_t> &data, bool upper) {
    static constexpr char kUpper[] = "0123456789ABCDEF";
    static constexpr char kLower[] = "0123456789abcdef";
    const char *digits = upper ? kUpper : kLower;
    std::string result;
    result.reserve(data.size() * 3);
    for (const std::uint8_t value : data) {
        const bool unreserved =
            (value >= 'A' && value <= 'Z') || (value >= 'a' && value <= 'z') ||
            (value >= '0' && value <= '9') || value == '-' || value == '.' ||
            value == '_' || value == '~';
        if (unreserved) {
            result.push_back(static_cast<char>(value));
        } else {
            result.push_back('%');
            result.push_back(digits[(value >> 4U) & 0x0FU]);
            result.push_back(digits[value & 0x0FU]);
        }
    }
    return result;
}

std::string ExtSupport1UrlDecodeFast(const std::string &text, bool utf8, bool /*asm_mode*/) {
    return ExtSupport1UrlDecode(text, utf8);
}

std::string ExtSupport1UnicodeToUsc2(const std::vector<std::uint8_t> &data, bool keep_alnum,
                                bool keep_symbols) {
    if (data.size() < 2) {
        return {};
    }
    const std::wstring wide(reinterpret_cast<const wchar_t *>(data.data()), data.size() / 2);
    const std::string text = ext_support_1::WideToUtf8(wide);
    const std::vector<std::uint32_t> codepoints = Utf8Codepoints(text);
    std::string result;
    for (const std::uint32_t codepoint : codepoints) {
        const bool alnum = (codepoint >= '0' && codepoint <= '9') ||
                           (codepoint >= 'A' && codepoint <= 'Z') ||
                           (codepoint >= 'a' && codepoint <= 'z');
        const bool symbol = codepoint >= 0x21 && codepoint <= 0x7E &&
                            !std::isalnum(static_cast<unsigned char>(codepoint));
        if ((keep_alnum && alnum) || (keep_symbols && symbol)) {
            result += Utf8FromCodepoint(codepoint);
            continue;
        }
        char buffer[16]{};
        std::snprintf(buffer, sizeof(buffer), "%%u%04X", codepoint & 0xFFFFU);
        result += buffer;
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1Usc2ToUnicode(const std::string &text) {
    return ExtSupport1AnsiToUnicode(ExtSupport1Usc2ToAnsi(text));
}

std::string ExtSupport1TraditionalToSimplified(const std::string &text) {
    return MapChinese(text, LCMAP_SIMPLIFIED_CHINESE);
}

std::string ExtSupport1SimplifiedToTraditional(const std::string &text) {
    return MapChinese(text, LCMAP_TRADITIONAL_CHINESE);
}

std::vector<std::uint8_t> ExtSupport1ConvertEncoding(const std::vector<std::uint8_t> &data,
                                                const std::string &from,
                                                const std::string &to,
                                                std::int32_t start) {
    const int from_code_page = CodePageFromName(from);
    const int to_code_page = CodePageFromName(to);
    std::vector<std::uint8_t> result = ConvertCodePage(data, from_code_page, to_code_page);
    if (start > 0 && static_cast<std::size_t>(start) < result.size()) {
        result.erase(result.begin(),
                     result.begin() + static_cast<std::ptrdiff_t>(start));
    } else if (start > 0) {
        result.clear();
    }
    return result;
}
