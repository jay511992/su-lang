#include "su_win32_window.h"
#include <algorithm>
#include <richedit.h>

namespace su::win32 {

std::wstring wide(const char* input) {
    int size = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, input, -1, nullptr, 0);
    if (!size) return {};
    std::wstring value(size, 0);
    MultiByteToWideChar(CP_UTF8, 0, input, -1, value.data(), size);
    value.pop_back();
    return value;
}

}
namespace {
using namespace su::win32;
std::unordered_map<std::string, HWND> windows;

LRESULT CALLBACK window_proc(HWND window, UINT msg, WPARAM wp, LPARAM lp) {
    auto* app = Win32Application::instance_ptr();
    if (app) {
        if (window == app->main_window() && dispatch_window_event(window, msg, wp, lp)) return 0;
        LRESULT result = 0;
        if (app->events().dispatch(window, msg, wp, lp, &result)) return result;
        if (msg == WM_DESTROY && window == app->main_window()) {
            app->events().begin_suppress_events();
            clear_properties();
            clear_pages();
            stop_services(window);
            windows.clear();
            app->events().window_destroyed(window);
        }
    }
    return DefWindowProcW(window, msg, wp, lp);
}
}

namespace su::win32 {
HWND named_window(const char* name) { return windows.at(name); }

void bind_named_page(const char* name, const char* parent, int page, bool visible) {
    bind_page(windows.at(name), windows.at(parent), page, visible);
}

void configure_control(HWND child, const char* factory, bool checked, bool read_only, int limit,
                       const std::vector<std::string>& items, int index) {
    const std::string kind(factory);
    if (kind == "edit" || kind == "rich_edit") {
        SendMessageW(child, EM_SETREADONLY, read_only, 0);
        SendMessageW(child, EM_SETLIMITTEXT, limit, 0);
    } else if (kind == "tree" || kind == "tabs" || kind == "listview") {
        auto values = items;
        control_items(child, values, index, true);
    } else if (kind == "checkbox" || kind == "radiobutton") {
        SendMessageW(child, BM_SETCHECK, checked ? BST_CHECKED : BST_UNCHECKED, 0);
    } else if (kind == "combobox" || kind == "listbox") {
        const bool combo = kind == "combobox";
        std::wstring previous;
        if (combo && index < 0) {
            previous.resize(GetWindowTextLengthW(child) + 1);
            GetWindowTextW(child, previous.data(), int(previous.size()));
        }
        SendMessageW(child, combo ? CB_RESETCONTENT : LB_RESETCONTENT, 0, 0);
        for (const auto& value : items)
            SendMessageW(child, combo ? CB_ADDSTRING : LB_ADDSTRING, 0,
                         reinterpret_cast<LPARAM>(wide(value.c_str()).c_str()));
        if (!previous.empty()) SetWindowTextW(child, previous.c_str());
        if (index >= 0) SendMessageW(child, combo ? CB_SETCURSEL : LB_SETCURSEL, index, 0);
    }
}

HWND create_main_window(const char* name, const char* title, int width, int height) {
    auto& app = *Win32Application::instance_ptr();
    WNDCLASSW wc{};
    wc.hInstance = app.instance();
    wc.lpszClassName = L"SuLangNativeWindow";
    wc.lpfnWndProc = window_proc;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = GetSysColorBrush(COLOR_BTNFACE);
    if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return nullptr;
    RECT area{0, 0, width, height};
    AdjustWindowRect(&area, WS_OVERLAPPEDWINDOW, FALSE);
    HWND window = CreateWindowExW(0, wc.lpszClassName, wide(title).c_str(), WS_OVERLAPPEDWINDOW,
        CW_USEDEFAULT, CW_USEDEFAULT, area.right-area.left, area.bottom-area.top,
        nullptr, nullptr, app.instance(), nullptr);
    if (window) {
        app.set_main_window(window);
        windows.emplace(name, window);
    }
    return window;
}

HWND add_control(const char* factory, const char* name, const char* text, RECT bounds,
                 bool visible, bool disabled, const ControlStyle& style, EventSinkCallback sink) {
    auto& app = *Win32Application::instance_ptr();
    auto& registry = app.registry();
    ComponentHandle handle{};
    HWND child{};
    if (registry.create_component(factory, app.main_window(), registry.next_component_id(),
                                  &handle, &child, style) != ErrorCode::kOk) return nullptr;
    if (registry.set_bounds(handle, bounds) != ErrorCode::kOk) return nullptr;
    std::string label(text);
    if (!strcmp(factory, "hyperlink")) control_text(child, label, true);
    else if (strcmp(factory, "picture") && strcmp(factory, "listbox") && *text && !SetWindowTextW(child, wide(text).c_str())) return nullptr;
    if (!visible) ShowWindow(child, SW_HIDE);
    if (disabled) EnableWindow(child, FALSE);
    if (!windows.emplace(name, child).second) return nullptr;
    registry.set_event_sink(handle, std::move(sink));
    return child;
}
}

