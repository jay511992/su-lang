#include "ext_support_1_class_cpuinfo.h"

#include "ext_support_1_class_internal.h"

#include <intrin.h>
#include <pdh.h>
#include <powrprof.h>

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

struct CpuRecord {
    std::string name;
    std::string description;
    std::string manufacturer;
    std::string device_id;
    std::string model;
    std::string serial;
    std::int32_t architecture = 0;
    std::int32_t processor_type = 0;
    std::int32_t address_width = 0;
    std::int32_t data_width = 0;
    std::int32_t cores = 0;
    std::int32_t threads = 0;
    std::int32_t current_clock = 0;
    std::int32_t max_clock = 0;
    std::int32_t l2_cache = 0;
    std::int32_t l3_cache = 0;
    std::int32_t voltage = 0;
    std::int32_t revision = 0;
    std::int32_t status = 1;
};

std::wstring ReadCpuValue(HKEY root, const std::wstring &subkey, const wchar_t *name, DWORD *dword_out) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(root, subkey.c_str(), 0, KEY_READ, &key) != ERROR_SUCCESS) {
        return {};
    }
    DWORD type = 0;
    DWORD size = 0;
    std::wstring result;
    if (dword_out != nullptr) {
        DWORD value = 0;
        DWORD count = sizeof(value);
        if (::RegQueryValueExW(key, name, nullptr, &type,
                               reinterpret_cast<LPBYTE>(&value), &count) == ERROR_SUCCESS &&
            type == REG_DWORD) {
            *dword_out = value;
        }
    } else if (::RegQueryValueExW(key, name, nullptr, &type, nullptr, &size) == ERROR_SUCCESS &&
               (type == REG_SZ || type == REG_EXPAND_SZ) && size >= sizeof(wchar_t)) {
        result.assign(size / sizeof(wchar_t), L'\0');
        ::RegQueryValueExW(key, name, nullptr, &type,
                           reinterpret_cast<LPBYTE>(result.data()), &size);
        while (!result.empty() && result.back() == L'\0') {
            result.pop_back();
        }
    }
    ::RegCloseKey(key);
    return result;
}

void ReadCacheSizes(CpuRecord &record) {
    DWORD size = 0;
    ::GetLogicalProcessorInformationEx(RelationCache, nullptr, &size);
    if (size == 0) {
        return;
    }
    std::vector<std::uint8_t> buffer(size);
    auto *info = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buffer.data());
    if (!::GetLogicalProcessorInformationEx(RelationCache, info, &size)) {
        return;
    }
    auto *current = info;
    std::size_t offset = 0;
    while (offset < size) {
        current = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buffer.data() + offset);
        if (current->Relationship == RelationCache) {
            if (current->Cache.Level == 2) {
                record.l2_cache = static_cast<std::int32_t>(current->Cache.CacheSize / 1024);
            } else if (current->Cache.Level == 3) {
                record.l3_cache = static_cast<std::int32_t>(current->Cache.CacheSize / 1024);
            }
        }
        if (current->Size == 0) {
            break;
        }
        offset += current->Size;
    }
}

std::vector<CpuRecord> ReadCpuRecords() {
    std::vector<CpuRecord> records;
    HKEY root = nullptr;
    if (::RegOpenKeyExW(HKEY_LOCAL_MACHINE,
                        L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor",
                        0, KEY_READ, &root) != ERROR_SUCCESS) {
        return records;
    }
    wchar_t name[256]{};
    DWORD index = 0;
    DWORD name_size = static_cast<DWORD>(std::size(name));
    while (::RegEnumKeyExW(root, index++, name, &name_size, nullptr, nullptr, nullptr, nullptr) == ERROR_SUCCESS) {
        const std::wstring subkey = std::wstring(L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\") + name;
        CpuRecord record;
        record.name = ext_support_1::Utf8(ReadCpuValue(HKEY_LOCAL_MACHINE, subkey, L"ProcessorNameString", nullptr));
        record.description = ext_support_1::Utf8(ReadCpuValue(HKEY_LOCAL_MACHINE, subkey, L"Identifier", nullptr));
        record.manufacturer = ext_support_1::Utf8(ReadCpuValue(HKEY_LOCAL_MACHINE, subkey, L"VendorIdentifier", nullptr));
        record.device_id = ext_support_1::Utf8(name);
        DWORD mhz = 0;
        ReadCpuValue(HKEY_LOCAL_MACHINE, subkey, L"~MHz", &mhz);
        record.current_clock = static_cast<std::int32_t>(mhz);
        record.max_clock = static_cast<std::int32_t>(mhz);
        DWORD feature = 0;
        ReadCpuValue(HKEY_LOCAL_MACHINE, subkey, L"FeatureSet", &feature);
        record.revision = static_cast<std::int32_t>(feature);
        records.push_back(record);
        name_size = static_cast<DWORD>(std::size(name));
    }
    ::RegCloseKey(root);
    if (records.empty()) {
        records.emplace_back();
    }
    SYSTEM_INFO info{};
    ::GetNativeSystemInfo(&info);
    int registers[4]{};
    __cpuid(registers, 1);
    const std::int32_t family = ((registers[0] >> 8) & 0xF) + ((registers[0] >> 20) & 0xFF);
    const std::int32_t model = ((registers[0] >> 4) & 0xF) + ((registers[0] >> 16) & 0xF) * 16;
    DWORD core_count = 0;
    DWORD size = 0;
    ::GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &size);
    if (size > 0) {
        std::vector<std::uint8_t> buffer(size);
        auto *data = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buffer.data());
        if (::GetLogicalProcessorInformationEx(RelationProcessorCore, data, &size)) {
            std::size_t offset = 0;
            while (offset < size) {
                auto *current = reinterpret_cast<PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX>(buffer.data() + offset);
                if (current->Relationship == RelationProcessorCore) {
                    ++core_count;
                }
                if (current->Size == 0) {
                    break;
                }
                offset += current->Size;
            }
        }
    }
    const DWORD logical = ::GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
    CpuRecord shared;
    shared.architecture = info.wProcessorArchitecture;
    shared.processor_type = info.dwProcessorType;
    shared.address_width = sizeof(void *) * 8;
    shared.data_width = sizeof(void *) * 8;
    shared.cores = static_cast<std::int32_t>(core_count == 0 ? 1 : core_count);
    shared.threads = static_cast<std::int32_t>(logical == 0 ? 1 : logical);
    shared.model = std::to_string(model);
    shared.revision = registers[0] & 0xF;
    shared.status = 1;
    ReadCacheSizes(shared);
    for (auto &record : records) {
        record.architecture = shared.architecture;
        record.processor_type = shared.processor_type;
        record.address_width = shared.address_width;
        record.data_width = shared.data_width;
        record.cores = shared.cores;
        record.threads = shared.threads;
        record.l2_cache = shared.l2_cache;
        record.l3_cache = shared.l3_cache;
        if (record.model.empty()) {
            record.model = shared.model;
        }
        if (record.revision == 0) {
            record.revision = shared.revision + family * 16;
        }
    }
    return records;
}

