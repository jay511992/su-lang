#include "common_controls.h"
#include <su_win32_extended.h>
#include <commctrl.h>
#include <richedit.h>

namespace su::win32 {
namespace {
struct ControlClass {
    const char* key;
    LPCWSTR type;
    DWORD style;
};

constexpr ControlClass classes[] = {
    {"progress", PROGRESS_CLASSW, PBS_SMOOTH},
    {"slider", TRACKBAR_CLASSW, WS_TABSTOP | TBS_AUTOTICKS},
    {"hscrollbar", L"SCROLLBAR", WS_TABSTOP | SBS_HORZ},
    {"vscrollbar", L"SCROLLBAR", WS_TABSTOP | SBS_VERT},
    {"spin", UPDOWN_CLASSW, WS_TABSTOP | UDS_ARROWKEYS},
    {"tabs", WC_TABCONTROLW, WS_TABSTOP | WS_CLIPSIBLINGS},
    {"tree", WC_TREEVIEWW, WS_TABSTOP | WS_BORDER | TVS_HASBUTTONS | TVS_HASLINES | TVS_LINESATROOT | TVS_SHOWSELALWAYS},
    {"listview", WC_LISTVIEWW, WS_TABSTOP | WS_BORDER | LVS_LIST | LVS_SINGLESEL | LVS_SHOWSELALWAYS},
    {"date_picker", DATETIMEPICK_CLASSW, WS_TABSTOP | DTS_SHORTDATEFORMAT},
    {"calendar", MONTHCAL_CLASSW, WS_TABSTOP},
    {"picture", L"STATIC", SS_BITMAP | SS_NOTIFY | SS_CENTERIMAGE | WS_BORDER},
    {"hyperlink", WC_LINK, WS_TABSTOP},
    {"rich_edit", MSFTEDIT_CLASS, WS_TABSTOP | WS_BORDER | WS_VSCROLL | ES_MULTILINE | ES_WANTRETURN},
};

class CommonFactory final : public ISuWin32ComponentFactory {
    const ControlClass& spec;
public:
    explicit CommonFactory(const ControlClass& type) : spec(type) {}
    const char* factory_key() const override { return spec.key; }

    ErrorCode create(HWND parent, int id, HWND* out, const ControlStyle&) override {
        if (!parent || !out) return ErrorCode::kInvalidArgument;
        if (!strcmp(spec.key, "rich_edit")) {
            static HMODULE rich = LoadLibraryExW(L"Msftedit.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
            if (!rich) return ErrorCode::kInternalError;
        }
        *out = CreateWindowExW(0, spec.type, L"", WS_CHILD | WS_VISIBLE | spec.style,
            0, 0, 100, 32, parent, reinterpret_cast<HMENU>(INT_PTR(id)), GetModuleHandleW(nullptr), nullptr);
        if (!*out) return ErrorCode::kInternalError;
        attach_control(*out, spec.key);
        if (!strcmp(spec.key, "rich_edit")) SendMessageW(*out, EM_SETEVENTMASK, 0, ENM_CHANGE);
        return ErrorCode::kOk;
    }

    void destroy(HWND child) override {
        detach_control(child);
        if (IsWindow(child)) DestroyWindow(child);
    }

    ErrorCode set_bounds(HWND child, const RECT& r) override {
        return MoveWindow(child, r.left, r.top, r.right-r.left, r.bottom-r.top, TRUE)
            ? ErrorCode::kOk : ErrorCode::kInvalidHandle;
    }

    ErrorCode get_property(HWND child, const char* key, PropertyValue* out) override {
        if (!out || !key) return ErrorCode::kInvalidArgument;
        return control_integer(child, key, out->int_value, false)
            ? (out->type = ValueType::kInteger, ErrorCode::kOk) : ErrorCode::kPropertyNotFound;
    }

    ErrorCode set_property(HWND child, const char* key, const PropertyValue& value) override {
        if (!key) return ErrorCode::kInvalidArgument;
        if (value.type != ValueType::kInteger) return ErrorCode::kTypeMismatch;
        int number = value.int_value;
        return control_integer(child, key, number, true) ? ErrorCode::kOk : ErrorCode::kPropertyNotFound;
    }

    ErrorCode call_method(HWND, const char*) override { return ErrorCode::kMethodNotFound; }
};
}

void register_win32_common_factories() {
    auto& registry = Win32Application::instance_ptr()->registry();
    for (auto& type : classes) registry.register_factory(new CommonFactory(type));
}
}
