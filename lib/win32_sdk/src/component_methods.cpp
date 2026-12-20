#include "su_win32_interfaces.h"
#include <shellapi.h>
#include <algorithm>
#include <charconv>

namespace sulang::component_bridge {
using namespace su::win32;
using Args = std::initializer_list<std::string>;

std::string argument(const std::string& value) { return value; }

namespace {
int number(Args args, size_t index = 0, int fallback = -1) {
    if (index >= args.size()) return fallback;
    const auto& text = args.begin()[index];
    int value{};
    auto end = text.data() + text.size();
    auto result = std::from_chars(text.data(), end, value);
    return result.ec == std::errc{} && result.ptr == end ? value : fallback;
}

bool flag(Args args, size_t index) {
    return index >= args.size() || args.begin()[index] == "null" || args.begin()[index] == "true";
}

// 标准列表和组合框的消息不同，项目索引均从零开始。
struct List {
    HWND h;
    bool combo;
    bool multiple;

    explicit List(HWND child) : h(child), combo(properties(h).kind == "combobox"),
        multiple(!combo && (GetWindowLongW(h, GWL_STYLE) & LBS_EXTENDEDSEL)) {}

    int send(UINT lb, UINT cb, WPARAM wp = 0, LPARAM lp = 0) const {
        return int(SendMessageW(h, combo ? cb : lb, wp, lp));
    }
    int count() const { return send(LB_GETCOUNT, CB_GETCOUNT); }
    bool valid(int index) const { return index >= 0 && index < count(); }
    int current() const { return send(LB_GETCURSEL, CB_GETCURSEL); }
    bool selected(int index) const {
        return valid(index) && (multiple ? SendMessageW(h, LB_GETSEL, index, 0) > 0 : current() == index);
    }
    bool select(int index, bool on) const {
        if (!valid(index)) return false;
        if (multiple) return SendMessageW(h, LB_SETSEL, on, index) != LB_ERR;
        if (on) return send(LB_SETCURSEL, CB_SETCURSEL, index) == index;
        if (current() == index) send(LB_SETCURSEL, CB_SETCURSEL, -1);
        return true;
    }
    std::vector<int> selections() const {
        if (!multiple) {
            int index = current();
            return index < 0 ? std::vector<int>{} : std::vector<int>{index};
        }
        int n = int(SendMessageW(h, LB_GETSELCOUNT, 0, 0));
        if (n <= 0) return {};
        std::vector<int> values(n);
        int read = int(SendMessageW(h, LB_GETSELITEMS, n, LPARAM(values.data())));
        values.resize((std::max)(0, read));
        return values;
    }
    int insert(int index, const std::string& text, int value) const {
        if (index < 0 || index > count()) return -1;
        int pos = send(LB_INSERTSTRING, CB_INSERTSTRING, index, LPARAM(wide(text.c_str()).c_str()));
        if (pos < 0) return -1;
        send(LB_SETITEMDATA, CB_SETITEMDATA, pos, value);
        return pos;
    }
    bool rename(int index, const std::string& text) const {
        if (!valid(index)) return false;
        int first = send(LB_GETTOPINDEX, CB_GETTOPINDEX), caret = combo ? -1 : send(LB_GETCARETINDEX, 0);
        int value = send(LB_GETITEMDATA, CB_GETITEMDATA, index);
        bool active = selected(index);
        if (insert(index, text, value) < 0) return false;
        send(LB_DELETESTRING, CB_DELETESTRING, index + 1);
        if (active) select(index, true);
        if (multiple && caret >= 0) send(LB_SETCARETINDEX, 0, caret);
        send(LB_SETTOPINDEX, CB_SETTOPINDEX, first);
        return true;
    }
};

bool extended(HWND h) {
    const auto& kind = properties(h).kind;
    return kind == "tabs" || kind == "tree" || kind == "listview";
}

// 树按输入行号定位，增删时同步移动选中行。
int edit_items(HWND h, const std::string& method, Args args) {
    std::vector<std::string> items;
    control_items(h, items, -1, false);
    int count = int(items.size());
    if (method == "item_count" || method == "tab_count") return count;
    int selected = -1;
    control_integer(h, "current_index", selected, false);
    int i = number(args);
    if (method == "add_item" || method == "insert_item") {
        bool append = method == "add_item";
        if (append) i = count;
        if (i < 0 || i > count || args.size() < (append ? 1u : 2u)) return -1;
        items.insert(items.begin() + i, args.begin()[append ? 0 : 1]);
        if (selected >= i) ++selected;
    } else {
        if (i < 0 || i >= count) return -1;
        if (method == "delete_item") {
            items.erase(items.begin() + i);
            if (selected == i) selected = -1;
            else if (selected > i) --selected;
        } else if ((method == "set_item_text" || method == "set_tab_name") && args.size() >= 2) {
            items[i] = args.begin()[1];
        } else return -1;
    }
    SuppressNotifications guard;
    control_items(h, items, selected, true);
    return i;
}
}

void call_method(const char* name, const char* method) {
    std::string key(method);
    if (key == "start") { start_timer(name); return; }
    if (key == "stop") { timer_interval(name, 0); return; }
    auto h = named_window(name);
    auto& state = properties(h);
    if (key == "show" || key == "hide") set_visible(name, key == "show");
    else if (key == "refresh") RedrawWindow(h, nullptr, nullptr, RDW_INVALIDATE | RDW_UPDATENOW | RDW_ALLCHILDREN);
    else if (key == "set_focus") SetFocus(h);
    else if (key == "click") SendMessageW(h, BM_CLICK, 0, 0);
    else if (key == "toggle") SendMessageW(h, BM_SETCHECK,
        SendMessageW(h, BM_GETCHECK, 0, 0) == BST_CHECKED ? BST_UNCHECKED : BST_CHECKED, 0);
    else if (key == "clear_image") set_property_text(name, "image", "");
    else if (key == "select_all") SendMessageW(h, EM_SETSEL, 0, -1);
    else if (key == "clear") {
        if (state.kind == "edit" || state.kind == "rich_edit") set_text(name, "");
        else {
            set_property_strings(name, {});
            if (state.kind == "combobox") set_text(name, "");
        }
    } else if (key == "navigate") {
        const auto url = wide(state.url.c_str());
        if (!_wcsnicmp(url.c_str(), L"https://", 8) || !_wcsnicmp(url.c_str(), L"http://", 7))
            ShellExecuteW(GetParent(h), L"open", url.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    }
}

void call_void(const char* name, const char* method, Args args) {
    if (strcmp(method, "append_text")) return;
    auto h = named_window(name);
    std::wstring text;
    for (auto& part : args) text += wide(part.c_str());
    SuppressNotifications guard;
    auto end = GetWindowTextLengthW(h);
    SendMessageW(h, EM_SETSEL, end, end);
    SendMessageW(h, EM_REPLACESEL, TRUE, LPARAM(text.c_str()));
}

int call_integer(const char* name, const char* method, Args args) {
    auto h = named_window(name);
    std::string key(method);
    if (key == "send_feedback") return feedback(h, number(args, 0, 0), number(args, 1, 0), flag(args, 2));
    if (extended(h)) return edit_items(h, key, args);
    List list(h);
    int index = number(args);
    if (key == "item_count") return list.count();
    if (key == "item_value") return list.valid(index) ? list.send(LB_GETITEMDATA, CB_GETITEMDATA, index) : 0;
    if (key == "top_index") return list.send(LB_GETTOPINDEX, CB_GETTOPINDEX);
    if (key == "selected_count") return int(list.selections().size());
    if (key == "caret_index") return list.send(LB_GETCARETINDEX, 0);
    if (key == "add_item" && args.size()) return list.insert(list.count(), *args.begin(), number(args, 1, 0));
    if (key == "insert_item" && args.size() >= 2) return list.insert(index, args.begin()[1], number(args, 2, 0));
    if (key == "select_item_text" && args.size() && !list.multiple)
        return list.send(LB_SELECTSTRING, CB_SELECTSTRING, -1, LPARAM(wide(args.begin()->c_str()).c_str()));
    return -1;
}

bool call_boolean(const char* name, const char* method, Args args) {
    std::string key(method);
    if (key == "open" || key == "save") return show_dialog(name, method);
    auto h = named_window(name);
    if (extended(h)) return edit_items(h, key, args) >= 0;
    List list(h);
    int index = number(args);
    if (!list.valid(index)) return false;
    if (key == "delete_item") return list.send(LB_DELETESTRING, CB_DELETESTRING, index) >= 0;
    if (key == "set_item_text") return args.size() >= 2 && list.rename(index, args.begin()[1]);
    if (key == "set_item_value") return list.send(LB_SETITEMDATA, CB_SETITEMDATA, index, number(args, 1)) >= 0;
    if (key == "set_top_index") return list.send(LB_SETTOPINDEX, CB_SETTOPINDEX, index) >= 0;
    if (key == "is_item_selected") return list.selected(index);
    if (key == "set_item_selected") return list.select(index, flag(args, 1));
    if (key == "set_caret_index") return list.multiple ? list.send(LB_SETCARETINDEX, 0, index) >= 0 : list.select(index, true);
    return false;
}

std::vector<int> call_integer_array(const char* name, const char* method, Args) {
    if (!strcmp(method, "selected_indices")) return List(named_window(name)).selections();
    return {};
}

std::string call_text(const char* name, const char* method, Args args) {
    if (strcmp(method, "item_text") && strcmp(method, "tab_name")) return {};
    int index = number(args);
    auto items = get_property_strings(name);
    return index >= 0 && index < int(items.size()) ? items[index] : "";
}
}
