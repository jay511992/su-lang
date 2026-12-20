// 原生预览宿主仅链接内置工厂，不加载项目代码。交互窗口在独立进程运行。
#include <su_win32_window.h>
#include <cstdio>
#include <fcntl.h>
#include <io.h>

using namespace su::win32;
namespace su::win32 {
void register_win32_button_factory();
void register_win32_edit_factory();
void register_win32_checkbox_factory();
void register_win32_radiobutton_factory();
void register_win32_label_factory();
void register_win32_listbox_factory();
void register_win32_combobox_factory();
void register_win32_common_factories();
}

namespace {
struct Header { unsigned version, width, height, tag_size, count; };
struct Control { int x, y, width, height; unsigned flags, kind_size, text_size; int index, limit, count, minimum, maximum, value, parent, page, family_size, font_size, order, cursor_size; };
struct Item { std::string kind; ComponentHandle handle{}; HWND window{}; unsigned style{}; int parent{}, page{}; bool visible{}, focused{}; };

LRESULT CALLBACK preview_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    LRESULT result{};
    auto* app = Win32Application::instance_ptr();
    if (app && app->events().dispatch(h, msg, wp, lp, &result)) return result;
    return DefWindowProcW(h, msg, wp, lp);
}

bool read_bytes(void* buffer, size_t count) {
    return !count || fread(buffer, 1, count, stdin) == count;
}

bool capture(HWND host, const Header& h, const std::string& tag, const std::vector<Item>& items) {
    const size_t size = size_t(h.width) * h.height * 4;
    HANDLE mapping = OpenFileMappingA(FILE_MAP_WRITE, FALSE, tag.c_str());
    if (!mapping) return false;
    void* destination = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, size);
    CloseHandle(mapping);
    if (!destination) return false;
    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = h.width;
    info.bmiHeader.biHeight = -int(h.height);
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    void* pixels = nullptr;
    HDC dc = CreateCompatibleDC(nullptr);
    HBITMAP bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, nullptr, 0);
    bool ok = dc && bitmap && pixels;
    if (ok) {
        auto old = SelectObject(dc, bitmap);
        RECT area{0, 0, int(h.width), int(h.height)};
        FillRect(dc, &area, GetSysColorBrush(COLOR_BTNFACE));
        for (auto& item : items) {
            if (!(GetWindowLongW(item.window, GWL_STYLE) & WS_VISIBLE)) continue;
            RECT rect{};
            GetWindowRect(item.window, &rect);
            MapWindowPoints(nullptr, host, reinterpret_cast<POINT*>(&rect), 2);
            int saved = SaveDC(dc);
            IntersectClipRect(dc, rect.left, rect.top, rect.right, rect.bottom);
            SetViewportOrgEx(dc, rect.left, rect.top, nullptr);
            SendMessageW(item.window, WM_PRINT, reinterpret_cast<WPARAM>(dc),
                         PRF_CLIENT | PRF_NONCLIENT | PRF_ERASEBKGND | PRF_CHILDREN);
            RestoreDC(dc, saved);
        }
        GdiFlush();
        memcpy(destination, pixels, size);
        SelectObject(dc, old);
    }
    if (bitmap) DeleteObject(bitmap);
    if (dc) DeleteDC(dc);
    UnmapViewOfFile(destination);
    return ok;
}

bool update(ComponentRegistry& registry, HWND host, std::vector<Item>& items, unsigned i, size_t& total) {
    Control c{};
    if (!read_bytes(&c, sizeof(c)) || !c.kind_size || c.kind_size > 32 || c.text_size > 65536 ||
        c.x < 0 || c.y < 0 || c.x > 10000 || c.y > 10000 ||
        c.width < 1 || c.height < 1 || c.width > 10000 || c.height > 10000) return false;
    if (c.family_size < 0 || c.family_size > 128 || c.font_size < 1 || c.font_size > 1638 || c.order < 0)
        return false;
    if (c.cursor_size < 0 || c.cursor_size > 1048576) return false;
    total += c.text_size + c.family_size + c.cursor_size;
    if (total > 8388608) return false;
    std::string kind(c.kind_size, 0), text(c.text_size, 0);
    if (!read_bytes(kind.data(), kind.size()) || !read_bytes(text.data(), text.size())) return false;
    std::string family(c.family_size, 0);
    if (!read_bytes(family.data(), family.size())) return false;
    std::string cursor(c.cursor_size, 0);
    if (!read_bytes(cursor.data(), cursor.size())) return false;
    if (c.count < 0 || c.count > 4096 || c.index < -1 || c.index >= c.count || c.limit < 0) return false;
    std::vector<std::string> choices;
    for (int n = 0; n < c.count; ++n) {
        unsigned size{};
        if (!read_bytes(&size, sizeof(size)) || size > 65536 || (total += size) > 8388608) return false;
        choices.emplace_back(size, 0);
        if (!read_bytes(choices.back().data(), size)) return false;
    }
    auto& item = items[i];
    item.parent = c.parent;
    item.page = c.page;
    item.visible = !(c.flags & 16);
    item.focused = c.flags & 16384;
    unsigned style = c.flags & 0x7e4;
    if (item.kind != kind || item.style != style) {
        ControlStyle options{bool(style & 32), bool(style & 4), bool(style & 64), bool(style & 128), int((style >> 8) & 3), bool(style & 1024)};
        item.style = style;
        if (item.window) registry.destroy_component(item.handle);
        if (registry.create_component(kind, host, 1000 + i, &item.handle, &item.window, options) != ErrorCode::kOk)
            return false;
        item.kind = kind;
    }
    HWND child = item.window;
    if (registry.set_bounds(item.handle, {c.x, c.y, c.x+c.width, c.y+c.height}) != ErrorCode::kOk) return false;
    std::wstring wide(text.size()+1, 0);
    if (!text.empty() && !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.c_str(), -1,
                                               wide.data(), static_cast<int>(wide.size()))) return false;
    if (kind == "hyperlink") control_text(child, text, true);
    else if (kind != "listbox" && kind != "combobox" && kind != "picture" &&
             kind != "calendar" && kind != "date_picker") SetWindowTextW(child, wide.c_str());
    configure_properties(child, kind.c_str(), "", "", "", c.order, c.flags & 8192, family.c_str(),
                         c.font_size, c.flags & 2048, c.flags & 4096, cursor);
    configure_extended(child, c.minimum, c.maximum, c.value, text);
    configure_control(child, kind.c_str(), c.flags & 2, c.flags & 8, c.limit, choices, c.index);
    if (kind == "combobox" && c.index < 0) SetWindowTextW(child, wide.c_str());
    EnableWindow(child, !(c.flags & 1));
    ShowWindow(child, c.flags & 16 ? SW_HIDE : SW_SHOWNA);
    return true;
}
}

