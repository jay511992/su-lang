#include "bytes.h"

#include <algorithm>
#include <cstring>
#include <stdexcept>

std::int32_t CoreBinaryLength(const sulang::core::ByteArray &value)
{
    return static_cast<std::int32_t>(value.size());
}
sulang::core::ByteArray CoreBinaryLeft(const sulang::core::ByteArray &value, std::int32_t count)
{
    const auto size = std::min<std::size_t>(value.size(), static_cast<std::size_t>(std::max<std::int32_t>(0, count)));
    return {value.begin(), value.begin() + static_cast<std::ptrdiff_t>(size)};
}
sulang::core::ByteArray CoreBinaryRight(const sulang::core::ByteArray &value, std::int32_t count)
{
    const auto size = std::min<std::size_t>(value.size(), static_cast<std::size_t>(std::max<std::int32_t>(0, count)));
    return {value.end() - static_cast<std::ptrdiff_t>(size), value.end()};
}
sulang::core::ByteArray CoreBinaryMid(const sulang::core::ByteArray &value, std::int32_t start, std::int32_t count)
{
    if (start <= 0 || count <= 0)
        return {};
    const auto begin = std::min<std::size_t>(value.size(), static_cast<std::size_t>(start - 1));
    const auto end = std::min(value.size(), begin + static_cast<std::size_t>(count));
    return {value.begin() + static_cast<std::ptrdiff_t>(begin), value.begin() + static_cast<std::ptrdiff_t>(end)};
}
std::int32_t CoreFindBinary(const sulang::core::ByteArray &value, const sulang::core::ByteArray &needle,
                              std::int32_t start)
{
    const auto begin =
        value.begin() + static_cast<std::ptrdiff_t>(std::min<std::size_t>(
                            value.size(), static_cast<std::size_t>(std::max<std::int32_t>(1, start) - 1)));
    const auto found = std::search(begin, value.end(), needle.begin(), needle.end());
    return found == value.end() ? -1 : static_cast<std::int32_t>(std::distance(value.begin(), found) + 1);
}
std::int32_t CoreFindBinaryReverse(const sulang::core::ByteArray &value, const sulang::core::ByteArray &needle,
                                     std::int32_t start)
{
    if (needle.empty())
        return std::min<std::int32_t>(start, static_cast<std::int32_t>(value.size())) + 1;
    const auto end_index =
        start <= 0 ? value.size() : std::min<std::size_t>(value.size(), static_cast<std::size_t>(start));
    if (needle.size() > end_index)
        return -1;
    for (std::size_t index = end_index - needle.size() + 1; index-- > 0;)
    {
        if (std::equal(needle.begin(), needle.end(), value.begin() + static_cast<std::ptrdiff_t>(index)))
            return static_cast<std::int32_t>(index + 1);
        if (index == 0)
            break;
    }
    return -1;
}
sulang::core::ByteArray CoreReplaceBinary(const sulang::core::ByteArray &value, std::int32_t start,
                                            std::int32_t length, const sulang::core::ByteArray &replacement)
{
    auto result = value;
    const auto begin = start <= 0 ? 0 : std::min<std::size_t>(result.size(), static_cast<std::size_t>(start - 1));
    const auto end = std::min(result.size(), begin + static_cast<std::size_t>(std::max<std::int32_t>(0, length)));
    result.erase(result.begin() + static_cast<std::ptrdiff_t>(begin),
                 result.begin() + static_cast<std::ptrdiff_t>(end));
    result.insert(result.begin() + static_cast<std::ptrdiff_t>(begin), replacement.begin(), replacement.end());
    return result;
}
sulang::core::ByteArray CoreReplaceSubBinary(const sulang::core::ByteArray &value,
                                               const sulang::core::ByteArray &needle,
                                               const sulang::core::ByteArray &replacement, std::int32_t start,
                                               std::int32_t count)
{
    if (needle.empty())
        return value;
    auto result = value;
    std::size_t position = static_cast<std::size_t>(std::max<std::int32_t>(1, start) - 1);
    std::int32_t replaced = 0;
    while (position <= result.size() && (count <= 0 || replaced < count))
    {
        const auto found = std::search(result.begin() + static_cast<std::ptrdiff_t>(position), result.end(),
                                       needle.begin(), needle.end());
        if (found == result.end())
            break;
        position = static_cast<std::size_t>(std::distance(result.begin(), found));
        result.erase(found, found + static_cast<std::ptrdiff_t>(needle.size()));
        result.insert(result.begin() + static_cast<std::ptrdiff_t>(position), replacement.begin(), replacement.end());
        position += replacement.size();
        ++replaced;
    }
    return result;
}
sulang::core::ByteArray CoreZeroBytes(std::int32_t count)
{
    return sulang::core::ByteArray(static_cast<std::size_t>(std::max<std::int32_t>(0, count)), 0);
}
sulang::core::ByteArray CoreRepeatBinary(std::int32_t count, const sulang::core::ByteArray &value)
{
    sulang::core::ByteArray result;
    for (std::int32_t index = 0; index < count; ++index)
        result.insert(result.end(), value.begin(), value.end());
    return result;
}
std::vector<sulang::core::ByteArray> CoreSplitBinary(const sulang::core::ByteArray &value,
                                                       const sulang::core::ByteArray &separator, std::int32_t limit)
{
    if (separator.empty())
        return {value};
    std::vector<sulang::core::ByteArray> result;
    auto begin = value.begin();
    while (limit <= 0 || static_cast<std::int32_t>(result.size() + 1) < limit)
    {
        const auto found = std::search(begin, value.end(), separator.begin(), separator.end());
        if (found == value.end())
            break;
        result.emplace_back(begin, found);
        begin = found + static_cast<std::ptrdiff_t>(separator.size());
    }
    result.emplace_back(begin, value.end());
    return result;
}
std::int32_t CoreReadInt32(const sulang::core::ByteArray &value, std::int32_t offset, bool reverse_bytes)
{
    if (offset < 0 || static_cast<std::size_t>(offset) + 4 > value.size())
        throw std::out_of_range("字节集整数读取越界");
    std::uint8_t bytes[4];
    std::copy_n(value.begin() + offset, 4, bytes);
    if (reverse_bytes)
        std::reverse(std::begin(bytes), std::end(bytes));
    std::int32_t result;
    std::memcpy(&result, bytes, sizeof(result));
    return result;
}
bool CoreWriteInt32(sulang::core::ByteArray &value, std::int32_t offset, std::int32_t number, bool reverse_bytes)
{
    if (offset < 0 || static_cast<std::size_t>(offset) + 4 > value.size())
        return false;
    std::uint8_t bytes[4];
    std::memcpy(bytes, &number, sizeof(number));
    if (reverse_bytes)
        std::reverse(std::begin(bytes), std::end(bytes));
    std::copy(std::begin(bytes), std::end(bytes), value.begin() + offset);
    return true;
}
