#include "ext_support_1_text.h"

#include "ext_support_1_internal.h"

#include <algorithm>
#include <fstream>
#include <random>
#include <unordered_set>

namespace {

std::size_t CharacterOffset(const std::string &text, std::int32_t position) {
    if (position <= 1) {
        return 0;
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t index = std::min(static_cast<std::size_t>(position - 1),
                                       characters.size());
    std::size_t offset = 0;
    for (std::size_t current = 0; current < index; ++current) {
        offset += characters[current].size();
    }
    return offset;
}

std::size_t FindFrom(const std::string &text, const std::string &needle, std::int32_t start,
                     bool ignore_case) {
    if (needle.empty()) {
        return std::string::npos;
    }
    const std::string haystack = ignore_case ? ext_support_1::AsciiLower(text) : text;
    const std::string key = ignore_case ? ext_support_1::AsciiLower(needle) : needle;
    if (start < 0) {
        return haystack.rfind(key);
    }
    return haystack.find(key, CharacterOffset(text, start));
}

bool EndsWithNewline(const std::string &text) {
    return !text.empty() && text.back() == '\n';
}

std::string JoinLinesKeepEnd(const std::vector<std::string> &lines, bool trailing_newline) {
    std::string result = ext_support_1::JoinLines(lines);
    if (trailing_newline) {
        result.push_back('\n');
    }
    return result;
}

std::uint32_t DecodeCodePoint(const std::string &character) {
    if (character.empty()) {
        return 0;
    }
    const auto byte = [&character](std::size_t index) {
        return static_cast<std::uint8_t>(character[index]);
    };
    const std::uint8_t lead = byte(0);
    if (lead < 0x80U) {
        return lead;
    }
    if ((lead & 0xE0U) == 0xC0U && character.size() >= 2) {
        return ((lead & 0x1FU) << 6U) | (byte(1) & 0x3FU);
    }
    if ((lead & 0xF0U) == 0xE0U && character.size() >= 3) {
        return ((lead & 0x0FU) << 12U) | ((byte(1) & 0x3FU) << 6U) |
               (byte(2) & 0x3FU);
    }
    if ((lead & 0xF8U) == 0xF0U && character.size() >= 4) {
        return ((lead & 0x07U) << 18U) | ((byte(1) & 0x3FU) << 12U) |
               ((byte(2) & 0x3FU) << 6U) | (byte(3) & 0x3FU);
    }
    return lead;
}

bool IsChineseCodePoint(std::uint32_t value) {
    return (value >= 0x3400U && value <= 0x4DBFU) ||
           (value >= 0x4E00U && value <= 0x9FFFU) ||
           (value >= 0xF900U && value <= 0xFAFFU) ||
           (value >= 0x20000U && value <= 0x2FA1FU);
}

bool IsValidUtf8(const std::vector<std::uint8_t> &data) {
    std::size_t index = 0;
    while (index < data.size()) {
        const std::uint8_t lead = data[index];
        std::size_t width = 0;
        std::uint32_t value = 0;
        if (lead < 0x80U) {
            ++index;
            continue;
        }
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
            return false;
        }
        if (index + width > data.size()) {
            return false;
        }
        for (std::size_t offset = 1; offset < width; ++offset) {
            if ((data[index + offset] & 0xC0U) != 0x80U) {
                return false;
            }
            value = (value << 6U) | (data[index + offset] & 0x3FU);
        }
        if ((width == 2 && value < 0x80U) || (width == 3 && value < 0x800U) ||
            (width == 4 && value < 0x10000U) || value > 0x10FFFFU ||
            (value >= 0xD800U && value <= 0xDFFFU)) {
            return false;
        }
        index += width;
    }
    return true;
}

std::mt19937 &RandomEngine() {
    static thread_local std::mt19937 engine{std::random_device{}()};
    return engine;
}

std::int32_t RandomInt(std::int32_t minimum, std::int32_t maximum) {
    if (minimum >= maximum) {
        return minimum;
    }
    std::uniform_int_distribution<std::int32_t> distribution(minimum, maximum);
    return distribution(RandomEngine());
}

}  // namespace