namespace sulang::component_bridge {
static std::pair<int, int> selection(HWND h) {
    DWORD start{}, end{};
    SendMessageW(h, EM_GETSEL, WPARAM(&start), LPARAM(&end));
    return {int(start), int(end)};
}

static bool dialog_key(const std::string& key) {
    return key == "file_name" || key == "title" || key == "filter" ||
           key == "initial_directory" || key == "default_extension";
}

void set_text(const char* name, const char* text) {
    auto& events = su::win32::Win32Application::instance_ptr()->events();
    auto value = wide(text);
    events.begin_suppress_events();
    std::string label(text);
    if (!control_text(windows.at(name), label, true)) SetWindowTextW(windows.at(name), value.c_str());
    events.end_suppress_events();
}

std::string get_text(const char* name) {
    HWND window = windows.at(name);
    std::string label;
    if (control_text(window, label, false)) return label;
    std::wstring text(GetWindowTextLengthW(window) + 1, 0);
    int length = GetWindowTextW(window, text.data(), static_cast<int>(text.size()));
    int size = WideCharToMultiByte(CP_UTF8, 0, text.data(), length, nullptr, 0, nullptr, nullptr);
    std::string value(size, 0);
    if (size) WideCharToMultiByte(CP_UTF8, 0, text.data(), length, value.data(), size, nullptr, nullptr);
    return value;
}

void set_visible(const char* name, bool value) {
    HWND h = windows.at(name);
    if (!page_visibility(h, value)) ShowWindow(h, value ? SW_SHOW : SW_HIDE);
    refresh_pages(h);
}

std::string get_property_text(const char* name, const char* prop) {
    if (dialog_key(prop)) return dialog_field(name, prop);
    auto h = windows.at(name);
    auto& state = properties(h);
    if (!strcmp(prop, "tag")) return state.tag;
    if (!strcmp(prop, "url")) return state.url;
    if (!strcmp(prop, "image")) return state.image;
    if (!strcmp(prop, "font_family")) return state.family;
    if (!strcmp(prop, "selected_text")) {
        auto [first, last] = selection(h);
        if (first == last) return {};
        std::wstring buffer(GetWindowTextLengthW(h) + 2, 0);
        if (state.kind == "rich_edit") {
            buffer.resize(size_t(last - first) * 2 + 2);
            SendMessageW(h, EM_GETSELTEXT, 0, LPARAM(buffer.data()));
            return utf8(buffer.c_str());
        }
        GetWindowTextW(h, buffer.data(), int(buffer.size()));
        return utf8(buffer.substr(first, last - first));
    }
    std::string text;
    control_text(windows.at(name), text, false);
    return text;
}

void set_property_text(const char* name, const char* prop, const std::string& value) {
    if (dialog_key(prop)) { dialog_field(name, prop) = value; return; }
    auto h = windows.at(name);
    auto& state = properties(h);
    if (!strcmp(prop, "tag")) state.tag = value;
    else if (!strcmp(prop, "url")) state.url = value;
    else if (!strcmp(prop, "font_family")) {
        state.family = value;
        state.apply_font(h);
    } else if (!strcmp(prop, "selected_text")) {
        SuppressNotifications guard;
        SendMessageW(h, EM_REPLACESEL, TRUE, LPARAM(wide(value.c_str()).c_str()));
    } else {
        if (!strcmp(prop, "image")) state.image = value;
        set_text(name, value.c_str());
    }
}
void set_enabled(const char* name, bool value) { EnableWindow(windows.at(name), value); }
bool get_visible(const char* name) { return (GetWindowLongW(windows.at(name), GWL_STYLE) & WS_VISIBLE) != 0; }
bool get_enabled(const char* name) { return IsWindowEnabled(windows.at(name)); }

bool get_property_bool(const char* name, const char* prop) {
    HWND window = windows.at(name);
    if (!strcmp(prop, "tab_stop")) return GetWindowLongW(window, GWL_STYLE) & WS_TABSTOP;
    if (!strcmp(prop, "font_bold")) return properties(window).bold;
    if (!strcmp(prop, "font_italic")) return properties(window).italic;
    if (!strcmp(prop, "disabled")) return !IsWindowEnabled(window);
    if (!strcmp(prop, "checked")) return SendMessageW(window, BM_GETCHECK, 0, 0) == BST_CHECKED;
    if (!strcmp(prop, "focused")) return GetFocus() == window;
    return (GetWindowLongW(window, GWL_STYLE) & ES_READONLY) != 0;
}

void set_property_bool(const char* name, const char* prop, bool value) {
    HWND window = windows.at(name);
    if (!strcmp(prop, "tab_stop")) {
        auto style = GetWindowLongW(window, GWL_STYLE);
        SetWindowLongW(window, GWL_STYLE, value ? style | WS_TABSTOP : style & ~WS_TABSTOP);
    } else if (!strcmp(prop, "font_bold") || !strcmp(prop, "font_italic")) {
        auto& state = properties(window);
        (!strcmp(prop, "font_bold") ? state.bold : state.italic) = value;
        state.apply_font(window);
    } else if (!strcmp(prop, "disabled")) EnableWindow(window, !value);
    else if (!strcmp(prop, "checked")) SendMessageW(window, BM_SETCHECK, value ? BST_CHECKED : BST_UNCHECKED, 0);
    else if (!strcmp(prop, "focused")) SetFocus(value ? window : GetParent(window));
    else if (!strcmp(prop, "read_only")) SendMessageW(window, EM_SETREADONLY, value, 0);
}

static bool combo_box(HWND window) {
    wchar_t type[32]{};
    GetClassNameW(window, type, 32);
    return !lstrcmpiW(type, L"COMBOBOX");
}

void set_property_strings(const char* name, const std::vector<std::string>& items) {
    HWND window = windows.at(name);
    auto values = items;
    auto& events = Win32Application::instance_ptr()->events();
    events.begin_suppress_events();
    bool handled = control_items(window, values, -1, true);
    events.end_suppress_events();
    if (handled) return;
    su::win32::configure_control(window, combo_box(window) ? "combobox" : "listbox", false, false, 0, items, -1);
}

std::vector<std::string> get_property_strings(const char* name) {
    HWND window = windows.at(name);
    std::vector<std::string> extended;
    if (control_items(window, extended, -1, false)) return extended;
    const bool combo = combo_box(window);
    const int count = int(SendMessageW(window, combo ? CB_GETCOUNT : LB_GETCOUNT, 0, 0));
    std::vector<std::string> values;
    for (int i = 0; i < count; ++i) {
        int length = int(SendMessageW(window, combo ? CB_GETLBTEXTLEN : LB_GETTEXTLEN, i, 0));
        if (length < 0) break;
        std::wstring text(length + 1, 0);
        SendMessageW(window, combo ? CB_GETLBTEXT : LB_GETTEXT, i, reinterpret_cast<LPARAM>(text.data()));
        int size = WideCharToMultiByte(CP_UTF8, 0, text.data(), -1, nullptr, 0, nullptr, nullptr);
        std::string value(size, 0);
        if (size) {
            WideCharToMultiByte(CP_UTF8, 0, text.data(), -1, value.data(), size, nullptr, nullptr);
            value.pop_back();
        }
        values.push_back(std::move(value));
    }
    return values;
}

static RECT bounds(HWND window) {
    RECT rect{};
    GetWindowRect(window, &rect);
    MapWindowPoints(nullptr, GetParent(window), reinterpret_cast<POINT*>(&rect), 2);
    return rect;
}

int get_range_value(const char* name, const char* prop) {
    if (!strcmp(prop, "interval")) return timer_interval(name);
    int number{};
    if (control_integer(windows.at(name), prop, number, false)) return number;
    HWND window = windows.at(name);
    if (!strcmp(prop, "font_size")) return properties(window).size;
    if (!strcmp(prop, "tab_order")) return properties(window).order;
    if (!strcmp(prop, "selection_start")) return selection(window).first;
    if (!strcmp(prop, "selection_length")) {
        auto [first, last] = selection(window);
        return last - first;
    }
    if (!strcmp(prop, "current_index") && !combo_box(window) &&
        (GetWindowLongW(window, GWL_STYLE) & LBS_EXTENDEDSEL)) return -1;
    if (!strcmp(prop, "current_index"))
        return int(SendMessageW(window, combo_box(window) ? CB_GETCURSEL : LB_GETCURSEL, 0, 0));
    if (!strcmp(prop, "max_length")) return int(SendMessageW(window, EM_GETLIMITTEXT, 0, 0));
    RECT rect = bounds(window);
    if (!strcmp(prop, "left")) return rect.left;
    if (!strcmp(prop, "top")) return rect.top;
    if (!strcmp(prop, "width")) return rect.right - rect.left;
    return rect.bottom - rect.top;
}

void set_range_value(const char* name, const char* prop, int value) {
    if (!strcmp(prop, "interval")) { timer_interval(name, value); return; }
    auto& events = Win32Application::instance_ptr()->events();
    events.begin_suppress_events();
    bool handled = control_integer(windows.at(name), prop, value, true);
    events.end_suppress_events();
    if (handled) return;
    HWND window = windows.at(name);
    if (!strcmp(prop, "font_size")) {
        auto& state = properties(window);
        state.size = std::clamp(value, 1, 1638);
        state.apply_font(window);
    } else if (!strcmp(prop, "tab_order")) properties(window).order = (std::max)(0, value);
    else if (!strcmp(prop, "selection_start")) {
        int start = value < 0 ? GetWindowTextLengthW(window) : value;
        SendMessageW(window, EM_SETSEL, start, start);
    } else if (!strcmp(prop, "selection_length")) {
        auto first = selection(window).first;
        SendMessageW(window, EM_SETSEL, value < 0 ? 0 : first, value < 0 ? -1 : first + LPARAM(value));
    } else if (!strcmp(prop, "current_index")) {
        SendMessageW(window, combo_box(window) ? CB_SETCURSEL : LB_SETCURSEL, value, 0);
    } else if (!strcmp(prop, "max_length")) {
        SendMessageW(window, EM_SETLIMITTEXT, value, 0);
    } else {
        RECT rect = bounds(window);
        MoveWindow(window, !strcmp(prop, "left") ? value : rect.left, !strcmp(prop, "top") ? value : rect.top,
                   !strcmp(prop, "width") ? value : rect.right - rect.left,
                   !strcmp(prop, "height") ? value : rect.bottom - rect.top, TRUE);
    }
}
}
