#include "su_win32_interfaces.h"
#include <algorithm>


namespace su::win32 {
namespace {
std::unordered_map<HWND, ControlProperties> records;
std::vector<HWND> creation_order;
}

std::string utf8(const std::wstring& text) {
    int size = WideCharToMultiByte(CP_UTF8, 0, text.data(), int(text.size()), nullptr, 0, nullptr, nullptr);
    std::string result(size, 0);
    if (size) WideCharToMultiByte(CP_UTF8, 0, text.data(), int(text.size()), result.data(), size, nullptr, nullptr);
    return result;
}

void ControlProperties::apply_font(HWND child) {
    auto& resources = Win32Application::instance_ptr()->resources();
    auto next = resources.create_font(size, family, bold, italic);
    if (!next) return;
    SendMessageW(child, WM_SETFONT, WPARAM(next), TRUE);
    resources.release_font(font);
    font = next;
}

ControlProperties& properties(HWND child) { return records.at(child); }

void configure_properties(HWND child, const char* kind, const char* tag, const char* url,
                          const char* image, int order, bool stop, const char* family, int size, bool bold, bool italic, const std::string& pointer) {
    creation_order.push_back(child);
    auto& state = records[child];
    state = {kind, tag, url, image, family, size, order, bold, italic};
    state.cursor = std::make_unique<ComponentCursor>();
    state.cursor->assign_base64(wide(pointer.c_str()));
    state.apply_font(child);
    auto style = GetWindowLongW(child, GWL_STYLE);
    if (bool(style & WS_TABSTOP) != stop)
        SetWindowLongW(child, GWL_STYLE, stop ? style | WS_TABSTOP : style & ~WS_TABSTOP);
    observe_input(child);
}

bool apply_cursor(HWND h) {
    auto it = records.find(h);
    return it != records.end() && it->second.cursor && it->second.cursor->apply();
}

void clear_properties() {
    auto& resources = Win32Application::instance_ptr()->resources();
    for (auto& [child, state] : records) {
        if (IsWindow(child)) SendMessageW(child, WM_SETFONT, WPARAM(resources.default_font()), FALSE);
        resources.release_font(state.font);
    }
    records.clear();
    creation_order.clear();
}

// 焦点顺序独立于绘制层级，组合框的编辑子窗口按外层控件处理。
bool navigate_tab(const MSG& msg) {
    if (msg.message != WM_KEYDOWN || msg.wParam != VK_TAB || (GetKeyState(VK_CONTROL) & 0x8000)) return false;
    auto active = GetFocus();
    while (active && !records.contains(active)) active = GetParent(active);
    if (!active && GetFocus() != Win32Application::instance_ptr()->main_window()) return false;
    std::vector<HWND> targets;
    for (auto h : creation_order) {
        if (IsWindowVisible(h) && IsWindowEnabled(h) && (GetWindowLongW(h, GWL_STYLE) & WS_TABSTOP))
            targets.push_back(h);
    }
    if (targets.empty()) return false;
    std::stable_sort(targets.begin(), targets.end(), [](HWND a, HWND b) {
        return properties(a).order < properties(b).order;
    });
    auto current = std::find(targets.begin(), targets.end(), active);
    if (GetKeyState(VK_SHIFT) & 0x8000) {
        if (current == targets.begin()) current = targets.end();
        --current;
    } else if (current == targets.end() || ++current == targets.end()) current = targets.begin();
    SetFocus(*current);
    return true;
}
}


namespace sulang::component_bridge {
std::vector<std::uint8_t> get_mouse_pointer(const char* name) {
    return su::win32::properties(su::win32::named_window(name)).cursor->bytes();
}

void set_mouse_pointer(const char* name, const std::vector<std::uint8_t>& value) {
    su::win32::properties(su::win32::named_window(name)).cursor->assign(value);
}
}