std::int32_t ExtSupport1TextLength(const std::string &text) {
    return ext_support_1::GbkLength(text);
}

std::int32_t ExtSupport1TextLengthEx(const std::string &text) {
    return ext_support_1::Utf8CharacterCount(text);
}

std::string ExtSupport1TextLeft(const std::string &text, const std::string &needle,
                           std::int32_t start, bool ignore_case) {
    const std::size_t position = FindFrom(text, needle, start, ignore_case);
    if (position == std::string::npos) {
        return {};
    }
    return text.substr(0, position);
}

std::string ExtSupport1TextRight(const std::string &text, const std::string &needle,
                            std::int32_t start, bool ignore_case) {
    if (needle.empty()) {
        return {};
    }
    const std::string haystack = ignore_case ? ext_support_1::AsciiLower(text) : text;
    const std::string key = ignore_case ? ext_support_1::AsciiLower(needle) : needle;
    std::size_t position = std::string::npos;
    if (start < 0) {
        position = haystack.find(key, CharacterOffset(text, -start));
    } else {
        position = haystack.rfind(key);
    }
    if (position == std::string::npos) {
        return {};
    }
    return text.substr(position + needle.size());
}

std::string ExtSupport1TextBetween(const std::string &text, const std::string &prefix,
                              const std::string &suffix, std::int32_t start, bool ignore_case) {
    if (prefix.empty() || suffix.empty()) {
        return {};
    }
    const std::string haystack = ignore_case ? ext_support_1::AsciiLower(text) : text;
    const std::string left = ignore_case ? ext_support_1::AsciiLower(prefix) : prefix;
    const std::string right = ignore_case ? ext_support_1::AsciiLower(suffix) : suffix;
    std::size_t begin = std::string::npos;
    if (start < 0) {
        begin = haystack.rfind(left);
    } else {
        begin = haystack.find(left, CharacterOffset(text, start));
    }
    if (begin == std::string::npos) {
        return {};
    }
    begin += left.size();
    const std::size_t end = haystack.find(right, begin);
    if (end == std::string::npos) {
        return {};
    }
    return text.substr(begin, end - begin);
}

std::int32_t ExtSupport1TextOccurrences(const std::string &text, const std::string &needle,
                                   bool case_sensitive) {
    if (needle.empty()) {
        return 0;
    }
    const std::string haystack = case_sensitive ? text : ext_support_1::AsciiLower(text);
    const std::string key = case_sensitive ? needle : ext_support_1::AsciiLower(needle);
    std::int32_t count = 0;
    std::size_t position = 0;
    while ((position = haystack.find(key, position)) != std::string::npos) {
        ++count;
        position += key.size();
    }
    return count;
}

std::string ExtSupport1TextRemoveEmptyLines(const std::string &text) {
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    std::vector<std::string> kept;
    for (const std::string &line : lines) {
        if (line.find_first_not_of(" \t") != std::string::npos) {
            kept.push_back(line);
        }
    }
    return ext_support_1::JoinLines(kept);
}

std::string ExtSupport1TextUpper(const std::string &text) {
    return ext_support_1::AsciiUpper(text);
}

std::string ExtSupport1TextLower(const std::string &text) {
    return ext_support_1::AsciiLower(text);
}

std::string ExtSupport1TextReverse(const std::string &text, bool with_chinese) {
    if (!with_chinese) {
        return std::string(text.rbegin(), text.rend());
    }
    std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    std::reverse(characters.begin(), characters.end());
    std::string result;
    for (const std::string &character : characters) {
        result += character;
    }
    return result;
}

std::int32_t ExtSupport1TextLineCount(const std::string &text) {
    return static_cast<std::int32_t>(ext_support_1::SplitLines(text).size());
}

