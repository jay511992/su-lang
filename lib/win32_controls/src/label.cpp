/**
 * @file label.cpp
 * SuWin32Label 工厂实现 — 封装 CreateWindowExW "STATIC" 类。
 */

#include "label.h"

#include <su_win32_sdk.h>
#include <windows.h>

namespace su {
namespace win32 {

class Win32LabelFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "label"; }

    ErrorCode create(HWND parent_hwnd, int component_id, HWND* out_hwnd, const ControlStyle& options) override {
        if (out_hwnd == nullptr || parent_hwnd == nullptr) return ErrorCode::kInvalidArgument;
        HWND hwnd = CreateWindowExW(
            0, L"STATIC", L"",
            WS_CHILD | WS_VISIBLE | (options.alignment == 1 ? SS_CENTER : options.alignment == 2 ? SS_RIGHT : SS_LEFT) | SS_NOTIFY,
            0, 0, 100, 20,
            parent_hwnd,
            reinterpret_cast<HMENU>(static_cast<INT_PTR>(component_id)),
            GetModuleHandleW(nullptr), nullptr
        );
        if (hwnd == nullptr) return ErrorCode::kOutOfMemory;
        *out_hwnd = hwnd;
        return ErrorCode::kOk;
    }

    void destroy(HWND hwnd) override { if (hwnd) DestroyWindow(hwnd); }

    ErrorCode set_bounds(HWND hwnd, const RECT& rect) override {
        if (!hwnd) return ErrorCode::kInvalidHandle;
        MoveWindow(hwnd, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, TRUE);
        return ErrorCode::kOk;
    }

    ErrorCode get_property(HWND hwnd, const char* property_name, PropertyValue* out) override {
        if (!hwnd || !out) return ErrorCode::kInvalidArgument;
        if (strcmp(property_name, "text") == 0) {
            int len = GetWindowTextLengthW(hwnd);
            std::wstring wtext(len + 1, L'\0');
            GetWindowTextW(hwnd, wtext.data(), len + 1);
            out->str_value = _wcstoutf(wtext.c_str());
            out->type = ValueType::kString;
            return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }

    ErrorCode set_property(HWND hwnd, const char* property_name, const PropertyValue& value) override {
        if (!hwnd) return ErrorCode::kInvalidHandle;
        if (strcmp(property_name, "text") == 0) {
            if (value.type != ValueType::kString) return ErrorCode::kTypeMismatch;
            SetWindowTextW(hwnd, _utf8towc(value.str_value.c_str()).c_str());
            return ErrorCode::kOk;
        }
        if (strcmp(property_name, "alignment") == 0) return ErrorCode::kRequiresRecreate;
        if (strcmp(property_name, "disabled") == 0) {
            bool disabled = (value.type == ValueType::kBool && value.bool_value)
                         || (value.type == ValueType::kInteger && value.int_value != 0);
            EnableWindow(hwnd, disabled ? FALSE : TRUE);
            return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }

    ErrorCode call_method(HWND, const char*) override { return ErrorCode::kMethodNotFound; }

private:
    static std::wstring _utf8towc(const char* utf8) {
        if (!utf8 || !*utf8) return {};
        int len = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, nullptr, 0);
        if (len <= 0) return {};
        std::wstring result(len, L'\0');
        MultiByteToWideChar(CP_UTF8, 0, utf8, -1, result.data(), len);
        result.pop_back();
        return result;
    }
    static std::string _wcstoutf(const wchar_t* wstr) {
        if (!wstr || !*wstr) return {};
        int len = WideCharToMultiByte(CP_UTF8, 0, wstr, -1, nullptr, 0, nullptr, nullptr);
        if (len <= 0) return {};
        std::string result(len, '\0');
        WideCharToMultiByte(CP_UTF8, 0, wstr, -1, result.data(), len, nullptr, nullptr);
        result.pop_back();
        return result;
    }
};

void register_win32_label_factory() {
    auto* app = Win32Application::instance_ptr();
    if (app) app->registry().register_factory(new Win32LabelFactory());
}

}  // namespace win32
}  // namespace su
