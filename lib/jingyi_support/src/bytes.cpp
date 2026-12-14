#include "jingyi_bytes.h"

#include "jingyi_internal.h"

#include <algorithm>

namespace {

std::size_t FindBytes(const std::vector<std::uint8_t> &data,
                      const std::vector<std::uint8_t> &needle, std::size_t start) {
    if (needle.empty() || start > data.size()) {
        return std::string::npos;
    }
    const auto found = std::search(data.begin() + static_cast<std::ptrdiff_t>(start), data.end(),
                                   needle.begin(), needle.end());
    return found == data.end() ? std::string::npos
                               : static_cast<std::size_t>(found - data.begin());
}

}  // namespace

std::int32_t JingYiBytesLength(const std::vector<std::uint8_t> &data) {
    return static_cast<std::int32_t>(data.size());
}

std::vector<std::uint8_t> JingYiBytesLeft(const std::vector<std::uint8_t> &data,
                                          std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    const std::size_t length = std::min<std::size_t>(static_cast<std::size_t>(count), data.size());
    return std::vector<std::uint8_t>(data.begin(), data.begin() + static_cast<std::ptrdiff_t>(length));
}

std::vector<std::uint8_t> JingYiBytesRight(const std::vector<std::uint8_t> &data,
                                           std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    const std::size_t length = std::min<std::size_t>(static_cast<std::size_t>(count), data.size());
    return std::vector<std::uint8_t>(data.end() - static_cast<std::ptrdiff_t>(length), data.end());
}

std::vector<std::uint8_t> JingYiBytesBetween(const std::vector<std::uint8_t> &data,
                                             const std::vector<std::uint8_t> &prefix,
                                             const std::vector<std::uint8_t> &suffix,
                                             std::int32_t start) {
    if (prefix.empty() || suffix.empty()) {
        return {};
    }
    const std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    const std::size_t begin = FindBytes(data, prefix, std::min(offset, data.size()));
    if (begin == std::string::npos) {
        return {};
    }
    const std::size_t content = begin + prefix.size();
    const std::size_t end = FindBytes(data, suffix, content);
    if (end == std::string::npos) {
        return {};
    }
    return std::vector<std::uint8_t>(data.begin() + static_cast<std::ptrdiff_t>(content),
                                     data.begin() + static_cast<std::ptrdiff_t>(end));
}

std::vector<std::uint8_t> JingYiBytesAt(const std::vector<std::uint8_t> &data,
                                        std::int32_t start, std::int32_t count) {
    if (start <= 0 || count <= 0 || static_cast<std::size_t>(start) > data.size()) {
        return {};
    }
    const std::size_t offset = static_cast<std::size_t>(start - 1);
    const std::size_t length = std::min<std::size_t>(static_cast<std::size_t>(count),
                                                     data.size() - offset);
    return std::vector<std::uint8_t>(data.begin() + static_cast<std::ptrdiff_t>(offset),
                                     data.begin() + static_cast<std::ptrdiff_t>(offset + length));
}

std::vector<std::uint8_t> JingYiBytesReplaceAt(const std::vector<std::uint8_t> &data,
                                               std::int32_t start, std::int32_t count,
                                               const std::vector<std::uint8_t> &replacement) {
    if (start <= 0) {
        return data;
    }
    const std::size_t offset = std::min<std::size_t>(static_cast<std::size_t>(start - 1), data.size());
    const std::size_t remove = count <= 0 ? 0 : std::min<std::size_t>(
                                                   static_cast<std::size_t>(count), data.size() - offset);
    std::vector<std::uint8_t> result;
    result.reserve(data.size() - remove + replacement.size());
    result.insert(result.end(), data.begin(), data.begin() + static_cast<std::ptrdiff_t>(offset));
    result.insert(result.end(), replacement.begin(), replacement.end());
    result.insert(result.end(), data.begin() + static_cast<std::ptrdiff_t>(offset + remove), data.end());
    return result;
}

