#include "ext_support_1_class_tray.h"

#include "ext_support_1_class_internal.h"

#include <shellapi.h>
#include <cwchar>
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

struct IconEntry {
    std::int32_t id = 0;
    std::wstring title;
    std::wstring tip;
    bool visible = true;
    bool enabled = true;
    HICON icon = nullptr;
};

struct State {
    HWND window = nullptr;
    std::intptr_t event = 0;
    std::vector<IconEntry> icons;
    std::int32_t next_id = 1000;
};

HICON IconFromBytes(const std::vector<std::uint8_t> &bytes) {
    HICON fallback = ::LoadIconW(nullptr, MAKEINTRESOURCEW(32512));
    if (bytes.empty()) {
        return fallback;
    }
    const int offset = ::LookupIconIdFromDirectoryEx(
        reinterpret_cast<PBYTE>(const_cast<std::uint8_t *>(bytes.data())), TRUE, 0, 0, LR_DEFAULTCOLOR);
    if (offset < 0 || static_cast<std::size_t>(offset) >= bytes.size()) {
        return fallback;
    }
    HICON icon = ::CreateIconFromResourceEx(
        reinterpret_cast<PBYTE>(const_cast<std::uint8_t *>(bytes.data())) + offset,
        static_cast<DWORD>(bytes.size() - offset), TRUE, 0x00030000, 0, 0, LR_DEFAULTCOLOR);
    return icon != nullptr ? icon : fallback;
}

NOTIFYICONDATAW MakeData(const State &state, const IconEntry &entry) {
    NOTIFYICONDATAW data{};
    data.cbSize = sizeof(data);
    data.hWnd = state.window != nullptr ? state.window : ::GetDesktopWindow();
    data.uID = static_cast<UINT>(entry.id);
    data.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    data.uCallbackMessage = WM_APP + 100;
    data.hIcon = entry.icon;
    const std::wstring tip = entry.tip.empty() ? entry.title : entry.tip;
    const std::size_t length = std::min(tip.size(), static_cast<std::size_t>(std::size(data.szTip) - 1));
    for (std::size_t index = 0; index < length; ++index) {
        data.szTip[index] = tip[index];
    }
    return data;
}

IconEntry *FindIcon(State &state, std::int32_t index) {
    if (index < 0 || static_cast<std::size_t>(index) >= state.icons.size()) {
        return nullptr;
    }
    return &state.icons[static_cast<std::size_t>(index)];
}

bool Notify(const State &state, const IconEntry &entry, DWORD action) {
    NOTIFYICONDATAW data = MakeData(state, entry);
    return ::Shell_NotifyIconW(action, &data) != FALSE;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1TrayHandle ExtSupport1TrayCreate() {
    return Table().Create();
}

bool ExtSupport1TrayRelease(ExtSupport1TrayHandle self) {
    auto state = Table().Get(self);
    if (state) {
        for (const auto &entry : state->icons) {
            if (entry.visible) {
                Notify(*state, entry, NIM_DELETE);
            }
        }
        state->icons.clear();
    }
    return Table().Release(self);
}

// @class 类_托盘
// @method 创建
bool ExtSupport1TrayM01(ExtSupport1TrayHandle self, std::int32_t p1, const std::vector<std::uint8_t> & p2, const std::string & p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    state->window = reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1));
    IconEntry entry;
    entry.id = state->next_id++;
    entry.title = ext_support_1::Wide(p3);
    entry.icon = IconFromBytes(p2);
    if (!Notify(*state, entry, NIM_ADD)) {
        return false;
    }
    state->icons.push_back(entry);
    return true;
}

// @class 类_托盘
// @method 挂接事件
void ExtSupport1TrayM02(ExtSupport1TrayHandle self, std::intptr_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (state) {
        state->event = p1;
    }
}

// @class 类_托盘
// @method 禁用图标
bool ExtSupport1TrayM03(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    IconEntry *entry = FindIcon(*state, p1);
    if (entry == nullptr || !entry->enabled) {
        return false;
    }
    entry->enabled = false;
    if (entry->visible) {
        entry->visible = false;
        return Notify(*state, *entry, NIM_DELETE);
    }
    return true;
}

// @class 类_托盘
// @method 启用图标
bool ExtSupport1TrayM04(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    IconEntry *entry = FindIcon(*state, p1);
    if (entry == nullptr || entry->enabled) {
        return false;
    }
    entry->enabled = true;
    entry->visible = true;
    return Notify(*state, *entry, NIM_ADD);
}

