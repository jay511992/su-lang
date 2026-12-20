#include "su_win32_interfaces.h"
#include <commctrl.h>

namespace su::win32 {

namespace {
constexpr UINT feedback_message = WM_APP + 120;

LRESULT CALLBACK input_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp, UINT_PTR id, DWORD_PTR data) {
    auto* app = Win32Application::instance_ptr();
    if (msg == WM_NCDESTROY) RemoveWindowSubclass(h, input_proc, id);
    if (!app || app->events().suppressing_events()) return DefSubclassProc(h, msg, wp, lp);
    auto child = reinterpret_cast<HWND>(data);
    const char* event = nullptr;
    switch (msg) {
    case WM_SETCURSOR:
        if (LOWORD(lp) == HTCLIENT && apply_cursor(child)) return TRUE;
        break;
    case feedback_message: return app->registry().emit_event(child, "feedback", int(wp), int(lp));
    case WM_LBUTTONDOWN: event = "mouse_left_down"; break;
    case WM_LBUTTONUP: event = "mouse_left_up"; break;
    case WM_RBUTTONDOWN: event = "mouse_right_down"; break;
    case WM_RBUTTONUP: event = "mouse_right_up"; break;
    case WM_MOUSEMOVE: event = "mouse_move"; break;
    case WM_KEYDOWN: event = "key_down"; break;
    case WM_KEYUP: event = "key_up"; break;
    case WM_SETFOCUS: event = "focus_gained"; break;
    case WM_KILLFOCUS: event = "focus_lost"; break;
    }
    if (event) {
        app->registry().emit_event(child, event);
        if (!IsWindow(h)) return 0;
    }
    return DefSubclassProc(h, msg, wp, lp);
}
}

void observe_input(HWND child) {
    SetWindowSubclass(child, input_proc, 1, DWORD_PTR(child));
    if (properties(child).kind == "combobox") {
        COMBOBOXINFO info{sizeof(info)};
        if (GetComboBoxInfo(child, &info) && info.hwndItem)
            SetWindowSubclass(info.hwndItem, input_proc, 1, DWORD_PTR(child));
    }
}

int feedback(HWND child, int first, int second, bool synchronous) {
    if (synchronous) return int(SendMessageW(child, feedback_message, first, second));
    PostMessageW(child, feedback_message, first, second);
    return 0;
}

int ComponentRegistry::emit_event(HWND source, const char* event, int first, int second, int fallback) {
    auto handle = find_handle(source);
    auto it = handles_.find(handle);
    if (it == handles_.end() || !it->second.event_sink) return fallback;
    auto callback = it->second.event_sink;
    return callback(handle, event, first, second);
}

// 不同窗口类复用相同通知码，必须结合控件类别判定事件。
bool ComponentRegistry::dispatch_command(HWND source, int code) {
    const auto handle = find_handle(source);
    auto it = handles_.find(handle);
    if (it == handles_.end() || !it->second.event_sink) return false;
    const auto& key = it->second.factory_key;
    const char* event = nullptr;
    if ((key == "tabs" && code == int(TCN_SELCHANGE)) ||
        (key == "tree" && code == int(TVN_SELCHANGEDW)) ||
        (key == "listview" && code == int(LVN_ITEMCHANGED))) event = "selection_changed";
    else if ((key == "calendar" && code == int(MCN_SELCHANGE)) ||
             (key == "date_picker" && code == int(DTN_DATETIMECHANGE))) event = "date_changed";
    else if (key == "hyperlink" && (code == int(NM_CLICK) || code == int(NM_RETURN))) event = "click";
    else if ((key == "slider" || key == "spin" || key == "hscrollbar" || key == "vscrollbar")
             && code == -1) event = "value_changed";
    else if (key == "edit" || key == "rich_edit") {
        if (code == EN_CHANGE) event = "text_changed";
    } else if (key == "combobox") {
        if (code == CBN_SELCHANGE) event = "selection_changed";
        if (code == CBN_EDITCHANGE) event = "combo_edited";
        if (code == CBN_DROPDOWN) event = "dropdown";
        if (code == CBN_CLOSEUP) event = "closeup";
        if (code == CBN_DBLCLK) event = "list_item_double_click";
    } else if (key == "tabs" && code == int(NM_CLICK)) {
        event = "tab_click";
    } else if (key == "listbox" && code == LBN_DBLCLK) {
        event = "list_item_double_click";
    } else if (key == "listbox" && code == LBN_SELCHANGE) {
        event = "selection_changed";
    } else if ((key == "label" || key == "picture") && code == STN_CLICKED) {
        event = "click";
    } else if (key == "button" || key == "checkbox" || key == "radiobutton") {
        if (code == BN_CLICKED) event = "click";
        if (key == "button" && code == BN_DOUBLECLICKED) event = "double_click";
    }
    if (!event) return false;
    // 回调允许销毁控件，先复制回调，调用后不再访问注册项。
    auto callback = it->second.event_sink;
    callback(handle, event, 0, 0);
    return true;
}

bool EventDispatcher::dispatch(HWND parent, UINT msg, WPARAM wp, LPARAM lp, LRESULT* result) {
    auto* app = Win32Application::instance_ptr();
    if (!app || suppressing_events()) return false;
    if (msg == WM_TIMER && !lp) {
        timer_tick(wp);
        return true;
    }
    if (!lp) return false;
    HWND source = reinterpret_cast<HWND>(lp);
    int code = HIWORD(wp);
    if (msg == WM_NOTIFY) {
        auto* header = reinterpret_cast<NMHDR*>(lp);
        source = header->hwndFrom;
        if (GetParent(source) != parent || !app->registry().find_handle(source)) return false;
        code = int(header->code);
        if (code == int(TCN_SELCHANGING)) {
            int allowed = app->registry().emit_event(source, "tab_changing", 0, 0, 1);
            if (result) *result = !allowed;
            return true;
        }
        if (code == int(UDN_DELTAPOS)) {
            auto* delta = reinterpret_cast<NMUPDOWN*>(lp);
            app->registry().emit_event(source, "spin_pressed", delta->iDelta < 0 ? -1 : 1);
            return false;
        }
        if (code == int(TCN_SELCHANGE)) refresh_pages(source);
        if (code == int(LVN_ITEMCHANGED)) {
            auto* item = reinterpret_cast<NMLISTVIEW*>(lp);
            if (!((item->uOldState ^ item->uNewState) & LVIS_SELECTED)) return false;
        }
    } else if (msg == WM_HSCROLL || msg == WM_VSCROLL) {
        if (GetParent(source) != parent || !scroll_control(source, LOWORD(wp))) return false;
        code = -1;
    } else if (msg != WM_COMMAND || GetParent(source) != parent || GetDlgCtrlID(source) != LOWORD(wp)) {
        return false;
    }
    if (!app->registry().dispatch_command(source, code)) return false;
    if (result) *result = 0;
    return true;
}

void EventDispatcher::window_destroyed(HWND window) {
    auto* app = Win32Application::instance_ptr();
    if (app && app->main_window() == window) {
        app->registry().destroy_all();
        app->set_main_window(nullptr);
        app->quit();
    }
}

}  // namespace su::win32