std::vector<std::uint8_t> JingYiBytesReplace(const std::vector<std::uint8_t> &data,
                                             const std::vector<std::uint8_t> &needle,
                                             const std::vector<std::uint8_t> &replacement,
                                             std::int32_t start, std::int32_t count) {
    if (needle.empty()) {
        return data;
    }
    std::vector<std::uint8_t> result;
    std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    offset = std::min(offset, data.size());
    result.insert(result.end(), data.begin(), data.begin() + static_cast<std::ptrdiff_t>(offset));
    std::int32_t replaced = 0;
    while (offset < data.size()) {
        if (count > 0 && replaced >= count) {
            break;
        }
        const std::size_t found = FindBytes(data, needle, offset);
        if (found == std::string::npos) {
            break;
        }
        result.insert(result.end(), data.begin() + static_cast<std::ptrdiff_t>(offset),
                      data.begin() + static_cast<std::ptrdiff_t>(found));
        result.insert(result.end(), replacement.begin(), replacement.end());
        offset = found + needle.size();
        ++replaced;
    }
    result.insert(result.end(), data.begin() + static_cast<std::ptrdiff_t>(offset), data.end());
    return result;
}

std::int32_t JingYiBytesFind(const std::vector<std::uint8_t> &data,
                             const std::vector<std::uint8_t> &needle,
                             std::int32_t start) {
    if (needle.empty()) {
        return -1;
    }
    const std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    const std::size_t found = FindBytes(data, needle, std::min(offset, data.size()));
    return found == std::string::npos ? -1 : static_cast<std::int32_t>(found + 1);
}

std::string JingYiBytesToText(const std::vector<std::uint8_t> &data) {
    return jingyi::WideToUtf8(jingyi::Utf8ToWide(std::string(data.begin(), data.end())));
}