// @class 类_托盘
// @method 气泡提示
bool ExtSupport1TrayM05(ExtSupport1TrayHandle self, const std::string & p1, const std::string & p2, std::int32_t p3, std::int32_t p4) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    (void)p4;
    auto state = Table().Get(self);
    if (!state || state->icons.empty()) {
        return false;
    }
    NOTIFYICONDATAW data = MakeData(*state, state->icons.front());
    data.uFlags |= NIF_INFO;
    data.dwInfoFlags = static_cast<DWORD>(p3);
    data.uTimeout = static_cast<UINT>(p4);
    const std::wstring title = ext_support_1::Wide(p1);
    const std::wstring text = ext_support_1::Wide(p2);
    for (std::size_t index = 0; index + 1 < std::size(data.szInfoTitle) && index < title.size(); ++index) {
        data.szInfoTitle[index] = title[index];
    }
    for (std::size_t index = 0; index + 1 < std::size(data.szInfo) && index < text.size(); ++index) {
        data.szInfo[index] = text[index];
    }
    return ::Shell_NotifyIconW(NIM_MODIFY, &data) != FALSE;
}

// @class 类_托盘
// @method 取图标ID
std::int32_t ExtSupport1TrayM06(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    const IconEntry *entry = FindIcon(*state, p1);
    return entry ? entry->id : 0;
}

// @class 类_托盘
// @method 取图标标题
std::string ExtSupport1TrayM07(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return {};
    }
    const IconEntry *entry = FindIcon(*state, p1);
    return entry ? ext_support_1::Utf8(entry->title) : std::string();
}

// @class 类_托盘
// @method 取图标数
std::int32_t ExtSupport1TrayM08(ExtSupport1TrayHandle self, bool p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return 0;
    }
    std::int32_t count = 0;
    for (const auto &entry : state->icons) {
        if (entry.visible != p1) {
            ++count;
        }
    }
    return count;
}

// @class 类_托盘
// @method 删除图标
bool ExtSupport1TrayM09(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    const auto index = static_cast<std::size_t>(p1);
    if (p1 < 0 || index >= state->icons.size()) {
        return false;
    }
    IconEntry entry = state->icons[index];
    if (entry.visible) {
        Notify(*state, entry, NIM_DELETE);
    }
    state->icons.erase(state->icons.begin() + static_cast<std::ptrdiff_t>(index));
    return true;
}

// @class 类_托盘
// @method 刷新托盘
void ExtSupport1TrayM10(ExtSupport1TrayHandle self, bool p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    for (const auto &entry : state->icons) {
        if (entry.visible == p1) {
            Notify(*state, entry, NIM_MODIFY);
        }
    }
}

// @class 类_托盘
// @method 显示图标
bool ExtSupport1TrayM11(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    IconEntry *entry = FindIcon(*state, p1);
    if (entry == nullptr || entry->visible) {
        return false;
    }
    entry->visible = true;
    return Notify(*state, *entry, NIM_ADD);
}

// @class 类_托盘
// @method 销毁
bool ExtSupport1TrayM12(ExtSupport1TrayHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    for (const auto &entry : state->icons) {
        if (entry.visible) {
            Notify(*state, entry, NIM_DELETE);
        }
    }
    state->icons.clear();
    return true;
}

// @class 类_托盘
// @method 隐藏图标
bool ExtSupport1TrayM13(ExtSupport1TrayHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    IconEntry *entry = FindIcon(*state, p1);
    if (entry == nullptr || !entry->visible) {
        return false;
    }
    entry->visible = false;
    return Notify(*state, *entry, NIM_DELETE);
}

// @class 类_托盘
// @method 置提示信息
bool ExtSupport1TrayM14(ExtSupport1TrayHandle self, const std::string & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state || state->icons.empty()) {
        return false;
    }
    state->icons.front().tip = ext_support_1::Wide(p1);
    return Notify(*state, state->icons.front(), NIM_MODIFY);
}

// @class 类_托盘
// @method 置图标数据
bool ExtSupport1TrayM15(ExtSupport1TrayHandle self, const std::vector<std::uint8_t> & p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state || state->icons.empty()) {
        return false;
    }
    state->icons.front().icon = IconFromBytes(p1);
    return Notify(*state, state->icons.front(), NIM_MODIFY);
}
