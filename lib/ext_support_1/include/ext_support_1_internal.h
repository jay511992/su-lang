#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace ext_support_1 {

std::wstring Utf8ToWide(std::string_view value);
std::string WideToUtf8(std::wstring_view value);
std::wstring AnsiToWide(std::string_view value);
std::string WideToAnsi(std::wstring_view value);
std::string AnsiToUtf8(std::string_view value);
std::string Utf8ToAnsi(std::string_view value);
std::string AsciiLower(std::string value);
std::string AsciiUpper(std::string value);
bool IEquals(std::string_view left, std::string_view right);
std::string TrimRight(std::string value);
std::vector<std::string> SplitLines(std::string_view text);
std::string JoinLines(const std::vector<std::string> &lines);
std::vector<std::string> Utf8Characters(std::string_view text);
std::int32_t Utf8CharacterCount(std::string_view text);
std::int32_t GbkLength(const std::string &text);
std::string NormalizeDirectory(std::string path);
std::string JoinPath(const std::string &directory, const std::string &name);
std::string HexByte(std::uint8_t value);
bool IsHex(char value);
std::uint8_t HexValue(char value);
std::string FormatFileTime(const FILETIME &value);

}  // namespace ext_support_1
