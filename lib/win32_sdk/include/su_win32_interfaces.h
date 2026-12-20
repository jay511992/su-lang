#pragma once
#include "su_win32_extended.h"
#include "su_win32_cursor.h"

namespace su::win32 {
struct ControlProperties {
    std::string kind, tag, url, image;
    std::string family = "Microsoft YaHei";
    int size = 9, order = 0;
    bool bold = false, italic = false;
    HFONT font{};
    std::unique_ptr<ComponentCursor> cursor;
    void apply_font(HWND child);
};

HWND named_window(const char* name);
ControlProperties& properties(HWND child);
void configure_properties(HWND child, const char* kind, const char* tag, const char* url,
                          const char* image, int order, bool stop, const char* family, int size, bool bold, bool italic, const std::string& pointer);
void clear_properties();
bool apply_cursor(HWND child);
bool navigate_tab(const MSG& message);
void start_timer(const char* name);
bool show_dialog(const char* name, const char* method);
void observe_input(HWND child);
int feedback(HWND child, int first, int second, bool synchronous);
std::string utf8(const std::wstring& text);

struct SuppressNotifications {
    EventDispatcher& events = Win32Application::instance_ptr()->events();
    SuppressNotifications() { events.begin_suppress_events(); }
    ~SuppressNotifications() { events.end_suppress_events(); }
};
}

namespace sulang::component_bridge {
void set_visible(const char* name, bool value);
void set_text(const char* name, const char* text);
std::vector<std::string> get_property_strings(const char* name);
void set_property_strings(const char* name, const std::vector<std::string>& items);
void set_property_text(const char* name, const char* prop, const std::string& value);
void call_method(const char* name, const char* method);
}