const CpuRecord &RecordAt(std::int32_t index) {
    static const std::vector<CpuRecord> records = ReadCpuRecords();
    if (index < 0 || static_cast<std::size_t>(index) >= records.size()) {
        return records.front();
    }
    return records[static_cast<std::size_t>(index)];
}

std::int32_t CpuUsage() {
    FILETIME idle1{}, kernel1{}, user1{};
    FILETIME idle2{}, kernel2{}, user2{};
    if (!::GetSystemTimes(&idle1, &kernel1, &user1)) {
        return 0;
    }
    ::Sleep(50);
    if (!::GetSystemTimes(&idle2, &kernel2, &user2)) {
        return 0;
    }
    const auto to_int = [](const FILETIME &value) {
        ULARGE_INTEGER large{{value.dwLowDateTime, value.dwHighDateTime}};
        return static_cast<std::int64_t>(large.QuadPart);
    };
    const std::int64_t idle = to_int(idle2) - to_int(idle1);
    const std::int64_t total = (to_int(kernel2) + to_int(user2)) -
                               (to_int(kernel1) + to_int(user1));
    if (total <= 0) {
        return 0;
    }
    return static_cast<std::int32_t>((total - idle) * 100 / total);
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1CpuInfoHandle ExtSupport1CpuInfoCreate() {
    return Table().Create();
}

bool ExtSupport1CpuInfoRelease(ExtSupport1CpuInfoHandle self) {
    return Table().Release(self);
}

// @class 类_CPU信息
// @method 取处理器类型
std::int32_t ExtSupport1CpuInfoM01(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).processor_type;
}

// @class 类_CPU信息
// @method 取当前电压
std::int32_t ExtSupport1CpuInfoM02(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).voltage;
}

// @class 类_CPU信息
// @method 取当前时钟速度
std::int32_t ExtSupport1CpuInfoM03(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).current_clock;
}

// @class 类_CPU信息
// @method 取地址宽度
std::int32_t ExtSupport1CpuInfoM04(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).address_width;
}

// @class 类_CPU信息
// @method 取二级缓存
std::int32_t ExtSupport1CpuInfoM05(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).l2_cache;
}

// @class 类_CPU信息
// @method 取核心数
std::int32_t ExtSupport1CpuInfoM06(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).cores;
}

// @class 类_CPU信息
// @method 取架构
std::int32_t ExtSupport1CpuInfoM07(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).architecture;
}

// @class 类_CPU信息
// @method 取描述
std::string ExtSupport1CpuInfoM08(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).description;
}

// @class 类_CPU信息
// @method 取名称
std::string ExtSupport1CpuInfoM09(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).name;
}

// @class 类_CPU信息
// @method 取三级缓存
std::int32_t ExtSupport1CpuInfoM10(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).l3_cache;
}

// @class 类_CPU信息
// @method 取设备编号
std::string ExtSupport1CpuInfoM11(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).device_id;
}

// @class 类_CPU信息
// @method 取数据宽度
std::int32_t ExtSupport1CpuInfoM12(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).data_width;
}

// @class 类_CPU信息
// @method 取线程数
std::int32_t ExtSupport1CpuInfoM13(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).threads;
}

// @class 类_CPU信息
// @method 取型号
std::string ExtSupport1CpuInfoM14(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).model;
}

// @class 类_CPU信息
// @method 取修订号
std::int32_t ExtSupport1CpuInfoM15(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).revision;
}

// @class 类_CPU信息
// @method 取序列号
std::string ExtSupport1CpuInfoM16(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).serial;
}

// @class 类_CPU信息
// @method 取占用率
std::int32_t ExtSupport1CpuInfoM17(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return CpuUsage();
}

// @class 类_CPU信息
// @method 取制造商
std::string ExtSupport1CpuInfoM18(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).manufacturer;
}

// @class 类_CPU信息
// @method 取状态
std::int32_t ExtSupport1CpuInfoM19(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).status;
}

// @class 类_CPU信息
// @method 最大时钟速度
std::int32_t ExtSupport1CpuInfoM20(ExtSupport1CpuInfoHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return RecordAt(p1).max_clock;
}
