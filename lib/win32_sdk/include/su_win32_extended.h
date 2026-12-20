#pragma once
#include "su_win32_sdk.h"

namespace su::win32 {
std::wstring wide(const char* input);
void attach_control(HWND child, const char* kind);
void detach_control(HWND child);
void configure_extended(HWND child, int minimum, int maximum, int value, const std::string& data);
bool control_integer(HWND child, const std::string& key, int& number, bool write);
bool control_items(HWND child, std::vector<std::string>& values, int index, bool write);
bool control_text(HWND child, std::string& text, bool write);
void clear_pages();
void bind_page(HWND child, HWND tabs, int page, bool visible);
void refresh_pages(HWND tabs);
bool page_visibility(HWND child, bool visible);
bool scroll_control(HWND child, int code);
bool add_service(const char* kind, const char* name, int interval, const char* file, EventSinkCallback callback);
void stop_services(HWND parent);
void timer_tick(UINT_PTR id);
int timer_interval(const char* name, int interval = -1);
std::string& dialog_field(const char* name, const char* field);
}
