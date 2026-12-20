/** @file combobox.cpp — SuWin32ComboBox 工厂实现 */
#include "combobox.h"
#include <su_win32_sdk.h>
#include <windows.h>
namespace su { namespace win32 {

class Win32ComboboxFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "combobox"; }
    ErrorCode create(HWND parent, int cid, HWND* out, const ControlStyle& options) override {
        if (!parent || !out) return ErrorCode::kInvalidArgument;
        HWND h = CreateWindowExW(0, L"COMBOBOX", L"",
            WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP
            | CBS_DROPDOWN | WS_VSCROLL,
            0, 0, 150, 200, parent,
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
            out->int_value = static_cast<int>(SendMessageW(hw, CB_GETCURSEL, 0, 0));
            out->type = ValueType::kInteger; return ErrorCode::kOk;
        }
        if (strcmp(name, "text") == 0) {
            int len = GetWindowTextLengthW(hw);
            std::wstring wt(len + 1, L'\0'); GetWindowTextW(hw, wt.data(), len + 1);
            out->str_value = _wcstoutf(wt.c_str()); out->type = ValueType::kString; return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }
    ErrorCode set_property(HWND hw, const char* name, const PropertyValue& v) override {
        if (!hw) return ErrorCode::kInvalidHandle;
        if (strcmp(name, "current_index") == 0) {
            if (v.type != ValueType::kInteger) return ErrorCode::kTypeMismatch;
            SendMessageW(hw, CB_SETCURSEL, v.int_value, 0); return ErrorCode::kOk;
        }
        if (strcmp(name, "text") == 0) {
            if (v.type != ValueType::kString) return ErrorCode::kTypeMismatch;
            SetWindowTextW(hw, _utf8towc(v.str_value.c_str()).c_str()); return ErrorCode::kOk;
        }
        if (strcmp(name, "disabled") == 0) {
            bool d = (v.type == ValueType::kBool && v.bool_value) || (v.type == ValueType::kInteger && v.int_value);
            EnableWindow(hw, d ? FALSE : TRUE); return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }
    ErrorCode call_method(HWND hw, const char* name) override {
        if (!hw) return ErrorCode::kInvalidHandle;
        if (strcmp(name, "add_item") == 0 || strcmp(name, "clear") == 0) {
            if (strcmp(name, "clear") == 0) { SendMessageW(hw, CB_RESETCONTENT, 0, 0); return ErrorCode::kOk; }
            return ErrorCode::kInvalidArgument;  // add_item 需要额外参数，暂由生成器内部处理
        }
        return ErrorCode::kMethodNotFound;
    }
private:
    static std::wstring _utf8towc(const char* s) {
        if (!s || !*s) return {};
        int len = MultiByteToWideChar(CP_UTF8, 0, s, -1, nullptr, 0);
        if (len <= 0) return {};
        std::wstring r(len, L'\0'); MultiByteToWideChar(CP_UTF8, 0, s, -1, r.data(), len); r.pop_back(); return r;
    }
    static std::string _wcstoutf(const wchar_t* s) {
        if (!s || !*s) return {};
        int len = WideCharToMultiByte(CP_UTF8, 0, s, -1, nullptr, 0, nullptr, nullptr);
        if (len <= 0) return {};
        std::string r(len, '\0'); WideCharToMultiByte(CP_UTF8, 0, s, -1, r.data(), len, nullptr, nullptr); r.pop_back(); return r;
    }
};

void register_win32_combobox_factory() {
    auto* a = Win32Application::instance_ptr();
    if (a) a->registry().register_factory(new Win32ComboboxFactory());
}

}}  // namespace su::win32
