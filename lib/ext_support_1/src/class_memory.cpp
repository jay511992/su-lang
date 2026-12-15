#include "ext_support_1_class_memory.h"

#include "ext_support_1_class_internal.h"

#include <algorithm>
#include <cctype>

#pragma comment(lib, "kernel32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "psapi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "rasapi32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "comctl32.lib")

namespace {

struct State {};

constexpr DWORD kProcessAccess = PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION;

HANDLE OpenById(std::int32_t pid) {
    if (pid <= 0) {
        return nullptr;
    }
    return ::OpenProcess(kProcessAccess, FALSE, static_cast<DWORD>(pid));
}

std::intptr_t ParseAddress(const std::string &expression) {
    std::string text;
    for (const char ch : expression) {
        if (!std::isspace(static_cast<unsigned char>(ch))) {
            text.push_back(ch);
        }
    }
    std::int64_t total = 0;
    std::size_t position = 0;
    int sign = 1;
    while (position < text.size()) {
        char ch = text[position];
        if (ch == '+' || ch == '-') {
            sign = ch == '-' ? -1 : 1;
            ++position;
            continue;
        }
        int base = 10;
        if (position + 1 < text.size() && text[position] == '0' &&
            (text[position + 1] == 'x' || text[position + 1] == 'X')) {
            base = 16;
            position += 2;
        }
        const std::size_t start = position;
        while (position < text.size() &&
               std::isxdigit(static_cast<unsigned char>(text[position]))) {
            ++position;
        }
        if (start == position) {
            ++position;
            continue;
        }
        total += sign * static_cast<std::int64_t>(
            std::stoll(text.substr(start, position - start), nullptr, base));
        sign = 1;
    }
    return static_cast<std::intptr_t>(total);
}

bool ReadRemote(HANDLE process, std::intptr_t address, void *buffer, std::size_t size) {
    if (process == nullptr || address == 0 || buffer == nullptr || size == 0) {
        return false;
    }
    SIZE_T read = 0;
    return ::ReadProcessMemory(process, reinterpret_cast<LPCVOID>(address), buffer,
                               size, &read) != FALSE && read == size;
}

bool WriteRemote(HANDLE process, std::intptr_t address, const void *buffer, std::size_t size) {
    if (process == nullptr || address == 0 || buffer == nullptr || size == 0) {
        return false;
    }
    SIZE_T written = 0;
    return ::WriteProcessMemory(process, reinterpret_cast<LPVOID>(address), buffer,
                                size, &written) != FALSE && written == size;
}

template <typename T>
T ReadValue(HANDLE process, std::intptr_t address) {
    T value{};
    if (process != nullptr) {
        ReadRemote(process, address, &value, sizeof(value));
    } else {
        ext_support_1::ReadPointerValue(address, &value);
    }
    return value;
}

template <typename T>
bool WriteValue(HANDLE process, std::intptr_t address, const T &value) {
    return process != nullptr ? WriteRemote(process, address, &value, sizeof(value))
                              : ext_support_1::WritePointerValue(address, value);
}

HANDLE ProcessForId(std::int32_t pid) {
    return OpenById(pid);
}

HANDLE ProcessForHandle(std::int32_t handle) {
    return reinterpret_cast<HANDLE>(static_cast<std::intptr_t>(handle));
}

std::string ReadText(HANDLE process, std::intptr_t address, std::int32_t length) {
    const std::size_t size = length > 0 ? static_cast<std::size_t>(length) : 4096;
    std::vector<char> buffer(size + 1, '\0');
    if (process != nullptr) {
        if (!ReadRemote(process, address, buffer.data(), size)) {
            return {};
        }
    } else if (!ext_support_1::ReadPointerBytes(address, size, buffer.data())) {
        return {};
    }
    const auto end = std::find(buffer.begin(), buffer.begin() + static_cast<std::ptrdiff_t>(size), '\0');
    return std::string(buffer.begin(), end);
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1MemoryHandle ExtSupport1MemoryCreate() {
    return Table().Create();
}

bool ExtSupport1MemoryRelease(ExtSupport1MemoryHandle self) {
    return Table().Release(self);
}

// @class 类_内存
// @method 读代码_整数
std::int32_t ExtSupport1MemoryM01(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto address = ParseAddress(p2);
    const auto value = ReadValue<std::int32_t>(process, address);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读代码_字节集
std::vector<std::uint8_t> ExtSupport1MemoryM02(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto address = ParseAddress(p2);
    std::vector<std::uint8_t> bytes(4, 0);
    if (process != nullptr) {
        ReadRemote(process, address, bytes.data(), bytes.size());
        ::CloseHandle(process);
    } else {
        ext_support_1::ReadPointerBytes(address, bytes.size(), bytes.data());
    }
    return bytes;
}

// @class 类_内存
// @method 读短整数
std::int16_t ExtSupport1MemoryM03(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<std::int16_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读短整数1
std::int16_t ExtSupport1MemoryM04(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    return ReadValue<std::int16_t>(ProcessForHandle(p1), static_cast<std::intptr_t>(p2));
}

// @class 类_内存
// @method 读日期时间
ExtSupport1DateTime ExtSupport1MemoryM05(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    std::int64_t ticks = ReadValue<std::int64_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    FILETIME file{static_cast<DWORD>(ticks & 0xFFFFFFFFu), static_cast<DWORD>(ticks >> 32)};
    return ext_support_1::FileTimeToTimePoint(file);
}

// @class 类_内存
// @method 读双精度小数
double ExtSupport1MemoryM06(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<double>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读文本
std::string ExtSupport1MemoryM07(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const std::string text = ReadText(process, static_cast<std::intptr_t>(p2), p3);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return text;
}

// @class 类_内存
// @method 读文本1
std::string ExtSupport1MemoryM08(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    return ReadText(ProcessForHandle(p1), static_cast<std::intptr_t>(p2), p3);
}

// @class 类_内存
// @method 读小数
float ExtSupport1MemoryM09(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<float>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读长整数
std::int64_t ExtSupport1MemoryM10(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<std::int64_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读长整数1
std::int64_t ExtSupport1MemoryM11(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    return ReadValue<std::int64_t>(ProcessForHandle(p1), static_cast<std::intptr_t>(p2));
}

// @class 类_内存
// @method 读整数
std::int32_t ExtSupport1MemoryM12(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<std::int32_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读整数1
std::int32_t ExtSupport1MemoryM13(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    return ReadValue<std::int32_t>(ProcessForHandle(p1), static_cast<std::intptr_t>(p2));
}

// @class 类_内存
// @method 读子程序指针
std::intptr_t ExtSupport1MemoryM14(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<std::intptr_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读字节
std::uint8_t ExtSupport1MemoryM15(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto value = ReadValue<std::uint8_t>(process, static_cast<std::intptr_t>(p2));
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return value;
}

// @class 类_内存
// @method 读字节集
std::vector<std::uint8_t> ExtSupport1MemoryM16(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const std::size_t size = p3 > 0 ? static_cast<std::size_t>(p3) : 0;
    std::vector<std::uint8_t> bytes(size, 0);
    if (size > 0) {
        if (process != nullptr) {
            ReadRemote(process, static_cast<std::intptr_t>(p2), bytes.data(), size);
        } else {
            ext_support_1::ReadPointerBytes(static_cast<std::intptr_t>(p2), size, bytes.data());
        }
    }
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return bytes;
}

// @class 类_内存
// @method 读字节集_64
std::vector<std::uint8_t> ExtSupport1MemoryM17(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2, std::int64_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const std::size_t size = p3 > 0 ? static_cast<std::size_t>(p3) : 0;
    std::vector<std::uint8_t> bytes(size, 0);
    if (size > 0) {
        ReadRemote(process, ParseAddress(p2), bytes.data(), size);
    }
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return bytes;
}

// @class 类_内存
// @method 取属性
bool ExtSupport1MemoryM18(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::vector<std::string> &p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    p3.clear();
    HANDLE process = ProcessForHandle(p1);
    MEMORY_BASIC_INFORMATION info{};
    if (process == nullptr ||
        ::VirtualQueryEx(process, reinterpret_cast<LPCVOID>(static_cast<std::intptr_t>(p2)),
                         &info, sizeof(info)) == 0) {
        return false;
    }
    p3.push_back("基址=" + std::to_string(reinterpret_cast<std::uintptr_t>(info.BaseAddress)));
    p3.push_back("大小=" + std::to_string(info.RegionSize));
    p3.push_back("状态=" + std::to_string(info.State));
    p3.push_back("保护=" + std::to_string(info.Protect));
    p3.push_back("类型=" + std::to_string(info.Type));
    return true;
}

// @class 类_内存
// @method 搜索
std::int32_t ExtSupport1MemoryM19(ExtSupport1MemoryHandle self, std::int32_t p1, const std::vector<std::uint8_t> & p2, std::vector<std::int32_t> & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    p3.clear();
    if (p2.empty()) {
        return 0;
    }
    HANDLE process = ProcessForId(p1);
    if (process == nullptr) {
        return 0;
    }
    std::uintptr_t address = 0;
    MEMORY_BASIC_INFORMATION info{};
    constexpr std::size_t kMaxScanned = 64u * 1024u * 1024u;
    std::size_t scanned = 0;
    while (scanned < kMaxScanned &&
           ::VirtualQueryEx(process, reinterpret_cast<LPCVOID>(address), &info, sizeof(info)) != 0) {
        const std::size_t size = info.RegionSize;
        if (info.State == MEM_COMMIT && (info.Protect & PAGE_GUARD) == 0 &&
            size <= 4u * 1024u * 1024u && scanned + size <= kMaxScanned) {
            std::vector<std::uint8_t> buffer(size);
            SIZE_T read = 0;
            if (::ReadProcessMemory(process, info.BaseAddress, buffer.data(), size, &read) && read == size) {
                for (std::size_t offset = 0; offset + p2.size() <= read; ++offset) {
                    if (std::equal(p2.begin(), p2.end(), buffer.begin() + static_cast<std::ptrdiff_t>(offset))) {
                        p3.push_back(static_cast<std::int32_t>(
                            reinterpret_cast<std::uintptr_t>(info.BaseAddress) + offset));
                    }
                }
            }
            scanned += size;
        }
        address = reinterpret_cast<std::uintptr_t>(info.BaseAddress) + size;
        if (address <= reinterpret_cast<std::uintptr_t>(info.BaseAddress)) {
            break;
        }
    }
    ::CloseHandle(process);
    return static_cast<std::int32_t>(p3.size());
}

// @class 类_内存
// @method 写代码
bool ExtSupport1MemoryM20(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    HANDLE process = ProcessForId(p1);
    const auto address = ParseAddress(p2);
    const std::int32_t value = 0;
    const bool ok = WriteValue(process, address, value);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写文本
bool ExtSupport1MemoryM21(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const bool ok = WriteRemote(process, static_cast<std::intptr_t>(p2), p3.data(), p3.size());
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写小数
bool ExtSupport1MemoryM22(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, float p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const bool ok = WriteValue(process, static_cast<std::intptr_t>(p2), p3);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写整数
bool ExtSupport1MemoryM23(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3, std::int32_t p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    HANDLE process = ProcessForId(p1);
    bool ok = false;
    if (p4 == 1) {
        ok = WriteValue(process, static_cast<std::intptr_t>(p2), static_cast<std::int16_t>(p3));
    } else if (p4 == 2) {
        ok = WriteValue(process, static_cast<std::intptr_t>(p2), static_cast<std::int64_t>(p3));
    } else {
        ok = WriteValue(process, static_cast<std::intptr_t>(p2), p3);
    }
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写字节
bool ExtSupport1MemoryM24(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::uint8_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const bool ok = WriteValue(process, static_cast<std::intptr_t>(p2), p3);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写字节集
bool ExtSupport1MemoryM25(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, const std::vector<std::uint8_t> & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForId(p1);
    const bool ok = WriteRemote(process, static_cast<std::intptr_t>(p2), p3.data(), p3.size());
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok;
}

// @class 类_内存
// @method 写字节集_64
std::int32_t ExtSupport1MemoryM26(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2, std::int64_t p3, const std::vector<std::uint8_t> & p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    HANDLE process = ProcessForId(p1);
    const std::size_t size = std::min<std::size_t>(
        p3 > 0 ? static_cast<std::size_t>(p3) : 0, p4.size());
    const bool ok = size > 0 &&
        WriteRemote(process, ParseAddress(p2), p4.data(), size);
    if (process != nullptr) {
        ::CloseHandle(process);
    }
    return ok ? static_cast<std::int32_t>(size) : 0;
}

// @class 类_内存
// @method 置属性
std::int32_t ExtSupport1MemoryM27(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    HANDLE process = ProcessForHandle(p1);
    if (process == nullptr) {
        return 0;
    }
    DWORD old = 0;
    return ::VirtualProtectEx(process, reinterpret_cast<LPVOID>(static_cast<std::intptr_t>(p2)),
                              1, static_cast<DWORD>(p3), &old) != FALSE
               ? static_cast<std::int32_t>(old) : 0;
}
