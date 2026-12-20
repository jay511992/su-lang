/**
 * @file edit.cpp
 * SuWin32Edit 工厂实现 — 封装 CreateWindowExW "EDIT" 类。
 *
 * 关键样式：
 *   ES_LEFT / ES_CENTER / ES_RIGHT → 对齐
 *   ES_AUTOHSCROLL / ES_AUTOVSCROLL → 自动滚动
 *   ES_MULTILINE → 多行模式
 *   ES_PASSWORD → 密码模式
 *   ES_NUMBER → 数字输入
 *
 * 消息：
 *   EM_SETREADONLY → read_only 属性
 *   EM_SETLIMITTEXT → max_length 属性
 *   EM_GETSEL / EM_SETSEL → 选区管理
 */

#include "edit.h"

#include <su_win32_sdk.h>
#include <windows.h>

namespace su {
namespace win32 {

class Win32EditFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "edit"; }

    ErrorCode create(HWND parent_hwnd, int component_id, HWND* out_hwnd, const ControlStyle& options) override {
        if (out_hwnd == nullptr || parent_hwnd == nullptr) {
            return ErrorCode::kInvalidArgument;
        }

        // 初始样式：单行 + 左对齐 + 自动水平滚动
        DWORD style = WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP
                    | ES_LEFT | ES_AUTOHSCROLL;
        if (options.multiline) style |= ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN | WS_VSCROLL;
        if (options.password) style |= ES_PASSWORD;
        if (options.number_only) style |= ES_NUMBER;
        DWORD ex_style = 0;

        HWND hwnd = CreateWindowExW(
            ex_style,
            L"EDIT",
            L"",
            style,
            0, 0, 150, 25,
            parent_hwnd,
            reinterpret_cast<HMENU>(static_cast<INT_PTR>(component_id)),
            GetModuleHandleW(nullptr),
            nullptr
        );
        if (hwnd == nullptr) {
            return ErrorCode::kOutOfMemory;
        }
        *out_hwnd = hwnd;
        return ErrorCode::kOk;
    }

    void destroy(HWND hwnd) override {
        if (hwnd != nullptr) {
            DestroyWindow(hwnd);
        }
    }

    ErrorCode set_bounds(HWND hwnd, const RECT& rect) override {
        if (hwnd == nullptr) {
            return ErrorCode::kInvalidHandle;
        }
        int w = rect.right - rect.left;
        int h = rect.bottom - rect.top;
        if (!MoveWindow(hwnd, rect.left, rect.top, w, h, TRUE)) {
            return ErrorCode::kInternalError;
        }
        return ErrorCode::kOk;
    }

    ErrorCode get_property(HWND hwnd, const char* property_name, PropertyValue* out) override {
        if (hwnd == nullptr || out == nullptr) {
            return ErrorCode::kInvalidArgument;
        }
        if (strcmp(property_name, "text") == 0) {
            int len = GetWindowTextLengthW(hwnd);
            std::wstring wtext(len + 1, L'\0');
            GetWindowTextW(hwnd, wtext.data(), len + 1);
            out->str_value = _wcstoutf(wtext.c_str());
            out->type = ValueType::kString;
            return ErrorCode::kOk;
        }
        if (strcmp(property_name, "max_length") == 0) {
            out->int_value = static_cast<int>(SendMessageW(hwnd, EM_GETLIMITTEXT, 0, 0));
            out->type = ValueType::kInteger;
            return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }

    ErrorCode set_property(HWND hwnd, const char* property_name, const PropertyValue& value) override {
        if (hwnd == nullptr) {
            return ErrorCode::kInvalidHandle;
        }
        if (strcmp(property_name, "text") == 0) {
            if (value.type != ValueType::kString) return ErrorCode::kTypeMismatch;
            std::wstring wtext = _utf8towc(value.str_value.c_str());
            if (!SetWindowTextW(hwnd, wtext.c_str())) return ErrorCode::kInternalError;
            return ErrorCode::kOk;
        }
        if (strcmp(property_name, "read_only") == 0) {
            bool readonly = (value.type == ValueType::kBool && value.bool_value)
                          || (value.type == ValueType::kInteger && value.int_value != 0);
            SendMessageW(hwnd, EM_SETREADONLY, readonly ? TRUE : FALSE, 0);
            return ErrorCode::kOk;
        }
        if (strcmp(property_name, "max_length") == 0) {
            if (value.type != ValueType::kInteger) return ErrorCode::kTypeMismatch;
            SendMessageW(hwnd, EM_SETLIMITTEXT, static_cast<WPARAM>(value.int_value), 0);
            return ErrorCode::kOk;
        }
        // 以下属性需要重建控件（样式变更）
        static const char* kRequiresRecreate[] = {
            "multiline", "password", "number_only", nullptr
        };
        for (const char** p = kRequiresRecreate; *p != nullptr; ++p) {
            if (strcmp(property_name, *p) == 0) {
                return ErrorCode::kRequiresRecreate;
            }
        }
        if (strcmp(property_name, "disabled") == 0) {
            bool disabled = (value.type == ValueType::kBool && value.bool_value)
                         || (value.type == ValueType::kInteger && value.int_value != 0);
            EnableWindow(hwnd, disabled ? FALSE : TRUE);
            return ErrorCode::kOk;
        }
        return ErrorCode::kPropertyNotFound;
    }

    ErrorCode call_method(HWND hwnd, const char* method_name) override {
        if (hwnd == nullptr) {
            return ErrorCode::kInvalidHandle;
        }
        if (strcmp(method_name, "focus") == 0) {
            SetFocus(hwnd);
            return ErrorCode::kOk;
        }
        if (strcmp(method_name, "select_all") == 0) {
            SendMessageW(hwnd, EM_SETSEL, 0, -1);
            return ErrorCode::kOk;
        }
        return ErrorCode::kMethodNotFound;
    }

private:
    static std::wstring _utf8towc(const char* utf8) {
        if (utf8 == nullptr || utf8[0] == '\0') return std::wstring();
        int len = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, nullptr, 0);
        if (len <= 0) return std::wstring();
        std::wstring result(len, L'\0');
        MultiByteToWideChar(CP_UTF8, 0, utf8, -1, result.data(), len);
        result.pop_back();
        return result;
    }
    static std::string _wcstoutf(const wchar_t* wstr) {
        if (wstr == nullptr || wstr[0] == L'\0') return std::string();
        int len = WideCharToMultiByte(CP_UTF8, 0, wstr, -1, nullptr, 0, nullptr, nullptr);
        if (len <= 0) return std::string();
        std::string result(len, '\0');
        WideCharToMultiByte(CP_UTF8, 0, wstr, -1, result.data(), len, nullptr, nullptr);
        result.pop_back();
        return result;
    }
};

void register_win32_edit_factory() {
    auto* app = Win32Application::instance_ptr();
    if (app != nullptr) {
        app->registry().register_factory(new Win32EditFactory());
    }
}

}  // namespace win32
}  // namespace su
