/** @file radiobutton.cpp — SuWin32RadioButton 工厂实现 */
#include "radiobutton.h"
#include <su_win32_sdk.h>
#include <windows.h>
namespace su { namespace win32 {

class Win32RadioFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "radiobutton"; }
    ErrorCode create(HWND parent, int cid, HWND* out, const ControlStyle& options) override {
        if (!parent || !out) return ErrorCode::kInvalidArgument;
        HWND h = CreateWindowExW(0, L"BUTTON", L"",
            WS_CHILD | WS_VISIBLE | BS_AUTORADIOBUTTON | WS_TABSTOP,
            0, 0, 100, 22, parent,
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
        if (strcmp(name, "checked") == 0) {
            out->bool_value = (SendMessageW(hw, BM_GETCHECK, 0, 0) == BST_CHECKED);
            out->type = ValueType::kBool; return ErrorCode::kOk;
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
        if (strcmp(name, "checked") == 0) {
            bool c = (v.type == ValueType::kBool && v.bool_value) || (v.type == ValueType::kInteger && v.int_value);
            SendMessageW(hw, BM_SETCHECK, c ? BST_CHECKED : BST_UNCHECKED, 0);
            return ErrorCode::kOk;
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
    ErrorCode call_method(HWND, const char*) override { return ErrorCode::kMethodNotFound; }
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

void register_win32_radiobutton_factory() {
    auto* a = Win32Application::instance_ptr();
    if (a) a->registry().register_factory(new Win32RadioFactory());
}

}}  // namespace su::win32
