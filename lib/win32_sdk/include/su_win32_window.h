#pragma once
#include "su_win32_interfaces.h"

namespace su::win32 {
void bind_window_events(EventSinkCallback callback, bool idle);
void note_window_input(const MSG& msg);
bool dispatch_window_event(HWND window, UINT msg, WPARAM wp, LPARAM lp);
void bind_named_page(const char* name, const char* parent, int page, bool visible);
void configure_control(HWND child, const char* factory, bool checked, bool read_only, int limit,
                       const std::vector<std::string>& items, int index);
// 主窗体及其子控件在同一 UI 线程上创建，事件在全部初始化完成后启用。
HWND create_main_window(const char* name, const char* title, int width, int height);
HWND add_control(const char* factory, const char* name, const char* text, RECT bounds,
                 bool visible, bool disabled, const ControlStyle& style, EventSinkCallback sink);
}