std::vector<std::uint8_t> JingYiTextToBytes(const std::string &text) {
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string JingYiBytesToHex(const std::vector<std::uint8_t> &data) {
    std::string result;
    result.reserve(data.size() * 2);
    for (const std::uint8_t value : data) {
        result += jingyi::HexByte(value);
    }
    return result;
}

std::vector<std::uint8_t> JingYiHexToBytes(const std::string &text) {
    std::vector<std::uint8_t> result;
    int high = -1;
    for (const char character : text) {
        if (!jingyi::IsHex(character)) {
            continue;
        }
        if (high < 0) {
            high = jingyi::HexValue(character);
        } else {
            result.push_back(static_cast<std::uint8_t>((high << 4) | jingyi::HexValue(character)));
            high = -1;
        }
    }
    return result;
}

std::vector<std::uint8_t> JingYiBytesBlank(std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    return std::vector<std::uint8_t>(static_cast<std::size_t>(count), 0);
}

std::vector<std::uint8_t> JingYiBytesReverse(const std::vector<std::uint8_t> &data) {
    return std::vector<std::uint8_t>(data.rbegin(), data.rend());
}

std::int32_t JingYiBytesToInt(const std::vector<std::uint8_t> &data,
                              std::int32_t position) {
    if (position <= 0) {
        return 0;
    }
    const std::size_t offset = static_cast<std::size_t>(position - 1);
    if (offset + 4 > data.size()) {
        return 0;
    }
    return static_cast<std::int32_t>(
        static_cast<std::uint32_t>(data[offset]) |
        (static_cast<std::uint32_t>(data[offset + 1]) << 8U) |
        (static_cast<std::uint32_t>(data[offset + 2]) << 16U) |
        (static_cast<std::uint32_t>(data[offset + 3]) << 24U));
}

std::vector<std::uint8_t> JingYiBytesReverseAsm(const std::vector<std::uint8_t> &data) {
    return JingYiBytesReverse(data);
}

std::vector<std::uint8_t> JingYiBytesBlankEx(std::int32_t count) {
    return JingYiBytesBlank(count);
}

std::intptr_t JingYiBytesPointer(const std::vector<std::uint8_t> &data) {
    return data.empty() ? 0 : reinterpret_cast<std::intptr_t>(data.data());
}

std::int32_t JingYiBytesBetweenBatch(const std::vector<std::uint8_t> &data,
                                     const std::vector<std::uint8_t> &left,
                                     const std::vector<std::uint8_t> &right,
                                     std::vector<std::vector<std::uint8_t>> &results,
                                     std::int32_t start) {
    results.clear();
    if (left.empty() || right.empty()) {
        return 0;
    }
    std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    offset = std::min(offset, data.size());
    while (offset <= data.size()) {
        const std::size_t begin = FindBytes(data, left, offset);
        if (begin == std::string::npos) {
            break;
        }
        const std::size_t content = begin + left.size();
        const std::size_t end = FindBytes(data, right, content);
        if (end == std::string::npos) {
            break;
        }
        results.emplace_back(data.begin() + static_cast<std::ptrdiff_t>(content),
                             data.begin() + static_cast<std::ptrdiff_t>(end));
        offset = end + right.size();
    }
    return static_cast<std::int32_t>(results.size());
}

std::vector<std::uint8_t> JingYiHexToBytes2(const std::string &text) {
    return JingYiHexToBytes(text);
}

std::vector<std::uint8_t> JingYiTextToBytesEx(const std::string &text) {
    return JingYiTextToBytes(text);
}

std::vector<std::uint8_t> JingYiBytesFindRight(const std::vector<std::uint8_t> &data,
                                               const std::vector<std::uint8_t> &needle,
                                               std::int32_t start) {
    if (needle.empty()) {
        return {};
    }
    const std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    const std::size_t found = FindBytes(data, needle, std::min(offset, data.size()));
    if (found == std::string::npos) {
        return {};
    }
    return std::vector<std::uint8_t>(
        data.begin() + static_cast<std::ptrdiff_t>(found + needle.size()), data.end());
}

std::vector<std::uint8_t> JingYiBytesFindMiddle(const std::vector<std::uint8_t> &data,
                                                const std::vector<std::uint8_t> &left,
                                                const std::vector<std::uint8_t> &right,
                                                std::int32_t start) {
    return JingYiBytesBetween(data, left, right, start);
}

std::vector<std::uint8_t> JingYiBytesFindLeft(const std::vector<std::uint8_t> &data,
                                              const std::vector<std::uint8_t> &needle,
                                              std::int32_t start) {
    if (needle.empty()) {
        return {};
    }
    const std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    const std::size_t found = FindBytes(data, needle, std::min(offset, data.size()));
    if (found == std::string::npos) {
        return {};
    }
    return std::vector<std::uint8_t>(data.begin(),
                                     data.begin() + static_cast<std::ptrdiff_t>(found));
}

std::int32_t JingYiBytesFindAll(const std::vector<std::uint8_t> &data,
                                const std::vector<std::uint8_t> &needle,
                                std::vector<std::int32_t> &results,
                                std::int32_t start) {
    results.clear();
    if (needle.empty()) {
        return 0;
    }
    std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    offset = std::min(offset, data.size());
    while (offset <= data.size()) {
        const std::size_t found = FindBytes(data, needle, offset);
        if (found == std::string::npos) {
            break;
        }
        results.push_back(static_cast<std::int32_t>(found + 1));
        offset = found + needle.size();
    }
    return static_cast<std::int32_t>(results.size());
}

std::string JingYiBytesToHex2(const std::vector<std::uint8_t> &data) {
    return JingYiBytesToHex(data);
}

std::string JingYiBytesToText2(const std::vector<std::uint8_t> &data) {
    return JingYiBytesToText(data);
}

std::string JingYiBytesToTextEx(const std::vector<std::uint8_t> &data) {
    return JingYiBytesToText(data);
}
