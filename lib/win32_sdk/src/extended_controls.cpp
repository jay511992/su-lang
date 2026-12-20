#include "su_win32_extended.h"
#include <commctrl.h>
#include <objidl.h>
#include <gdiplus.h>
#include <shlwapi.h>
#include <algorithm>
#include <cstdio>

namespace su::win32 {
namespace {
// 只在 UI 线程持有。树节点索引对应项目列表的行号。
struct State {
    std::string kind, text;
    std::vector<std::string> items;
    std::vector<HTREEITEM> nodes;
    int minimum = 0, maximum = 100;
    HBITMAP bitmap{};
};
struct Page { HWND tabs; int index; bool visible; };
std::unordered_map<HWND, State> controls;
std::unordered_map<HWND, Page> pages;

int position(HWND h, const std::string& kind) {
    if (kind == "progress") return SendMessageW(h, PBM_GETPOS, 0, 0);
    if (kind == "slider") return SendMessageW(h, TBM_GETPOS, 0, 0);
    if (kind == "spin") return SendMessageW(h, UDM_GETPOS32, 0, 0);
    return GetScrollPos(h, SB_CTL);
}

void set_range(HWND h, State& s, int value) {
    value = std::clamp(value, s.minimum, s.maximum);
    if (s.kind == "progress") {
        SendMessageW(h, PBM_SETRANGE32, s.minimum, s.maximum);
        SendMessageW(h, PBM_SETPOS, value, 0);
    } else if (s.kind == "slider") {
        SendMessageW(h, TBM_SETRANGEMIN, FALSE, s.minimum);
        SendMessageW(h, TBM_SETRANGEMAX, FALSE, s.maximum);
        SendMessageW(h, TBM_SETPOS, TRUE, value);
    } else if (s.kind == "spin") {
        SendMessageW(h, UDM_SETRANGE32, s.minimum, s.maximum);
        SendMessageW(h, UDM_SETPOS32, 0, value);
    } else {
        SCROLLINFO info{sizeof(info), SIF_POS | SIF_RANGE, s.minimum, s.maximum, 0, value};
        SetScrollInfo(h, SB_CTL, &info, TRUE);
    }
}

bool selection(HWND h, State& s, int& index, bool write) {
    if (write && (index < -1 || index >= int(s.items.size()))) index = -1;
    if (s.kind == "tabs") {
        if (write) {
            TabCtrl_SetCurSel(h, index);
            refresh_pages(h);
        } else index = TabCtrl_GetCurSel(h);
    } else if (s.kind == "tree") {
        if (write) TreeView_SelectItem(h, index < 0 ? nullptr : s.nodes[index]);
        else {
            auto node = TreeView_GetSelection(h);
            auto it = std::find(s.nodes.begin(), s.nodes.end(), node);
            index = it == s.nodes.end() ? -1 : int(it - s.nodes.begin());
        }
    } else if (s.kind == "listview") {
        if (write) {
            ListView_SetItemState(h, -1, 0, LVIS_SELECTED | LVIS_FOCUSED);
            if (index >= 0) {
                ListView_SetItemState(h, index, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
                ListView_EnsureVisible(h, index, FALSE);
            }
        } else index = ListView_GetNextItem(h, -1, LVNI_SELECTED);
    } else return false;
    return true;
}

void update_picture(HWND h, State& s) {
    HBITMAP bitmap{};
    if (!s.text.empty()) {
        Gdiplus::GdiplusStartupInput input;
        ULONG_PTR token{};
        if (Gdiplus::GdiplusStartup(&token, &input, nullptr) == Gdiplus::Ok) {
            {
                auto path = wide(s.text.c_str());
                auto resource = FindResourceW(nullptr, path.c_str(), L"SUIMAGE");
                auto stream = resource ? SHCreateMemStream(
                    static_cast<const BYTE*>(LockResource(LoadResource(nullptr, resource))),
                    SizeofResource(nullptr, resource)) : nullptr;
                std::unique_ptr<Gdiplus::Bitmap> source(stream ? Gdiplus::Bitmap::FromStream(stream)
                                                             : Gdiplus::Bitmap::FromFile(path.c_str()));
                RECT r{};
                GetClientRect(h, &r);
                if (source && source->GetLastStatus() == Gdiplus::Ok && r.right > 0 && r.bottom > 0) {
                    Gdiplus::Bitmap target(r.right, r.bottom);
                    {
                        Gdiplus::Graphics painter(&target);
                        painter.DrawImage(source.get(), 0, 0, int(r.right), int(r.bottom));
                    }
                    target.GetHBITMAP(Gdiplus::Color(255,255,255), &bitmap);
                }
                source.reset();
                if (stream) stream->Release();
            }
            Gdiplus::GdiplusShutdown(token);
        }
    }
    SendMessageW(h, STM_SETIMAGE, IMAGE_BITMAP, LPARAM(bitmap));
    if (s.bitmap) DeleteObject(s.bitmap);
    s.bitmap = reinterpret_cast<HBITMAP>(SendMessageW(h, STM_GETIMAGE, IMAGE_BITMAP, 0));
    if (bitmap && bitmap != s.bitmap) DeleteObject(bitmap);
}
}

void attach_control(HWND h, const char* kind) { controls[h].kind = kind; }
void detach_control(HWND h) {
    auto it = controls.find(h);
    if (it != controls.end()) {
        if (it->second.bitmap) {
            SendMessageW(h, STM_SETIMAGE, IMAGE_BITMAP, 0);
            DeleteObject(it->second.bitmap);
        }
        controls.erase(it);
    }
    std::erase_if(pages, [h](const auto& entry) { return entry.first == h || entry.second.tabs == h; });
}

void refresh_pages(HWND tabs) {
    auto it = controls.find(tabs);
    if (it == controls.end() || it->second.kind != "tabs") return;
    int index = TabCtrl_GetCurSel(tabs);
    for (const auto& [child, page] : pages) {
        if (page.tabs != tabs) continue;
        bool show = page.visible && page.index == index && (GetWindowLongW(tabs, GWL_STYLE) & WS_VISIBLE);
        ShowWindow(child, show ? SW_SHOWNA : SW_HIDE);

    }
}

void clear_pages() { pages.clear(); }

void bind_page(HWND child, HWND tabs, int index, bool visible) {
    pages[child] = {tabs, index, visible};
    SetWindowPos(child, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
    refresh_pages(tabs);
}

bool page_visibility(HWND child, bool visible) {
    auto it = pages.find(child);
    if (it == pages.end()) return false;
    it->second.visible = visible;
    refresh_pages(it->second.tabs);
    return true;
}

bool control_integer(HWND h, const std::string& key, int& number, bool write) {
    auto it = controls.find(h);
    if (it == controls.end()) return false;
    auto& s = it->second;
    if (key == "current_index") return selection(h, s, number, write);
    if (s.kind != "slider" && s.kind != "spin" && s.kind != "progress" &&
        s.kind != "hscrollbar" && s.kind != "vscrollbar") return false;
    if (key != "value" && key != "minimum" && key != "maximum") return false;
    int value = position(h, s.kind);
    if (write) {
        if (key == "minimum") s.minimum = (std::min)(number, s.maximum);
        if (key == "maximum") s.maximum = (std::max)(number, s.minimum);
        set_range(h, s, key == "value" ? number : value);
    } else number = key == "minimum" ? s.minimum : key == "maximum" ? s.maximum : value;
    return true;
}

bool scroll_control(HWND h, int code) {
    auto it = controls.find(h);
    if (it == controls.end() || code == SB_ENDSCROLL) return false;
    const auto& kind = it->second.kind;
    if (kind == "slider" || kind == "spin") return true;
    if (kind != "hscrollbar" && kind != "vscrollbar") return false;
    SCROLLINFO info{sizeof(info), SIF_ALL};
    GetScrollInfo(h, SB_CTL, &info);
    long long next = info.nPos;
    switch (code) {
    case SB_LINEUP: --next; break;
    case SB_LINEDOWN: ++next; break;
    case SB_PAGEUP: next -= 10; break;
    case SB_PAGEDOWN: next += 10; break;
    case SB_TOP: next = info.nMin; break;
    case SB_BOTTOM: next = info.nMax; break;
    case SB_THUMBTRACK: case SB_THUMBPOSITION: next = info.nTrackPos; break;
    default: return false;
    }
    SetScrollPos(h, SB_CTL, int(std::clamp<long long>(next, info.nMin, info.nMax)), TRUE);
    return GetScrollPos(h, SB_CTL) != info.nPos;
}

bool control_items(HWND h, std::vector<std::string>& values, int index, bool write) {
    auto it = controls.find(h);
    if (it == controls.end()) return false;
    auto& s = it->second;
    if (s.kind != "tabs" && s.kind != "tree" && s.kind != "listview") return false;
    if (!write) { values = s.items; return true; }
    s.items = values;
    s.nodes.clear();
    if (s.kind == "tabs") TabCtrl_DeleteAllItems(h);
    else if (s.kind == "tree") TreeView_DeleteAllItems(h);
    else ListView_DeleteAllItems(h);
    std::vector<HTREEITEM> parents;
    for (int i = 0; i < int(values.size()); ++i) {
        auto text = wide(values[i].c_str());
        if (s.kind == "tabs") {
            TCITEMW item{TCIF_TEXT};
            item.pszText = text.data();
            TabCtrl_InsertItem(h, i, &item);
        } else if (s.kind == "tree") {
            size_t depth = 0;
            while (depth < text.size() && text[depth] == L'\t') ++depth;
            parents.resize((std::min)(depth, parents.size()));
            TVINSERTSTRUCTW node{};
            node.hParent = parents.empty() ? TVI_ROOT : parents.back();
            node.hInsertAfter = TVI_LAST;
            node.item.mask = TVIF_TEXT;
            node.item.pszText = text.data() + depth;
            auto handle = TreeView_InsertItem(h, &node);
            if (!parents.empty()) TreeView_Expand(h, parents.back(), TVE_EXPAND);
            parents.push_back(handle);
            s.nodes.push_back(handle);
        } else {
            LVITEMW item{LVIF_TEXT};
            item.iItem = i;
            item.pszText = text.data();
            ListView_InsertItem(h, &item);
        }
    }
    if (s.kind == "tabs" && index < 0 && !values.empty()) index = 0;
    return selection(h, s, index, true);
}

bool control_text(HWND h, std::string& text, bool write) {
    auto it = controls.find(h);
    if (it == controls.end()) return false;
    auto& s = it->second;
    if (s.kind == "date_picker" || s.kind == "calendar") {
        const bool picker = s.kind == "date_picker";
        SYSTEMTIME t{};
        if (write) {
            if (text.empty()) GetLocalTime(&t);
            else if (sscanf(text.c_str(), "%4hu-%2hu-%2hu", &t.wYear, &t.wMonth, &t.wDay) != 3) return true;
            SendMessageW(h, picker ? DTM_SETSYSTEMTIME : MCM_SETCURSEL, GDT_VALID, LPARAM(&t));
        } else {
            SendMessageW(h, picker ? DTM_GETSYSTEMTIME : MCM_GETCURSEL, 0, LPARAM(&t));
            char date[20]{};
            snprintf(date, sizeof(date), "%04u-%02u-%02u", t.wYear, t.wMonth, t.wDay);
            text = date;
        }
    } else if (s.kind == "picture" || s.kind == "hyperlink") {
        if (!write) text = s.text;
        else {
            s.text = text;
            if (s.kind == "picture") update_picture(h, s);
            else {
                auto label = wide(text.c_str());
                std::replace(label.begin(), label.end(), L'<', L'＜');
                SetWindowTextW(h, (L"<a>" + label + L"</a>").c_str());
            }
        }
    } else return false;
    return true;
}

void configure_extended(HWND h, int minimum, int maximum, int value, const std::string& data) {
    auto it = controls.find(h);
    if (it == controls.end()) return;
    auto& s = it->second;
    if (s.kind == "progress" || s.kind == "slider" || s.kind == "spin" ||
        s.kind == "hscrollbar" || s.kind == "vscrollbar") {
        s.minimum = minimum;
        s.maximum = (std::max)(minimum, maximum);
        set_range(h, s, value);
    } else if (s.kind != "hyperlink") {
        auto text = data;
        control_text(h, text, true);
    }
}
}
