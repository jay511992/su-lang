/** @file listbox.cpp — SuWin32Listbox 工厂实现 */
#include "listbox.h"
#include <su_win32_sdk.h>
#include <windows.h>
namespace su { namespace win32 {

class Win32ListboxFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "listbox"; }
    ErrorCode create(HWND parent, int cid, HWND* out, const ControlStyle& options) override {
        if (!parent || !out) return ErrorCode::kInvalidArgument;
        HWND h = CreateWindowExW(0, L"LISTBOX", L"",
            WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP | LBS_NOTIFY | WS_VSCROLL | (options.multi_select ? LBS_EXTENDEDSEL : 0),
            0, 0, 150, 100, parent,
            reinterpret_cast<HMENU>(static_cast<INT_PTR>(cid)),
            GetModuleHandleW(nullptr), nullptr);
        if (!h) return ErrorCode::kOutOfMemory;
        *out = h; return ErrorCode::kOk;
    }
    void destroy(HWND hw) override { if (hw) DestroyWindow(hw); }
    ErrorCode set_bounds(HWND hw, const RECT& r) override {
        if (!hw) return ErrorCode::kInvalidHandle;
        MoveWindow(hw, r.left, r.top, r.right - r.left, r.bottom - r.top, TRUE); return ErrorCode::kOk;
    }
    ErrorCode get_property(HWND hw, const char* name, PropertyValue* out) override {
        if (!hw || !out) return ErrorCode::kInvalidArgument;
        if (strcmp(name, "current_index") == 0) {
            out->int_value = static_cast<int>(SendMessageW(hw, LB_GETCURSEL, 0, 0));
            out->type = ValueType::kInteger; return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }
    ErrorCode set_property(HWND hw, const char* name, const PropertyValue& v) override {
        if (!hw) return ErrorCode::kInvalidHandle;
        if (strcmp(name, "current_index") == 0) {
            if (v.type != ValueType::kInteger) return ErrorCode::kTypeMismatch;
            SendMessageW(hw, LB_SETCURSEL, v.int_value, 0); return ErrorCode::kOk;
        }
        if (strcmp(name, "disabled") == 0) {
            bool d = (v.type == ValueType::kBool && v.bool_value) || (v.type == ValueType::kInteger && v.int_value);
            EnableWindow(hw, d ? FALSE : TRUE); return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }
    ErrorCode call_method(HWND hw, const char* name) override {
        if (!hw) return ErrorCode::kInvalidHandle;
        if (strcmp(name, "clear") == 0) { SendMessageW(hw, LB_RESETCONTENT, 0, 0); return ErrorCode::kOk; }
        return ErrorCode::kMethodNotFound;
    }
};

void register_win32_listbox_factory() {
    auto* a = Win32Application::instance_ptr();
    if (a) a->registry().register_factory(new Win32ListboxFactory());
}

}}  // namespace su::win32