int main(int argc, char** argv) {
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    Win32Application app;
    if (app.initialize(GetModuleHandleW(nullptr)) != ErrorCode::kOk) return 1;
    register_win32_button_factory();
    register_win32_edit_factory();
    register_win32_checkbox_factory();
    register_win32_radiobutton_factory();
    register_win32_label_factory();
    register_win32_listbox_factory();
    register_win32_combobox_factory();
    register_win32_common_factories();
    HWND parent = argc > 1 ? reinterpret_cast<HWND>(strtoull(argv[1], nullptr, 10)) : nullptr;
    if (argc > 1 && !IsWindow(parent)) return 2;
    WNDCLASSW wc{};
    wc.hInstance = app.instance();
    wc.lpszClassName = L"SuWin32Designer";
    wc.lpfnWndProc = preview_proc;
    wc.hbrBackground = GetSysColorBrush(COLOR_BTNFACE);
    if (!RegisterClassW(&wc)) return 3;
    HWND host = CreateWindowExW(0, wc.lpszClassName, L"", parent ? WS_CHILD : WS_POPUP,
                                0, 0, 1, 1, parent, nullptr, wc.hInstance, nullptr);
    if (!host) return 4;
    auto& registry = app.registry();
    std::vector<Item> items;
    Header h{};
    while (read_bytes(&h, sizeof(h))) {
        if (h.version != 3 || !h.width || !h.height || h.width > 10000 || h.height > 10000 ||
            h.width * h.height > 16777216 || h.count > 4096 || h.tag_size > 64 ||
            bool(parent) != (h.tag_size == 0)) return 5;
        std::string tag(h.tag_size, 0);
        if (!read_bytes(tag.data(), tag.size())) return 6;
        if (!parent && (tag.size() != 40 || tag.compare(0, 8, "SuWin32_") != 0 ||
                        tag.find_first_not_of("0123456789abcdef", 8) != std::string::npos)) return 6;
        MoveWindow(host, 0, 0, h.width, h.height, FALSE);
        clear_properties();
        while (items.size() > h.count) {
            registry.destroy_component(items.back().handle);
            items.pop_back();
        }
        clear_pages();
        items.resize(h.count);
        size_t total = 0;
        for (unsigned i = 0; i < h.count; ++i)
            if (!update(registry, host, items, i, total)) return 7;
        for (auto& item : items) {
            if (item.parent < 0) continue;
            if (unsigned(item.parent) >= h.count || items[item.parent].kind != "tabs" ||
                items[item.parent].parent >= 0) return 7;
            bind_page(item.window, items[item.parent].window, item.page, item.visible);
        }
        if (parent) {
            ShowWindow(host, SW_SHOW);
            for (auto& item : items)
                if (item.focused && IsWindowVisible(item.window)) SetFocus(item.window);
        }
        else if (!capture(host, h, tag, items)) return 8;
        putchar(1);
        fflush(stdout);
        if (parent) {
            MSG msg{};
            while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
                if (msg.message == WM_KEYDOWN && msg.wParam == VK_ESCAPE) {
                    putchar(2);
                    fflush(stdout);
                    break;
                }
                if (!navigate_tab(msg) && !IsDialogMessageW(host, &msg)) {
                    TranslateMessage(&msg);
                    DispatchMessageW(&msg);
                }
            }
            break;
        }
    }
    registry.destroy_all();
    DestroyWindow(host);
    return 0;
}
