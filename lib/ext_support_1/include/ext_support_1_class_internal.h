#pragma once

// 扩展支持库1 类模块公共基础设施。
// 易语言类模块以类变量承载实例，本支持库显式化为不透明整数句柄；
// 每个类模块的 .cpp 用 ClassInstanceTable 管理自己的实例状态。

#include "ext_support_1_internal.h"

#include <chrono>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace ext_support_1 {

// 句柄 -> 实例状态。Get 返回 shared_ptr，调用期间状态保持存活；
// Release 后仍持有 shared_ptr 的调用可安全完成，不会访问已释放内存。
template <typename State>
class ClassInstanceTable {
public:
    std::intptr_t Create() {
        std::lock_guard<std::mutex> guard(mutex_);
        const std::intptr_t handle = static_cast<std::intptr_t>(++next_);
        states_.emplace(handle, std::make_shared<State>());
        return handle;
    }

    bool Release(std::intptr_t handle) {
        std::lock_guard<std::mutex> guard(mutex_);
        return states_.erase(handle) != 0;
    }

    std::shared_ptr<State> Get(std::intptr_t handle) const {
        std::lock_guard<std::mutex> guard(mutex_);
        const auto it = states_.find(handle);
        return it == states_.end() ? nullptr : it->second;
    }

private:
    mutable std::mutex mutex_;
    std::intptr_t next_ = 0;
    std::unordered_map<std::intptr_t, std::shared_ptr<State>> states_;
};

inline std::chrono::system_clock::time_point FileTimeToTimePoint(const FILETIME &value) {
    const ULARGE_INTEGER large{{value.dwLowDateTime, value.dwHighDateTime}};
    // FILETIME(1601-01-01) 与 system_clock epoch 之间的 100ns 间隔数。
    constexpr std::int64_t epoch_offset = 116444736000000000LL;
    const auto ticks = static_cast<std::int64_t>(large.QuadPart) - epoch_offset;
    return std::chrono::system_clock::time_point(
        std::chrono::duration_cast<std::chrono::system_clock::duration>(
            std::chrono::duration<std::int64_t, std::ratio<1, 10000000>>(ticks)));
}

inline FILETIME TimePointToFileTime(std::chrono::system_clock::time_point value) {
    constexpr std::int64_t epoch_offset = 116444736000000000LL;
    const auto ticks = std::chrono::duration_cast<
        std::chrono::duration<std::int64_t, std::ratio<1, 10000000>>>(
        value.time_since_epoch()).count() + epoch_offset;
    ULARGE_INTEGER large{};
    large.QuadPart = static_cast<ULONGLONG>(ticks);
    return FILETIME{large.LowPart, large.HighPart};
}

inline std::wstring Wide(const std::string &value) {
    return Utf8ToWide(value);
}

inline std::string Utf8(const std::wstring &value) {
    return WideToUtf8(value);
}

// 通过系统内存访问接口核对地址与实际字节数，不依赖 MSVC SEH 语法。
template <typename T>
bool ReadPointerValue(std::intptr_t address, T *output) {
    if (address == 0 || output == nullptr) {
        return false;
    }
    SIZE_T copied = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void *>(address),
                             output, sizeof(T), &copied) && copied == sizeof(T);
}

template <typename T>
bool WritePointerValue(std::intptr_t address, const T &value) {
    if (address == 0) {
        return false;
    }
    SIZE_T copied = 0;
    return WriteProcessMemory(GetCurrentProcess(), reinterpret_cast<void *>(address),
                              &value, sizeof(T), &copied) && copied == sizeof(T);
}

inline bool ReadPointerBytes(std::intptr_t address, std::size_t size, void *output) {
    if (address == 0 || output == nullptr || size == 0) {
        return false;
    }
    SIZE_T copied = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void *>(address),
                             output, size, &copied) && copied == size;
}

inline bool WritePointerBytes(std::intptr_t address, const void *data, std::size_t size) {
    if (address == 0 || data == nullptr || size == 0) {
        return false;
    }
    SIZE_T copied = 0;
    return WriteProcessMemory(GetCurrentProcess(), reinterpret_cast<void *>(address),
                              data, size, &copied) && copied == size;
}

inline std::string UrlEncode(std::string_view value) {
    static constexpr char hex[] = "0123456789ABCDEF";
    std::string result;
    for (const unsigned char ch : value) {
        if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
            (ch >= '0' && ch <= '9') || ch == '-' || ch == '_' || ch == '.' || ch == '~') {
            result.push_back(static_cast<char>(ch));
        } else {
            result.push_back('%');
            result.push_back(hex[ch >> 4]);
            result.push_back(hex[ch & 0x0F]);
        }
    }
    return result;
}

inline std::string UrlDecode(std::string_view value) {
    std::string result;
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (value[i] == '%' && i + 2 < value.size() && IsHex(value[i + 1]) && IsHex(value[i + 2])) {
            result.push_back(static_cast<char>((HexValue(value[i + 1]) << 4) | HexValue(value[i + 2])));
            i += 2;
        } else if (value[i] == '+') {
            result.push_back(' ');
        } else {
            result.push_back(value[i]);
        }
    }
    return result;
}

inline std::string JsonEscape(std::string_view value) {
    std::string result;
    for (const char ch : value) {
        switch (ch) {
            case '"': result += "\\\""; break;
            case '\\': result += "\\\\"; break;
            case '\n': result += "\\n"; break;
            case '\r': result += "\\r"; break;
            case '\t': result += "\\t"; break;
            default: result.push_back(ch); break;
        }
    }
    return result;
}

}  // namespace ext_support_1
