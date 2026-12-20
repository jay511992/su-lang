/**
 * @file button.cpp
 * SuWin32Button 工厂实现 — 封装 CreateWindowExW "BUTTON" 类。
 *
 * 关键点：
 * - button_type 映射 BS_DEFPUSHBUTTON vs BS_PUSHBUTTON
 * - 文本通过 SetWindowTextW 设置
 * - 通知路由：BN_CLICKED → click 事件（在 EventDispatcher 中）
 * - 禁止态：EnableWindow
 */

#include "button.h"

#include <su_win32_sdk.h>
#include <windows.h>

namespace su {
namespace win32 {

/**
 * @class Win32ButtonFactory
 * 按钮工厂实现 — 负责创建、销毁和属性读写。
 */
class Win32ButtonFactory final : public ISuWin32ComponentFactory {
public:
    const char* factory_key() const override { return "button"; }

    ErrorCode create(HWND parent_hwnd, int component_id, HWND* out_hwnd, const ControlStyle& options) override {
        if (out_hwnd == nullptr || parent_hwnd == nullptr) {
            return ErrorCode::kInvalidArgument;
        }

        // 样式：默认 BS_PUSHBUTTON，扩展样式 WS_EX_STATICEDGE（可选，提升按钮质感）
        DWORD style = WS_CHILD | WS_VISIBLE | (options.default_button ? BS_DEFPUSHBUTTON : BS_PUSHBUTTON) | BS_NOTIFY | WS_TABSTOP;
        DWORD ex_style = 0;

        HWND hwnd = CreateWindowExW(
            ex_style,
            L"BUTTON",
            L"",             // 初始文本为空，由代码生成器通过 set_property 设置
            style,
            0, 0, 100, 30,   // 初始边界，后续 set_property("bounds") 覆盖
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
        // rect.left/top 是客户区起点，width = right-left，height = bottom-top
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
            // 读取按钮文本到 wstring，再转 UTF-8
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
        if (hwnd == nullptr) {
            return ErrorCode::kInvalidHandle;
        }
        if (strcmp(property_name, "text") == 0) {
            if (value.type != ValueType::kString) {
                return ErrorCode::kTypeMismatch;
            }
            std::wstring wtext = _utf8towc(value.str_value.c_str());
            if (!SetWindowTextW(hwnd, wtext.c_str())) {
                return ErrorCode::kInternalError;
            }
            return ErrorCode::kOk;
        }
        if (strcmp(property_name, "button_type") == 0) {
            // 样式变更 — 需要重建，返回提示
            return ErrorCode::kRequiresRecreate;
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
        if (strcmp(method_name, "click") == 0) {
            // 发送 BN_CLICKED — 低 16 位是控件 ID，高 16 位是 BN_CLICKED
            DWORD control_id = GetDlgCtrlID(hwnd);
            SendMessageW(GetParent(hwnd), WM_COMMAND,
                         MAKELONG(control_id, BN_CLICKED),
                         reinterpret_cast<LPARAM>(hwnd));
            return ErrorCode::kOk;
        }
        return ErrorCode::kMethodNotFound;
    }

private:
    // UTF-8 → UTF-16
    static std::wstring _utf8towc(const char* utf8) {
        if (utf8 == nullptr || utf8[0] == '\0') {
            return std::wstring();
        }
        int len = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, nullptr, 0);
        if (len <= 0) return std::wstring();
        std::wstring result(len, L'\0');
        MultiByteToWideChar(CP_UTF8, 0, utf8, -1, result.data(), len);
        result.pop_back();
        return result;
    }

    // UTF-16 → UTF-8
    static std::string _wcstoutf(const wchar_t* wstr) {
        if (wstr == nullptr || wstr[0] == L'\0') {
            return std::string();
        }
        int len = WideCharToMultiByte(CP_UTF8, 0, wstr, -1, nullptr, 0, nullptr, nullptr);
        if (len <= 0) return std::string();
        std::string result(len, '\0');
        WideCharToMultiByte(CP_UTF8, 0, wstr, -1, result.data(), len, nullptr, nullptr);
        result.pop_back();
        return result;
    }
};

// ---- 自动注册 --------------------------------------------------------------

// 应用初始化时调用 Win32Application::instance()->registry().register_factory(...)
// 这里提供一个便捷函数让生成代码可以调用
void register_win32_button_factory() {
    auto* app = Win32Application::instance_ptr();
    if (app != nullptr) {
        app->registry().register_factory(new Win32ButtonFactory());
    }
}

}  // namespace win32
}  // namespace su
