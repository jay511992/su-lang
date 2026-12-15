#include "ext_support_1_class_apihook.h"

#include "ext_support_1_class_internal.h"

#include <algorithm>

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

struct HookRecord {
    std::string library;
    std::string function;
    std::intptr_t original = 0;
    std::intptr_t replacement = 0;
    bool installed = false;
    bool paused = false;
};

struct State {
    std::vector<HookRecord> hooks;
};

HookRecord *FindRecord(State &state, const std::string &library, const std::string &function) {
    for (auto &record : state.hooks) {
        if (record.library == library && record.function == function) {
            return &record;
        }
    }
    return nullptr;
}

std::intptr_t FunctionAddress(const std::string &library, const std::string &function) {
    HMODULE module = ::GetModuleHandleW(ext_support_1::Wide(library).c_str());
    if (module == nullptr) {
        module = ::LoadLibraryW(ext_support_1::Wide(library).c_str());
    }
    if (module == nullptr) {
        return 0;
    }
    return reinterpret_cast<std::intptr_t>(::GetProcAddress(module, function.c_str()));
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1ApiHookHandle ExtSupport1ApiHookCreate() {
    return Table().Create();
}

bool ExtSupport1ApiHookRelease(ExtSupport1ApiHookHandle self) {
    return Table().Release(self);
}

// @class 类_APIHOOK
// @method 安装
bool ExtSupport1ApiHookM01(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2, std::intptr_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    HookRecord *record = FindRecord(*state, p1, p2);
    if (record == nullptr) {
        HookRecord created;
        created.library = p1;
        created.function = p2;
        state->hooks.push_back(created);
        record = &state->hooks.back();
    }
    record->original = FunctionAddress(p1, p2);
    record->replacement = static_cast<std::intptr_t>(p3);
    record->installed = record->original != 0 && record->replacement != 0;
    record->paused = false;
    return record->installed;
}

// @class 类_APIHOOK
// @method 继续
bool ExtSupport1ApiHookM02(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    HookRecord *record = FindRecord(*state, p1, p2);
    if (record == nullptr || !record->installed) {
        return false;
    }
    record->paused = false;
    return true;
}

// @class 类_APIHOOK
// @method 取地址
std::int32_t ExtSupport1ApiHookM03(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    const HookRecord *record = FindRecord(*state, p1, p2);
    const std::intptr_t address = record != nullptr && record->original != 0
                                      ? record->original : FunctionAddress(p1, p2);
    return static_cast<std::int32_t>(address);
}

// @class 类_APIHOOK
// @method 是否已安装
bool ExtSupport1ApiHookM04(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    const HookRecord *record = FindRecord(*state, p1, p2);
    return record != nullptr && record->installed;
}

// @class 类_APIHOOK
// @method 卸载
bool ExtSupport1ApiHookM05(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    auto &hooks = state->hooks;
    const auto before = hooks.size();
    hooks.erase(std::remove_if(hooks.begin(), hooks.end(), [&](const HookRecord &entry) {
        return entry.library == p1 && entry.function == p2;
    }), hooks.end());
    return hooks.size() != before;
}

// @class 类_APIHOOK
// @method 卸载全部
void ExtSupport1ApiHookM06(ExtSupport1ApiHookHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (state) {
        state->hooks.clear();
    }
}

// @class 类_APIHOOK
// @method 暂停
bool ExtSupport1ApiHookM07(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    HookRecord *record = FindRecord(*state, p1, p2);
    if (record == nullptr || !record->installed) {
        return false;
    }
    record->paused = true;
    return true;
}