std::int32_t ExtSupport1TextLineOf(const std::string &text, const std::string &needle,
                              bool case_sensitive) {
    if (needle.empty()) {
        return 0;
    }
    const std::string haystack = case_sensitive ? text : ext_support_1::AsciiLower(text);
    const std::string key = case_sensitive ? needle : ext_support_1::AsciiLower(needle);
    const std::size_t position = haystack.find(key);
    if (position == std::string::npos) {
        return 0;
    }
    return 1 + static_cast<std::int32_t>(
                   std::count(haystack.begin(), haystack.begin() + position, '\n'));
}

std::string ExtSupport1TextAt(const std::string &text, std::int32_t position, bool /*full_width*/) {
    if (position <= 0) {
        return {};
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t index = static_cast<std::size_t>(position - 1);
    if (index >= characters.size()) {
        return {};
    }
    return characters[index];
}

std::string ExtSupport1TextInsertAt(const std::string &text, const std::string &inserted,
                               std::int32_t position) {
    std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    if (position <= 1) {
        return inserted + text;
    }
    const std::size_t index = static_cast<std::size_t>(position - 1);
    if (index >= characters.size()) {
        return text + inserted;
    }
    characters.insert(characters.begin() + static_cast<std::ptrdiff_t>(index), inserted);
    std::string result;
    for (const std::string &character : characters) {
        result += character;
    }
    return result;
}

std::string ExtSupport1TextDeleteLine(const std::string &text, std::int32_t line) {
    std::vector<std::string> lines = ext_support_1::SplitLines(text);
    if (line <= 0 || static_cast<std::size_t>(line) > lines.size()) {
        return text;
    }
    lines.erase(lines.begin() + (line - 1));
    std::string result = ext_support_1::JoinLines(lines);
    if (!text.empty() && text.back() == '\n' && !result.empty()) {
        result.push_back('\n');
    }
    return result;
}

std::int32_t ExtSupport1TextLineOccurrences(const std::string &text, std::int32_t line) {
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    if (line <= 0 || static_cast<std::size_t>(line) > lines.size()) {
        return -1;
    }
    const std::string &target = lines[static_cast<std::size_t>(line - 1)];
    return static_cast<std::int32_t>(
        std::count(lines.begin(), lines.end(), target));
}

std::string ExtSupport1TextDeduplicate(const std::string &text, const std::string &delimiter) {
    if (!delimiter.empty()) {
        std::vector<std::string> parts;
        std::size_t start = 0;
        while (start <= text.size()) {
            const std::size_t found = text.find(delimiter, start);
            if (found == std::string::npos) {
                parts.push_back(text.substr(start));
                break;
            }
            parts.push_back(text.substr(start, found - start));
            start = found + delimiter.size();
        }
        std::unordered_set<std::string> seen;
        std::vector<std::string> kept;
        for (const std::string &part : parts) {
            if (seen.insert(part).second) {
                kept.push_back(part);
            }
        }
        std::string result;
        for (std::size_t index = 0; index < kept.size(); ++index) {
            if (index > 0) {
                result += delimiter;
            }
            result += kept[index];
        }
        return result;
    }
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    std::unordered_set<std::string> seen;
    std::vector<std::string> kept;
    for (const std::string &line : lines) {
        if (seen.insert(line).second) {
            kept.push_back(line);
        }
    }
    return ext_support_1::JoinLines(kept);
}

std::string ExtSupport1TextTrim(const std::string &text) {
    const std::size_t begin = text.find_first_not_of(" \t\r\n");
    if (begin == std::string::npos) {
        return {};
    }
    const std::size_t end = text.find_last_not_of(" \t\r\n");
    return text.substr(begin, end - begin + 1);
}

std::string ExtSupport1TextRemoveLeft(const std::string &text, std::int32_t count) {
    if (count <= 0) {
        return text;
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t remove = std::min<std::size_t>(static_cast<std::size_t>(count),
                                                     characters.size());
    std::string result;
    for (std::size_t index = remove; index < characters.size(); ++index) {
        result += characters[index];
    }
    return result;
}

std::string ExtSupport1TextRemoveRight(const std::string &text, std::int32_t count) {
    if (count <= 0) {
        return text;
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t remove = std::min<std::size_t>(static_cast<std::size_t>(count),
                                                     characters.size());
    const std::size_t keep = characters.size() - remove;
    std::string result;
    for (std::size_t index = 0; index < keep; ++index) {
        result += characters[index];
    }
    return result;
}

std::string ExtSupport1TextRemoveMiddle(const std::string &text, std::int32_t start,
                                   std::int32_t count) {
    if (start <= 0 || count <= 0) {
        return text;
    }
    std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t begin = std::min<std::size_t>(static_cast<std::size_t>(start - 1),
                                                    characters.size());
    const std::size_t remove = std::min<std::size_t>(static_cast<std::size_t>(count),
                                                     characters.size() - begin);
    characters.erase(characters.begin() + static_cast<std::ptrdiff_t>(begin),
                     characters.begin() + static_cast<std::ptrdiff_t>(begin + remove));
    std::string result;
    for (const std::string &character : characters) {
        result += character;
    }
    return result;
}

std::string ExtSupport1TextSpaces(std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    return std::string(static_cast<std::size_t>(count), ' ');
}

std::string ExtSupport1TextLine(const std::string &text, std::int32_t line) {
    if (line <= 0) {
        return {};
    }
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    if (static_cast<std::size_t>(line) > lines.size()) {
        return {};
    }
    return lines[static_cast<std::size_t>(line - 1)];
}

std::string ExtSupport1TextFileLine(const std::string &path, std::int32_t line) {
    if (line <= 0) {
        return {};
    }
    std::ifstream stream(ext_support_1::Utf8ToWide(path).c_str(), std::ios::binary);
    if (!stream) {
        return {};
    }
    const std::string content((std::istreambuf_iterator<char>(stream)),
                              std::istreambuf_iterator<char>());
    const std::vector<std::string> lines = ext_support_1::SplitLines(content);
    if (static_cast<std::size_t>(line) > lines.size()) {
        return {};
    }
    return lines[static_cast<std::size_t>(line - 1)];
}

std::string ExtSupport1TextDeleteVariableLine(const std::string &text, std::int32_t line) {
    return ExtSupport1TextDeleteLine(text, line);
}

std::string ExtSupport1TextReplaceLine(const std::string &text, std::int32_t line,
                                  const std::string &content) {
    if (line <= 0) {
        return text;
    }
    std::vector<std::string> lines = ext_support_1::SplitLines(text);
    if (static_cast<std::size_t>(line) > lines.size()) {
        return text;
    }
    lines[static_cast<std::size_t>(line - 1)] = content;
    return JoinLinesKeepEnd(lines, EndsWithNewline(text));
}

std::string ExtSupport1TextInsertLineBefore(const std::string &text, std::int32_t line,
                                       const std::string &content) {
    if (text.empty()) {
        return content;
    }
    std::vector<std::string> lines = ext_support_1::SplitLines(text);
    std::size_t index = line <= 1 ? 0 : static_cast<std::size_t>(line - 1);
    index = std::min(index, lines.size());
    lines.insert(lines.begin() + static_cast<std::ptrdiff_t>(index), content);
    return JoinLinesKeepEnd(lines, EndsWithNewline(text));
}

std::string ExtSupport1TextInsertLineAfter(const std::string &text, std::int32_t line,
                                      const std::string &content) {
    if (text.empty()) {
        return content;
    }
    std::vector<std::string> lines = ext_support_1::SplitLines(text);
    std::size_t index = line <= 0 ? 0 : static_cast<std::size_t>(line);
    index = std::min(index, lines.size());
    lines.insert(lines.begin() + static_cast<std::ptrdiff_t>(index), content);
    return JoinLinesKeepEnd(lines, EndsWithNewline(text));
}

std::int32_t ExtSupport1TextLineOfOptimized(const std::string &text, const std::string &needle,
                                       std::int32_t start_line, bool case_sensitive) {
    if (needle.empty()) {
        return 0;
    }
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    std::size_t begin = start_line <= 1 ? 0 : static_cast<std::size_t>(start_line - 1);
    begin = std::min(begin, lines.size());
    const std::string key = case_sensitive ? needle : ext_support_1::AsciiLower(needle);
    for (std::size_t index = begin; index < lines.size(); ++index) {
        const std::string line = case_sensitive ? lines[index] : ext_support_1::AsciiLower(lines[index]);
        if (line.find(key) != std::string::npos) {
            return static_cast<std::int32_t>(index + 1);
        }
    }
    return 0;
}

std::int32_t ExtSupport1TextFind(const std::string &text, const std::string &needle,
                            std::int32_t start, bool ignore_case) {
    const std::size_t position = FindFrom(text, needle, start, ignore_case);
    if (position == std::string::npos) {
        return -1;
    }
    return ext_support_1::Utf8CharacterCount(std::string_view(text).substr(0, position)) + 1;
}

bool ExtSupport1TextIsNumeric(const std::string &text) {
    return !text.empty() && std::all_of(text.begin(), text.end(), [](unsigned char value) {
        return value >= '0' && value <= '9';
    });
}

bool ExtSupport1TextIsAlpha(const std::string &text) {
    return !text.empty() && std::all_of(text.begin(), text.end(), [](unsigned char value) {
        return (value >= 'A' && value <= 'Z') || (value >= 'a' && value <= 'z');
    });
}

bool ExtSupport1TextIsUpper(const std::string &text) {
    return !text.empty() && std::all_of(text.begin(), text.end(), [](unsigned char value) {
        return value >= 'A' && value <= 'Z';
    });
}

bool ExtSupport1TextIsLower(const std::string &text) {
    return !text.empty() && std::all_of(text.begin(), text.end(), [](unsigned char value) {
        return value >= 'a' && value <= 'z';
    });
}

bool ExtSupport1TextIsChinese(const std::string &text, bool /*regex_mode*/) {
    if (text.empty()) {
        return false;
    }
    for (const std::string &character : ext_support_1::Utf8Characters(text)) {
        if (!IsChineseCodePoint(DecodeCodePoint(character))) {
            return false;
        }
    }
    return true;
}

std::string ExtSupport1TextCapitalize(const std::string &text) {
    std::string result = text;
    for (char &character : result) {
        auto value = static_cast<unsigned char>(character);
        if (value >= 'a' && value <= 'z') {
            character = static_cast<char>(value - 'a' + 'A');
            break;
        }
        if (value >= 'A' && value <= 'Z') {
            break;
        }
    }
    return result;
}

std::string ExtSupport1TextPadZero(const std::string &text, std::int32_t length) {
    if (length <= 0 || text.size() >= static_cast<std::size_t>(length)) {
        return text;
    }
    return std::string(static_cast<std::size_t>(length) - text.size(), '0') + text;
}

std::string ExtSupport1TextGroupDigits(const std::string &text, std::int32_t group) {
    std::size_t begin = 0;
    std::string sign;
    if (!text.empty() && (text.front() == '-' || text.front() == '+')) {
        sign = text.substr(0, 1);
        begin = 1;
    }
    if (begin >= text.size() || !ExtSupport1TextIsNumeric(text.substr(begin))) {
        return text;
    }
    const std::size_t width = group > 0 ? static_cast<std::size_t>(group) : 3;
    const std::string digits = text.substr(begin);
    std::string result;
    result.reserve(digits.size() + digits.size() / width);
    for (std::size_t index = 0; index < digits.size(); ++index) {
        if (index != 0 && (digits.size() - index) % width == 0) {
            result.push_back(',');
        }
        result.push_back(digits[index]);
    }
    return sign + result;
}

std::string ExtSupport1TextBetweenReverse(const std::string &text, const std::string &right,
                                     const std::string &left, std::int32_t start,
                                     bool ignore_case) {
    if (left.empty() || right.empty()) {
        return {};
    }
    const std::string haystack = ignore_case ? ext_support_1::AsciiLower(text) : text;
    const std::string left_key = ignore_case ? ext_support_1::AsciiLower(left) : left;
    const std::string right_key = ignore_case ? ext_support_1::AsciiLower(right) : right;
    const std::size_t right_position = start > 0
                                           ? haystack.find(right_key, CharacterOffset(text, start))
                                           : haystack.rfind(right_key);
    if (right_position == std::string::npos) {
        return {};
    }
    const std::size_t left_position = haystack.rfind(left_key, right_position);
    if (left_position == std::string::npos) {
        return {};
    }
    const std::size_t content = left_position + left.size();
    if (content > right_position) {
        return {};
    }
    return text.substr(content, right_position - content);
}

std::string ExtSupport1TextRemoveBetween(const std::string &text, const std::string &prefix,
                                    const std::string &suffix, bool ignore_case,
                                    bool keep_prefix, bool keep_suffix) {
    if (prefix.empty() || suffix.empty()) {
        return text;
    }
    const std::string haystack = ignore_case ? ext_support_1::AsciiLower(text) : text;
    const std::string prefix_key = ignore_case ? ext_support_1::AsciiLower(prefix) : prefix;
    const std::string suffix_key = ignore_case ? ext_support_1::AsciiLower(suffix) : suffix;
    const std::size_t begin = haystack.find(prefix_key);
    if (begin == std::string::npos) {
        return text;
    }
    const std::size_t content = begin + prefix.size();
    const std::size_t end = haystack.find(suffix_key, content);
    if (end == std::string::npos) {
        return text;
    }
    std::string result = text.substr(0, begin);
    if (keep_prefix) {
        result += text.substr(begin, prefix.size());
    }
    if (keep_suffix) {
        result += text.substr(end, suffix.size());
    }
    result += text.substr(end + suffix.size());
    return result;
}

std::string ExtSupport1TextRemoveFound(const std::string &text, const std::string &prefix,
                                  const std::string &suffix, bool keep_both) {
    return ExtSupport1TextRemoveBetween(text, prefix, suffix, false, keep_both, keep_both);
}

std::int32_t ExtSupport1TextSplitCharacters(const std::string &text,
                                       std::vector<std::string> &characters) {
    characters = ext_support_1::Utf8Characters(text);
    return static_cast<std::int32_t>(characters.size());
}

void ExtSupport1TextPositions(const std::string &text, const std::string &needle,
                         std::vector<std::int32_t> &positions) {
    positions.clear();
    if (needle.empty()) {
        return;
    }
    std::size_t offset = 0;
    while (offset <= text.size()) {
        const std::size_t found = text.find(needle, offset);
        if (found == std::string::npos) {
            break;
        }
        positions.push_back(
            ext_support_1::Utf8CharacterCount(std::string_view(text).substr(0, found)) + 1);
        offset = found + needle.size();
    }
}

void ExtSupport1TextLinePositions(const std::string &text, std::int32_t line,
                             std::vector<std::int32_t> &positions) {
    positions.clear();
    if (line <= 0) {
        return;
    }
    const std::vector<std::string> lines = ext_support_1::SplitLines(text);
    if (static_cast<std::size_t>(line) > lines.size()) {
        return;
    }
    const std::string &target = lines[static_cast<std::size_t>(line - 1)];
    if (target.empty()) {
        return;
    }
    ExtSupport1TextPositions(text, target, positions);
}

std::int32_t ExtSupport1TextCode(const std::string &text, std::int32_t position) {
    if (position <= 0) {
        return 0;
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    const std::size_t index = static_cast<std::size_t>(position - 1);
    if (index >= characters.size()) {
        return 0;
    }
    return static_cast<std::int32_t>(DecodeCodePoint(characters[index]));
}

std::uint8_t ExtSupport1TextCodeByte(const std::string &text, std::int32_t position) {
    return static_cast<std::uint8_t>(ExtSupport1TextCode(text, position) & 0xFF);
}

std::int32_t ExtSupport1TextCodeWide(const std::vector<std::uint8_t> &data,
                                std::int32_t position) {
    if (position <= 0) {
        return 0;
    }
    const std::size_t offset = static_cast<std::size_t>(position - 1) * 2;
    if (offset + 1 >= data.size()) {
        return 0;
    }
    return static_cast<std::int32_t>(data[offset] | (data[offset + 1] << 8U));
}

std::int32_t ExtSupport1TextLengthWide(const std::vector<std::uint8_t> &data) {
    return static_cast<std::int32_t>(data.size() / 2);
}

bool ExtSupport1TextIsUtf8(const std::vector<std::uint8_t> &data) {
    return IsValidUtf8(data);
}

std::string ExtSupport1TextExtractChinese(const std::string &text) {
    std::string result;
    for (const std::string &character : ext_support_1::Utf8Characters(text)) {
        if (IsChineseCodePoint(DecodeCodePoint(character))) {
            result += character;
        }
    }
    return result;
}

std::string ExtSupport1TextWrapFixed(const std::string &text, std::int32_t width) {
    if (width <= 0) {
        return text;
    }
    const std::vector<std::string> characters = ext_support_1::Utf8Characters(text);
    std::string result;
    std::int32_t column = 0;
    for (const std::string &character : characters) {
        if (character == "\n") {
            result += character;
            column = 0;
            continue;
        }
        result += character;
        ++column;
        if (column >= width) {
            result.push_back('\n');
            column = 0;
        }
    }
    if (!result.empty() && result.back() == '\n' && text.back() != '\n') {
        result.pop_back();
    }
    return result;
}

std::string ExtSupport1TextRandomDigits(std::int32_t count, std::int32_t parity) {
    if (count <= 0) {
        return {};
    }
    std::string result;
    result.reserve(static_cast<std::size_t>(count));
    for (std::int32_t index = 0; index < count; ++index) {
        std::int32_t value = RandomInt(0, 9);
        if (parity == 1 && value % 2 == 0) {
            value = value == 8 ? 9 : value + 1;
        } else if (parity == 2 && value % 2 != 0) {
            value = value == 9 ? 8 : value + 1;
        }
        result.push_back(static_cast<char>('0' + value));
    }
    return result;
}

std::string ExtSupport1TextRandomLetters(std::int32_t count, std::int32_t letter_type) {
    if (count <= 0) {
        return {};
    }
    std::string result;
    result.reserve(static_cast<std::size_t>(count));
    for (std::int32_t index = 0; index < count; ++index) {
        const bool upper = letter_type == 1 || (letter_type != 2 && RandomInt(0, 1) == 0);
        const std::int32_t offset = RandomInt(0, 25);
        result.push_back(static_cast<char>((upper ? 'A' : 'a') + offset));
    }
    return result;
}

std::string ExtSupport1TextRandomChars(std::int32_t count, std::int32_t /*mode*/) {
    if (count <= 0) {
        return {};
    }
    std::string result;
    result.reserve(static_cast<std::size_t>(count));
    for (std::int32_t index = 0; index < count; ++index) {
        result.push_back(static_cast<char>(RandomInt(33, 126)));
    }
    return result;
}

std::string ExtSupport1TextRandomRange(std::int32_t start, std::int32_t end,
                                  std::int32_t parity) {
    if (start > end) {
        std::swap(start, end);
    }
    std::int32_t step = 1;
    if (parity == 1) {
        if (start % 2 == 0) {
            ++start;
        }
        step = 2;
    } else if (parity == 2) {
        if (start % 2 != 0) {
            ++start;
        }
        step = 2;
    }
    if (start > end) {
        return "0";
    }
    const std::int32_t count = (end - start) / step;
    const std::int32_t value = start + RandomInt(0, count) * step;
    return std::to_string(value);
}
