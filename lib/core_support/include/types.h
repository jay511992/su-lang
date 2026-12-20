#pragma once

#include <any>
#include <chrono>
#include <cstdint>
#include <string>
#include <vector>

namespace sulang::core
{
using ByteArray = std::vector<std::uint8_t>;
using StringArray = std::vector<std::string>;
using DateTime = std::chrono::system_clock::time_point;
} // namespace sulang::core

// 易语言字节集支持用 + 连接。
inline std::vector<std::uint8_t> operator+(std::vector<std::uint8_t> left,
                                           const std::vector<std::uint8_t> &right)
{
    left.insert(left.end(), right.begin(), right.end());
    return left;
}
