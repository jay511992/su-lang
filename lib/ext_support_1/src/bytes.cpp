#include "ext_support_1_bytes.h"

#include "ext_support_1_internal.h"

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

std::int32_t ExtSupport1BytesLength(const std::vector<std::uint8_t> &data) {
    return static_cast<std::int32_t>(data.size());
}

std::vector<std::uint8_t> ExtSupport1BytesLeft(const std::vector<std::uint8_t> &data,
                                          std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    const std::size_t length = std::min<std::size_t>(static_cast<std::size_t>(count), data.size());
    return std::vector<std::uint8_t>(data.begin(), data.begin() + static_cast<std::ptrdiff_t>(length));
}

std::vector<std::uint8_t> ExtSupport1BytesRight(const std::vector<std::uint8_t> &data,
                                           std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    const std::size_t length = std::min<std::size_t>(static_cast<std::size_t>(count), data.size());
    return std::vector<std::uint8_t>(data.end() - static_cast<std::ptrdiff_t>(length), data.end());
}

std::vector<std::uint8_t> ExtSupport1BytesBetween(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1BytesAt(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1BytesReplaceAt(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1BytesReplace(const std::vector<std::uint8_t> &data,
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

std::int32_t ExtSupport1BytesFind(const std::vector<std::uint8_t> &data,
                             const std::vector<std::uint8_t> &needle,
                             std::int32_t start) {
    if (needle.empty()) {
        return -1;
    }
    const std::size_t offset = start <= 1 ? 0 : static_cast<std::size_t>(start - 1);
    const std::size_t found = FindBytes(data, needle, std::min(offset, data.size()));
    return found == std::string::npos ? -1 : static_cast<std::int32_t>(found + 1);
}

std::string ExtSupport1BytesToText(const std::vector<std::uint8_t> &data) {
    return ext_support_1::WideToUtf8(ext_support_1::Utf8ToWide(std::string(data.begin(), data.end())));
}

std::vector<std::uint8_t> ExtSupport1TextToBytes(const std::string &text) {
    return std::vector<std::uint8_t>(text.begin(), text.end());
}

std::string ExtSupport1BytesToHex(const std::vector<std::uint8_t> &data) {
    std::string result;
    result.reserve(data.size() * 2);
    for (const std::uint8_t value : data) {
        result += ext_support_1::HexByte(value);
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1HexToBytes(const std::string &text) {
    std::vector<std::uint8_t> result;
    int high = -1;
    for (const char character : text) {
        if (!ext_support_1::IsHex(character)) {
            continue;
        }
        if (high < 0) {
            high = ext_support_1::HexValue(character);
        } else {
            result.push_back(static_cast<std::uint8_t>((high << 4) | ext_support_1::HexValue(character)));
            high = -1;
        }
    }
    return result;
}

std::vector<std::uint8_t> ExtSupport1BytesBlank(std::int32_t count) {
    if (count <= 0) {
        return {};
    }
    return std::vector<std::uint8_t>(static_cast<std::size_t>(count), 0);
}

std::vector<std::uint8_t> ExtSupport1BytesReverse(const std::vector<std::uint8_t> &data) {
    return std::vector<std::uint8_t>(data.rbegin(), data.rend());
}

std::int32_t ExtSupport1BytesToInt(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1BytesReverseAsm(const std::vector<std::uint8_t> &data) {
    return ExtSupport1BytesReverse(data);
}

std::vector<std::uint8_t> ExtSupport1BytesBlankEx(std::int32_t count) {
    return ExtSupport1BytesBlank(count);
}

std::intptr_t ExtSupport1BytesPointer(const std::vector<std::uint8_t> &data) {
    return data.empty() ? 0 : reinterpret_cast<std::intptr_t>(data.data());
}

std::int32_t ExtSupport1BytesBetweenBatch(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1HexToBytes2(const std::string &text) {
    return ExtSupport1HexToBytes(text);
}

std::vector<std::uint8_t> ExtSupport1TextToBytesEx(const std::string &text) {
    return ExtSupport1TextToBytes(text);
}

std::vector<std::uint8_t> ExtSupport1BytesFindRight(const std::vector<std::uint8_t> &data,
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

std::vector<std::uint8_t> ExtSupport1BytesFindMiddle(const std::vector<std::uint8_t> &data,
                                                const std::vector<std::uint8_t> &left,
                                                const std::vector<std::uint8_t> &right,
                                                std::int32_t start) {
    return ExtSupport1BytesBetween(data, left, right, start);
}

std::vector<std::uint8_t> ExtSupport1BytesFindLeft(const std::vector<std::uint8_t> &data,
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

std::int32_t ExtSupport1BytesFindAll(const std::vector<std::uint8_t> &data,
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

std::string ExtSupport1BytesToHex2(const std::vector<std::uint8_t> &data) {
    return ExtSupport1BytesToHex(data);
}

std::string ExtSupport1BytesToText2(const std::vector<std::uint8_t> &data) {
    return ExtSupport1BytesToText(data);
}

std::string ExtSupport1BytesToTextEx(const std::vector<std::uint8_t> &data) {
    return ExtSupport1BytesToText(data);
}
