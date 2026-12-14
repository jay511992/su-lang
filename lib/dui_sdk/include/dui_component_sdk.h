#pragma once

// SuLang DirectUI 组件 SDK：控件基于 duilib（DuiLib::CControlUI），
// 源码组件直接编译进宿主，动态库组件通过稳定 C ABI 交互。
#ifndef _WIN32
#error "SuLang DUI 组件 SDK 仅支持 Windows"
#endif

#include <UIlib.h>

// 勾选框与勾选标记需要亚像素级抗锯齿；GDI 的 RoundRect/Ellipse/LineTo 只有硬边，
// 因此改用随系统提供的 GDI+。gdiplus.lib 已随宿主构建链链接，这里再声明一次，
// 让单独编译该头文件的组件工程也能直接解析符号。
#include <gdiplus.h>

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <vector>

#pragma comment(lib, "gdiplus.lib")

#define SULANG_DUI_COMPONENT_SDK_VERSION 0x00050000u
#define SULANG_DUI_COMPONENT_ABI_VERSION 1u
#define SULANG_DUI_CALL __cdecl

// 组件接口声明宏只为头文件解析器提供稳定锚点，不生成 C++ 成员。
// 元数据注释必须紧贴对应宏。
#define SULANG_DUI_PROPERTY(...)
#define SULANG_DUI_METHOD(...)
#define SULANG_DUI_EVENT(...)

#if defined(SULANG_DUI_COMPONENT_SHARED)
#if defined(SULANG_DUI_COMPONENT_BUILD)
#define SULANG_DUI_COMPONENT_API __declspec(dllexport)
#else
#define SULANG_DUI_COMPONENT_API __declspec(dllimport)
#endif
#else
#define SULANG_DUI_COMPONENT_API
#endif

// 所有跨 DLL 字符串均为 UTF-8，调用方负责保证指针在本次调用期间有效。
extern "C" {

typedef DuiLib::CControlUI* SuDuiComponentHandle;

typedef struct SuDuiComponentInfoV1 {
    const char* key;
    const char* display_name;
    const char* version;
} SuDuiComponentInfoV1;

typedef void (SULANG_DUI_CALL *SuDuiComponentEventSinkV1)(
    SuDuiComponentHandle instance,
    const char* event_key,
    const char* arguments_json,
    void* user_data
);

typedef struct SuDuiComponentApiV1 {
    uint32_t abi_version;
    uint32_t sdk_version;
    const char* library_id;
    const char* library_version;
    uint32_t component_count;
    const SuDuiComponentInfoV1* (SULANG_DUI_CALL *component_info)(uint32_t index);
    SuDuiComponentHandle (SULANG_DUI_CALL *create)(const char* key, DuiLib::CPaintManagerUI* manager);
    int32_t (SULANG_DUI_CALL *set_bounds)(SuDuiComponentHandle instance, int32_t x, int32_t y, int32_t width, int32_t height);
    int32_t (SULANG_DUI_CALL *set_property)(SuDuiComponentHandle instance, const char* name, const char* value_json);
    int32_t (SULANG_DUI_CALL *call_method)(SuDuiComponentHandle instance, const char* name, const char* arguments_json, char* result, size_t result_size);
    int32_t (SULANG_DUI_CALL *set_event_sink)(SuDuiComponentHandle instance, SuDuiComponentEventSinkV1 sink, void* user_data);
    void (SULANG_DUI_CALL *destroy)(SuDuiComponentHandle instance);
} SuDuiComponentApiV1;

typedef const SuDuiComponentApiV1* (SULANG_DUI_CALL *SuDuiGetComponentApiV1)(void);

SULANG_DUI_COMPONENT_API const SuDuiComponentApiV1* SULANG_DUI_CALL SuDuiGetComponentApi();

}

namespace sulang::dui {

inline constexpr int kSuccess = 0;
inline constexpr int kUnsupported = -1;
inline constexpr int kInvalidValue = -2;

// ------------------------------------------------------------------ 编码与 JSON

inline std::wstring utf8_to_wide(const char* text) {
    if (text == nullptr) {
        return {};
    }
    const int length = ::MultiByteToWideChar(CP_UTF8, 0, text, -1, nullptr, 0);
    if (length <= 0) {
        return {};
    }
    std::wstring result(static_cast<size_t>(length - 1), L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, text, -1, result.data(), length);
    return result;
}

inline std::string wide_to_utf8(const wchar_t* text) {
    if (text == nullptr) {
        return {};
    }
    const int length = ::WideCharToMultiByte(CP_UTF8, 0, text, -1, nullptr, 0, nullptr, nullptr);
    if (length <= 0) {
        return {};
    }
    std::string result(static_cast<size_t>(length - 1), '\0');
    ::WideCharToMultiByte(CP_UTF8, 0, text, -1, result.data(), length, nullptr, nullptr);
    return result;
}

// ------------------------------------------------------------------ 控件登记表
//
// 易语言源码里可以直接写 ``编辑框1.内容 ＝ “222”``。SuLang 生成的是自由函数，
// 没有窗口对象，因此由窗口初始化时把控件按名称登记到进程级表里，转换后的语句
// 通过名称查找控件。DUI 只有一个主窗体，重复创建同名控件时后登记者覆盖前者。

inline std::unordered_map<std::wstring, DuiLib::CControlUI*>& control_registry() {
    static std::unordered_map<std::wstring, DuiLib::CControlUI*> controls;
    return controls;
}

inline void register_control(DuiLib::CControlUI* control, const std::wstring& alias = {}) {
    if (control == nullptr) {
        return;
    }
    const std::wstring name = control->GetName().GetData();
    if (!name.empty()) {
        control_registry()[name] = control;
    }
    if (!alias.empty()) {
        control_registry()[alias] = control;
    }
}

inline void unregister_control(DuiLib::CControlUI* control) {
    if (control == nullptr) {
        return;
    }
    for (auto it = control_registry().begin(); it != control_registry().end();) {
        if (it->second == control) {
            it = control_registry().erase(it);
        } else {
            ++it;
        }
    }
}

inline DuiLib::CControlUI* find_control(const std::wstring& name) {
    const auto it = control_registry().find(name);
    return it == control_registry().end() ? nullptr : it->second;
}

inline bool json_bool(const char* value_json, bool& value) {
    if (value_json == nullptr) {
        return false;
    }
    if (std::strcmp(value_json, "true") == 0 || std::strcmp(value_json, "1") == 0) {
        value = true;
        return true;
    }
    if (std::strcmp(value_json, "false") == 0 || std::strcmp(value_json, "0") == 0) {
        value = false;
        return true;
    }
    return false;
}

inline bool json_int(const char* value_json, int& value) {
    if (value_json == nullptr) {
        return false;
    }
    char* end = nullptr;
    const long parsed = std::strtol(value_json, &end, 10);
    if (end == value_json || *end != '\0') {
        return false;
    }
    value = static_cast<int>(parsed);
    return true;
}

inline bool json_string_at(const char*& cursor, std::string& value) {
    if (cursor == nullptr || *cursor != '"') {
        return false;
    }
    ++cursor;
    value.clear();
    while (*cursor != '\0' && *cursor != '"') {
        if (*cursor != '\\') {
            value.push_back(*cursor++);
            continue;
        }
        ++cursor;
        if (*cursor == '\0') {
            return false;
        }
        switch (*cursor) {
        case 'n': value.push_back('\n'); break;
        case 'r': value.push_back('\r'); break;
        case 't': value.push_back('\t'); break;
        case '"': value.push_back('"'); break;
        case '\\': value.push_back('\\'); break;
        default: return false;
        }
        ++cursor;
    }
    if (*cursor != '"') {
        return false;
    }
    ++cursor;
    return true;
}

inline bool json_string(const char* value_json, std::wstring& value) {
    const char* cursor = value_json;
    std::string utf8;
    if (!json_string_at(cursor, utf8) || *cursor != '\0') {
        return false;
    }
    value = utf8_to_wide(utf8.c_str());
    return true;
}

inline void skip_spaces(const char*& cursor) {
    while (*cursor == ' ' || *cursor == '\t' || *cursor == '\r' || *cursor == '\n') {
        ++cursor;
    }
}

inline bool json_string_array(const char* value_json, std::vector<std::wstring>& values) {
    if (value_json == nullptr) {
        return false;
    }
    const char* cursor = value_json;
    skip_spaces(cursor);
    if (*cursor++ != '[') {
        return false;
    }
    values.clear();
    skip_spaces(cursor);
    while (*cursor != ']') {
        std::string utf8;
        if (!json_string_at(cursor, utf8)) {
            return false;
        }
        values.emplace_back(utf8_to_wide(utf8.c_str()));
        skip_spaces(cursor);
        if (*cursor == ',') {
            ++cursor;
            skip_spaces(cursor);
            continue;
        }
        if (*cursor != ']') {
            return false;
        }
    }
    ++cursor;
    skip_spaces(cursor);
    return *cursor == '\0';
}

inline bool json_color(const char* value_json, uint32_t& argb) {
    std::wstring text;
    if (!json_string(value_json, text) || text.size() != 7 || text[0] != L'#') {
        return false;
    }
    wchar_t* end = nullptr;
    const unsigned long rgb = std::wcstoul(text.c_str() + 1, &end, 16);
    if (end == nullptr || *end != L'\0' || rgb > 0xFFFFFFUL) {
        return false;
    }
    argb = 0xFF000000u | rgb;
    return true;
}

inline std::string json_escape(const std::string& value) {
    std::string result;
    for (const char ch : value) {
        switch (ch) {
        case '\\': result += "\\\\"; break;
        case '"': result += "\\\""; break;
        case '\n': result += "\\n"; break;
        case '\r': result += "\\r"; break;
        case '\t': result += "\\t"; break;
        default: result.push_back(ch); break;
        }
    }
    return result;
}

inline std::string json_string_value(const std::wstring& value) {
    return "\"" + json_escape(wide_to_utf8(value.c_str())) + "\"";
}

inline std::wstring color_text(uint32_t argb) {
    wchar_t buffer[16] = {};
    ::swprintf_s(buffer, L"#%08X", argb);
    return buffer;
}

inline int write_result(const char* value_json, char* result, size_t result_size) {
    if (result == nullptr || result_size == 0) {
        return kInvalidValue;
    }
    const char* value = value_json != nullptr ? value_json : "null";
    ::strncpy_s(result, result_size, value, _TRUNCATE);
    return kSuccess;
}

// ------------------------------------------------------------------ 属性与方法

inline std::wstring executable_directory() {
    wchar_t buffer[MAX_PATH * 4] = {};
    const DWORD capacity = static_cast<DWORD>(sizeof(buffer) / sizeof(buffer[0]));
    const DWORD length = ::GetModuleFileNameW(nullptr, buffer, capacity);
    if (length == 0 || length >= capacity) {
        return std::wstring();
    }
    std::wstring path(buffer, length);
    const std::size_t slash = path.find_last_of(L"\\/");
    return slash == std::wstring::npos ? std::wstring() : path.substr(0, slash);
}

// duilib 的 bkimage 只按「资源 → 磁盘文件」两段解析：相对路径会先拼资源目录，
// 失败后再按进程当前目录读取，和 EXE 所在目录不是一回事。图片框属性统一换成
// 绝对路径，设计器写进项目的相对路径与代码里直接赋的相对路径都能显示。
inline std::wstring resolve_image_path(const std::wstring& value) {
    if (value.empty()
        || value.find(L"file=") != std::wstring::npos
        || value.find(L"res=") != std::wstring::npos
        || value.find(L"color=") != std::wstring::npos) {
        return value;
    }
    // 盘符路径、UNC 路径和以斜杠开头的路径已经是绝对路径。
    if (value.find(L':') != std::wstring::npos
        || value.compare(0, 2, L"\\\\") == 0
        || (value[0] == L'/' || value[0] == L'\\')) {
        return value;
    }
    const std::wstring directory = executable_directory();
    if (directory.empty()) {
        return value;
    }
    return directory + L"\\" + value;
}

inline int next_font_id() {
    static int font_id = 1000;
    return ++font_id;
}

inline int apply_font(
    DuiLib::CControlUI& control,
    const std::wstring& family,
    int size_points,
    bool bold,
    bool italic,
    bool underline
) {
    DuiLib::CPaintManagerUI* manager = control.GetManager();
    if (manager == nullptr || family.empty()) {
        return kInvalidValue;
    }
    // duilib 字号是像素高度；SuLang 属性使用磅值，按 96 DPI 换算。
    const int pixels = size_points * 96 / 72;
    const int id = next_font_id();
    manager->AddFont(id, family.c_str(), pixels, bold, underline, italic, true);
    control.SetAttribute(_T("font"), std::to_wstring(id).c_str());
    control.Invalidate();
    return kSuccess;
}

struct FontState final {
    std::wstring family = L"Microsoft YaHei UI";
    int size_points = 9;
    bool bold = false;
    bool italic = false;
    bool underline = false;
};

inline FontState& font_state(const DuiLib::CControlUI& control) {
    // 字体增量属性按控件隔离，UI 线程内使用；控件销毁后可调用 release_control_state。
    static std::unordered_map<const DuiLib::CControlUI*, FontState> states;
    return states[&control];
}

inline void release_control_state(const DuiLib::CControlUI& control) {
    (void)font_state(control);
    // 简化实现：进程生命周期内保留少量字体状态，避免悬挂指针。
}

inline int set_property_json(DuiLib::CControlUI& control, const char* name, const char* value_json) {
    if (name == nullptr) {
        return kInvalidValue;
    }
    if (std::strcmp(name, "text") == 0) {
        std::wstring value;
        if (!json_string(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("text"), value.c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "visible") == 0 || std::strcmp(name, "enabled") == 0) {
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(
            std::strcmp(name, "visible") == 0 ? _T("visible") : _T("enabled"),
            value ? _T("true") : _T("false")
        );
        return kSuccess;
    }
    if (std::strcmp(name, "tab_stop") == 0) {
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("tabstop"), value ? _T("true") : _T("false"));
        return kSuccess;
    }
    if (std::strcmp(name, "text_color") == 0) {
        uint32_t argb = 0;
        if (!json_color(value_json, argb)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("textcolor"), color_text(argb).c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "background_color") == 0) {
        uint32_t argb = 0;
        if (!json_color(value_json, argb)) {
            return kInvalidValue;
        }
        control.SetBkColor(argb);
        control.Invalidate();
        return kSuccess;
    }
    if (std::strcmp(name, "alignment") == 0) {
        std::wstring value;
        if (!json_string(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("align"), value.c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "checked") == 0) {
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("selected"), value ? _T("true") : _T("false"));
        return kSuccess;
    }
    if (std::strcmp(name, "group") == 0) {
        // 单选框按选项组互斥：同名组内只保留一个选中项，由 duilib 的 option group 机制维护。
        std::wstring value;
        if (!json_string(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("group"), value.c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "password") == 0 || std::strcmp(name, "read_only") == 0) {
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(
            std::strcmp(name, "password") == 0 ? _T("password") : _T("readonly"),
            value ? _T("true") : _T("false")
        );
        return kSuccess;
    }
    if (std::strcmp(name, "image") == 0) {
        std::wstring value;
        if (!json_string(value_json, value)) {
            return kInvalidValue;
        }
        const std::wstring image_path = resolve_image_path(value);
        control.SetAttribute(_T("bkimage"), image_path.c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "items") == 0) {
        std::vector<std::wstring> values;
        if (!json_string_array(value_json, values)) {
            return kInvalidValue;
        }
        auto* list = dynamic_cast<DuiLib::CListUI*>(&control);
        auto* combo = dynamic_cast<DuiLib::CComboUI*>(&control);
        if (list == nullptr && combo == nullptr) {
            return kUnsupported;
        }
        DuiLib::CControlUI* owner = combo != nullptr ? static_cast<DuiLib::CControlUI*>(combo) : static_cast<DuiLib::CControlUI*>(list);
        (void)owner;
        if (combo != nullptr) {
            combo->RemoveAll();
        } else {
            list->RemoveAll();
            // duilib 的 CListUI 总是内置一个列表头（CListHeaderUI），即使没有任何列也会占掉
            // 一整行，列表看起来首行空着、条目整体下移一格。内置列表框不分列，压成 0 高即可。
            if (auto* header = list->GetHeader()) {
                header->SetFixedHeight(0);
                header->SetInternVisible(false);
            }
        }
        // 条目行高跟随默认字体度量：固定 24 像素在 150%/200% DPI 下会把文字裁掉半行。
        int item_height = 24;
        if (auto* manager = control.GetManager()) {
            if (auto* info = manager->GetFontInfo(0)) {
                item_height = info->tm.tmHeight + 10;
            }
        }
        if (item_height < 18) {
            item_height = 18;
        }
        if (item_height > 48) {
            item_height = 48;
        }
        for (const auto& text : values) {
            auto* item = new DuiLib::CListLabelElementUI;
            item->SetText(text.c_str());
            item->SetAttribute(_T("height"), std::to_wstring(item_height).c_str());
            if (combo != nullptr) {
                combo->Add(item);
            } else {
                // 列表框条目各自判定 enabled，宿主为禁用态时条目也要禁用（灰字且不可点选）。
                item->SetEnabled(list->IsEnabled());
                list->Add(item);
            }
        }
        return kSuccess;
    }
    if (std::strcmp(name, "current_index") == 0) {
        int index = -1;
        if (!json_int(value_json, index)) {
            return kInvalidValue;
        }
        if (auto* combo = dynamic_cast<DuiLib::CComboUI*>(&control)) {
            combo->SelectItem(index);
            return kSuccess;
        }
        if (auto* list = dynamic_cast<DuiLib::CListUI*>(&control)) {
            list->SelectItem(index);
            return kSuccess;
        }
        return kUnsupported;
    }
    // 字体属性按控件当前值增量应用。
    FontState& font = font_state(control);
    if (std::strcmp(name, "font_family") == 0) {
        std::wstring value;
        if (!json_string(value_json, value) || value.empty()) {
            return kInvalidValue;
        }
        font.family = value;
        return apply_font(control, font.family, font.size_points, font.bold, font.italic, font.underline);
    }
    if (std::strcmp(name, "font_size") == 0) {
        int value = 0;
        if (!json_int(value_json, value) || value < 6 || value > 72) {
            return kInvalidValue;
        }
        font.size_points = value;
        return apply_font(control, font.family, font.size_points, font.bold, font.italic, font.underline);
    }
    if (std::strcmp(name, "font_bold") == 0 || std::strcmp(name, "font_italic") == 0
        || std::strcmp(name, "font_underline") == 0) {
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        if (std::strcmp(name, "font_bold") == 0) {
            font.bold = value;
        } else if (std::strcmp(name, "font_italic") == 0) {
            font.italic = value;
        } else {
            font.underline = value;
        }
        return apply_font(control, font.family, font.size_points, font.bold, font.italic, font.underline);
    }
    return kUnsupported;
}

inline int call_method_json(
    DuiLib::CControlUI& control,
    const char* name,
    const char* arguments_json,
    char* result,
    size_t result_size
) {
    (void)arguments_json;
    if (name == nullptr) {
        return kInvalidValue;
    }
    if (std::strcmp(name, "set_focus") == 0) {
        control.SetFocus();
    } else if (std::strcmp(name, "show") == 0) {
        control.SetVisible(true);
    } else if (std::strcmp(name, "hide") == 0) {
        control.SetVisible(false);
    } else if (std::strcmp(name, "click") == 0) {
        if (control.GetManager() != nullptr) {
            control.GetManager()->SendNotify(&control, DUI_MSGTYPE_CLICK);
        }
    } else if (std::strcmp(name, "toggle") == 0) {
        if (auto* option = dynamic_cast<DuiLib::COptionUI*>(&control)) {
            option->Selected(!option->IsSelected());
        } else {
            return kUnsupported;
        }
    } else if (std::strcmp(name, "clear") == 0) {
        // 列表类控件清空的是条目，文本框清空的是文本。
        if (auto* combo = dynamic_cast<DuiLib::CComboUI*>(&control)) {
            combo->RemoveAll();
        } else if (auto* list = dynamic_cast<DuiLib::CListUI*>(&control)) {
            list->RemoveAll();
        } else {
            control.SetAttribute(_T("text"), _T(""));
        }
    } else if (std::strcmp(name, "select_all") == 0) {
        if (auto* edit = dynamic_cast<DuiLib::CEditUI*>(&control)) {
            edit->SetSelAll();
        } else if (auto* rich = dynamic_cast<DuiLib::CRichEditUI*>(&control)) {
            rich->SetSelAll();
        } else {
            return kUnsupported;
        }
    } else if (std::strcmp(name, "clear_image") == 0) {
        control.SetAttribute(_T("bkimage"), _T(""));
    } else {
        return kUnsupported;
    }
    return write_result("null", result, result_size);
}

// ------------------------------------------------------------------ 事件参数

inline std::string event_arguments_json(DuiLib::TNotifyUI& msg, const char* kind) {
    if (msg.pSender == nullptr || kind == nullptr) {
        return "[]";
    }
    DuiLib::CControlUI& control = *msg.pSender;
    if (std::strcmp(kind, "none") == 0) {
        return "[]";
    }
    if (std::strcmp(kind, "text") == 0) {
        return "[" + json_string_value(control.GetText().GetData()) + "]";
    }
    if (std::strcmp(kind, "selection") == 0) {
        int index = -1;
        std::wstring text;
        if (auto* combo = dynamic_cast<DuiLib::CComboUI*>(&control)) {
            index = combo->GetCurSel();
            text = combo->GetText().GetData();
        } else if (auto* list = dynamic_cast<DuiLib::CListUI*>(&control)) {
            index = list->GetCurSel();
            if (index >= 0) {
                if (auto* item = list->GetItemAt(index)) {
                    text = item->GetText().GetData();
                }
            }
        }
        return "[" + std::to_string(index) + "," + json_string_value(text) + "]";
    }
    // sender：稳定控件名，供子程序识别事件来源。
    return "[" + json_string_value(control.GetName().GetData()) + "]";
}

// ------------------------------------------------------------------ 事件参数读取（保持与 MFC 版一致）

class EventArguments final {
public:
    explicit EventArguments(const char* json) noexcept : json_(json != nullptr ? json : "[]") {}

    std::string string_value(size_t index) const {
        const char* cursor = value_at(index);
        std::string result;
        if (cursor == nullptr || *cursor != '"') {
            return result;
        }
        ++cursor;
        while (*cursor != '\0' && *cursor != '"') {
            if (*cursor != '\\') {
                result.push_back(*cursor++);
                continue;
            }
            ++cursor;
            if (*cursor == '\0') {
                return {};
            }
            switch (*cursor) {
            case 'n': result.push_back('\n'); break;
            case 'r': result.push_back('\r'); break;
            case 't': result.push_back('\t'); break;
            case '"': result.push_back('"'); break;
            case '\\': result.push_back('\\'); break;
            case '/': result.push_back('/'); break;
            default: return {};
            }
            ++cursor;
        }
        return *cursor == '"' ? result : std::string{};
    }

    long long integer_value(size_t index) const noexcept {
        const char* cursor = value_at(index);
        if (cursor == nullptr) {
            return 0;
        }
        char* end = nullptr;
        const long long result = std::strtoll(cursor, &end, 10);
        return end != cursor ? result : 0;
    }

    long double number_value(size_t index) const noexcept {
        const char* cursor = value_at(index);
        if (cursor == nullptr) {
            return 0.0L;
        }
        char* end = nullptr;
        const long double result = std::strtold(cursor, &end);
        return end != cursor ? result : 0.0L;
    }

    bool boolean_value(size_t index) const noexcept {
        const char* cursor = value_at(index);
        return cursor != nullptr && std::strncmp(cursor, "true", 4) == 0;
    }

private:
    static void skip_spaces(const char*& cursor) noexcept {
        while (*cursor == ' ' || *cursor == '\t' || *cursor == '\r' || *cursor == '\n') {
            ++cursor;
        }
    }

    static bool skip_value(const char*& cursor) noexcept {
        skip_spaces(cursor);
        if (*cursor == '"') {
            ++cursor;
            while (*cursor != '\0' && *cursor != '"') {
                if (*cursor++ == '\\' && *cursor != '\0') {
                    ++cursor;
                }
            }
            if (*cursor != '"') {
                return false;
            }
            ++cursor;
            return true;
        }
        const char* start = cursor;
        while (*cursor != '\0' && *cursor != ',' && *cursor != ']') {
            ++cursor;
        }
        return cursor != start;
    }

    const char* value_at(size_t index) const noexcept {
        const char* cursor = json_;
        skip_spaces(cursor);
        if (*cursor++ != '[') {
            return nullptr;
        }
        skip_spaces(cursor);
        for (size_t current = 0; current < index; ++current) {
            if (!skip_value(cursor)) {
                return nullptr;
            }
            skip_spaces(cursor);
            if (*cursor++ != ',') {
                return nullptr;
            }
            skip_spaces(cursor);
        }
        return *cursor == ']' || *cursor == '\0' ? nullptr : cursor;
    }

    const char* json_;
};

// ------------------------------------------------------------------ 自定义控件基类

// 所有 XML 组件都由 ControlFactory 包一层 ComponentControl，事件挂接统一通过这个
// 非模板基类完成：挂接点只关心「能不能收到事件」，不需要为每种控件各写一次强转。
class ComponentEventSource {
public:
    virtual ~ComponentEventSource() = default;

    void set_event_sink(SuDuiComponentEventSinkV1 sink, void* user_data) noexcept {
        event_sink_ = sink;
        event_user_data_ = user_data;
    }

protected:
    SuDuiComponentEventSinkV1 event_sink_ = nullptr;
    void* event_user_data_ = nullptr;
};

template<class BaseControl>
class ComponentControl : public BaseControl, public ComponentEventSource {
public:
    static_assert(std::is_base_of_v<DuiLib::CControlUI, BaseControl>, "组件基类必须派生自 CControlUI");

    virtual int set_property_json(const char* name, const char* value_json) {
        return sulang::dui::set_property_json(*this, name, value_json);
    }

    virtual int call_method_json(
        const char* name,
        const char* arguments_json,
        char* result,
        size_t result_size
    ) {
        return sulang::dui::call_method_json(*this, name, arguments_json, result, result_size);
    }

    // duilib 只通过 CPaintManagerUI::Notify 发送 click/textchanged/itemselect；鼠标按下、
    // 放开、双击、右键、移动、焦点与键盘输入没有 Notify，因此由控件在处理 TEventUI 时
    // 转成同名 SDK 事件键。事件键与 lib/dui_controls/include/*.h 的 @dui_event 保持一致。
    void DoEvent(DuiLib::TEventUI& event) override {
        BaseControl::DoEvent(event);
        dispatch_control_event(event);
    }

protected:
    void emit_event(const char* event_key, const char* arguments_json = "[]") {
        if (this->event_sink_ == nullptr || event_key == nullptr) {
            return;
        }
        this->event_sink_(this, event_key, arguments_json != nullptr ? arguments_json : "[]", this->event_user_data_);
    }

    // 交互事件统一携带发送者名称，与 @dui_event 的 sender 参数一致。
    void emit_named_event(const char* event_key) {
        if (this->event_sink_ == nullptr || event_key == nullptr) {
            return;
        }
        const std::string arguments = "[" + json_string_value(this->GetName().GetData()) + "]";
        this->event_sink_(this, event_key, arguments.c_str(), this->event_user_data_);
    }

    void dispatch_control_event(DuiLib::TEventUI& event) {
        const int type = event.Type;
        if (type > DuiLib::UIEVENT__MOUSEBEGIN && type < DuiLib::UIEVENT__MOUSEEND
            && !this->IsMouseEnabled()) {
            return;
        }
        switch (type) {
        case DuiLib::UIEVENT_BUTTONDOWN: emit_named_event("mouse_left_down"); break;
        case DuiLib::UIEVENT_BUTTONUP: emit_named_event("mouse_left_up"); break;
        case DuiLib::UIEVENT_DBLCLICK: emit_named_event("double_click"); break;
        case DuiLib::UIEVENT_RBUTTONDOWN: emit_named_event("mouse_right_down"); break;
        // duilib 没有 WM_RBUTTONUP 的控件事件；右键抬起由 WM_CONTEXTMENU 承载。
        case DuiLib::UIEVENT_CONTEXTMENU: emit_named_event("mouse_right_up"); break;
        case DuiLib::UIEVENT_MOUSEMOVE: emit_named_event("mouse_move"); break;
        case DuiLib::UIEVENT_SETFOCUS: emit_named_event("focus_in"); break;
        case DuiLib::UIEVENT_KILLFOCUS: emit_named_event("focus_out"); break;
        case DuiLib::UIEVENT_KEYDOWN: emit_named_event("key_down"); break;
        case DuiLib::UIEVENT_KEYUP: emit_named_event("key_up"); break;
        default: break;
        }
    }
};

// ------------------------------------------------------------------ 复选框/单选框默认皮肤

// duilib 的 CCheckBoxUI/COptionUI 只在 XML 配了 normalimage/selectedimage/foreimage 时才画
// 勾选框，没有图片资源就只剩一块背景加文字；复选框/单选框是开箱即用的内置组件，不能要求
// 用户自备图片。这里改用 GDI+ 自绘圆角方框与勾选标记：不依赖图片资源，边缘抗锯齿，颜色随
// 悬停、按下、选中和禁用状态即时变化。GDI+ 初始化失败时退回 GDI 硬边绘制，保证可用。
inline COLORREF option_gdi_color(uint32_t argb) noexcept {
    return RGB((argb >> 16) & 0xFFu, (argb >> 8) & 0xFFu, argb & 0xFFu);
}

inline Gdiplus::Color option_gdiplus_color(uint32_t argb) noexcept {
    return Gdiplus::Color(
        static_cast<BYTE>((argb >> 24) & 0xFFu),
        static_cast<BYTE>((argb >> 16) & 0xFFu),
        static_cast<BYTE>((argb >> 8) & 0xFFu),
        static_cast<BYTE>(argb & 0xFFu)
    );
}

// 进程内只需启动一次；GDI+ 在进程退出时由系统回收，因此不注册 GdiplusShutdown。
inline bool option_gdiplus_ready() noexcept {
    static const bool ready = []() noexcept -> bool {
        Gdiplus::GdiplusStartupInput input;
        ULONG_PTR token = 0;
        return Gdiplus::GdiplusStartup(&token, &input, nullptr) == Gdiplus::Ok;
    }();
    return ready;
}

inline void option_round_rect_path(
    Gdiplus::GraphicsPath& path,
    const Gdiplus::RectF& rc,
    Gdiplus::REAL radius
) {
    const Gdiplus::REAL d = radius * 2.0f;
    path.AddArc(rc.X, rc.Y, d, d, 180.0f, 90.0f);
    path.AddArc(rc.X + rc.Width - d, rc.Y, d, d, 270.0f, 90.0f);
    path.AddArc(rc.X + rc.Width - d, rc.Y + rc.Height - d, d, d, 0.0f, 90.0f);
    path.AddArc(rc.X, rc.Y + rc.Height - d, d, d, 90.0f, 90.0f);
    path.CloseFigure();
}

template<class BaseOption, bool kRound>
class OptionSkinControl final : public ComponentControl<BaseOption> {
public:
    void PaintStatusImage(HDC hDC) override {
        if (hDC == nullptr) {
            return;
        }
        const int height = this->m_rcItem.bottom - this->m_rcItem.top;
        if (height <= 0) {
            return;
        }
        const int box = option_extent();
        const int top = this->m_rcItem.top + (height - box) / 2;
        const RECT box_rect = {this->m_rcItem.left + 1, top, this->m_rcItem.left + 1 + box, top + box};
        const Visual visual = option_visual();
        if (option_gdiplus_ready() && paint_antialiased(hDC, box_rect, visual)) {
            return;
        }
        paint_extent(hDC, box_rect, visual);
    }

    // 文字让出勾选框的位置，等同于原生 option 通过 textpadding 让位的效果。
    void PaintText(HDC hDC) override {
        if (this->m_sText.IsEmpty()) {
            return;
        }
        RECT rc = this->m_rcItem;
        rc.left += option_extent() + 8;
        rc.right -= 2;
        const DWORD color = this->IsEnabled() ? this->GetTextColor() : this->m_pManager->GetDefaultDisabledColor();
        DuiLib::CRenderEngine::DrawText(
            hDC,
            this->m_pManager,
            rc,
            this->m_sText,
            color,
            this->m_iFont,
            DT_SINGLELINE | DT_VCENTER | DT_END_ELLIPSIS
        );
    }

private:
    struct Visual {
        uint32_t border;
        uint32_t fill;
        uint32_t mark;
        bool selected;
    };

    Visual option_visual() const {
        Visual visual = {0xFF9AA5B1u, 0xFFFFFFFFu, 0xFFFFFFFFu, this->IsSelected()};
        const bool enabled = this->IsEnabled();
        const bool hot = (this->m_uButtonState & UISTATE_HOT) != 0;
        const bool pushed = (this->m_uButtonState & UISTATE_PUSHED) != 0;
        if (!enabled) {
            visual.border = 0xFFD8DDE3u;
            visual.fill = visual.selected ? 0xFFC9D4E3u : 0xFFF4F5F7u;
            visual.mark = 0xFFF2F5F9u;
        } else if (visual.selected) {
            visual.border = pushed ? 0xFF245FBBu : 0xFF2F6FD0u;
            visual.fill = visual.border;
            visual.mark = 0xFFFFFFFFu;
        } else if (hot) {
            visual.border = 0xFF2F6FD0u;
            visual.fill = pushed ? 0xFFEAF2FCu : 0xFFFFFFFFu;
        }
        return visual;
    }

    // 抗锯齿绘制：矩形每边内缩半像素，1 像素描边才能落在整像素中心，边缘由 GDI+ 做覆盖率混合。
    bool paint_antialiased(HDC hDC, const RECT& rc, const Visual& visual) const {
        Gdiplus::Graphics graphics(hDC);
        if (graphics.GetLastStatus() != Gdiplus::Ok) {
            return false;
        }
        graphics.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        graphics.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHalf);
        graphics.SetCompositingMode(Gdiplus::CompositingModeSourceOver);

        // 描边中心落在整像素的中心（x + 0.5）上，1 像素宽的线正好覆盖一整列像素，
        // 边缘只在圆角处做抗锯齿混合；否则描边会被摊到两列像素上，线条发灰发虚。
        const Gdiplus::RectF box(
            static_cast<Gdiplus::REAL>(rc.left) + 0.5f,
            static_cast<Gdiplus::REAL>(rc.top) + 0.5f,
            static_cast<Gdiplus::REAL>(rc.right - rc.left) - 1.0f,
            static_cast<Gdiplus::REAL>(rc.bottom - rc.top) - 1.0f
        );
        if (box.Width <= 0.0f || box.Height <= 0.0f) {
            return true;
        }

        Gdiplus::Pen pen(option_gdiplus_color(visual.border), 1.0f);
        pen.SetAlignment(Gdiplus::PenAlignmentCenter);
        Gdiplus::SolidBrush brush(option_gdiplus_color(visual.fill));
        if constexpr (kRound) {
            graphics.FillEllipse(&brush, box);
            graphics.DrawEllipse(&pen, box);
        } else {
            Gdiplus::GraphicsPath path;
            option_round_rect_path(path, box, 3.0f);
            graphics.FillPath(&brush, &path);
            graphics.DrawPath(&pen, &path);
        }

        if (!visual.selected) {
            return true;
        }
        if constexpr (kRound) {
            const Gdiplus::REAL radius = box.Width / 4.0f;
            const Gdiplus::REAL center_x = box.X + box.Width / 2.0f;
            const Gdiplus::REAL center_y = box.Y + box.Height / 2.0f;
            Gdiplus::SolidBrush dot(option_gdiplus_color(visual.mark));
            graphics.FillEllipse(&dot, center_x - radius, center_y - radius, radius * 2.0f, radius * 2.0f);
        } else {
            const Gdiplus::PointF points[3] = {
                {box.X + box.Width * 0.28f, box.Y + box.Height * 0.50f},
                {box.X + box.Width * 0.45f, box.Y + box.Height * 0.68f},
                {box.X + box.Width * 0.74f, box.Y + box.Height * 0.31f},
            };
            const Gdiplus::REAL width = box.Height >= 14.0f ? 2.0f : 1.0f;
            Gdiplus::Pen mark_pen(option_gdiplus_color(visual.mark), width);
            mark_pen.SetLineJoin(Gdiplus::LineJoinRound);
            graphics.DrawLines(&mark_pen, points, 3);
        }
        return true;
    }

    // GDI 兜底：GDI+ 不可用时仍要画出可辨认的勾选框（无抗锯齿）。
    void paint_extent(HDC hDC, const RECT& rc, const Visual& visual) const {
        HBRUSH brush = ::CreateSolidBrush(option_gdi_color(visual.fill));
        HPEN pen = ::CreatePen(PS_SOLID, 1, option_gdi_color(visual.border));
        const HGDIOBJ old_brush = ::SelectObject(hDC, brush);
        const HGDIOBJ old_pen = ::SelectObject(hDC, pen);
        if constexpr (kRound) {
            ::Ellipse(hDC, rc.left, rc.top, rc.right, rc.bottom);
        } else {
            ::RoundRect(hDC, rc.left, rc.top, rc.right, rc.bottom, 6, 6);
        }
        ::SelectObject(hDC, old_pen);
        ::SelectObject(hDC, old_brush);
        ::DeleteObject(pen);
        ::DeleteObject(brush);

        if (!visual.selected) {
            return;
        }
        if constexpr (kRound) {
            HBRUSH dot = ::CreateSolidBrush(option_gdi_color(visual.mark));
            const HGDIOBJ old_dot = ::SelectObject(hDC, dot);
            const int radius = (rc.right - rc.left) / 4;
            const int center_x = (rc.left + rc.right) / 2;
            const int center_y = (rc.top + rc.bottom) / 2;
            ::Ellipse(hDC, center_x - radius, center_y - radius, center_x + radius, center_y + radius);
            ::SelectObject(hDC, old_dot);
            ::DeleteObject(dot);
            return;
        }
        const int box = rc.right - rc.left;
        const int width = box >= 14 ? 2 : 1;
        HPEN mark_pen = ::CreatePen(PS_SOLID, width, option_gdi_color(visual.mark));
        const HGDIOBJ old_mark_pen = ::SelectObject(hDC, mark_pen);
        ::MoveToEx(hDC, rc.left + box * 28 / 100, rc.top + box * 50 / 100, nullptr);
        ::LineTo(hDC, rc.left + box * 45 / 100, rc.top + box * 68 / 100);
        ::LineTo(hDC, rc.left + box * 74 / 100, rc.top + box * 31 / 100);
        ::SelectObject(hDC, old_mark_pen);
        ::DeleteObject(mark_pen);
    }

    // 勾选框边长跟随控件高度（26 逻辑像素高时约 18 像素）；高 DPI 下 rcItem 已放大，随之等比。
    int option_extent() const {
        int size = (this->m_rcItem.bottom - this->m_rcItem.top) - 8;
        if (size > 18) {
            size = 18;
        }
        if (size < 9) {
            size = 9;
        }
        return size;
    }
};

// ------------------------------------------------------------------ 组合框默认皮肤

// duilib 的 CComboUI 只在配置了 normalimage 皮肤时随图片一起画下拉箭头，内置组件不带
// 图片资源，运行态的组合框就和编辑框长得一样，用户看不出它还能下拉。这里在右侧自绘一个
// 抗锯齿下箭头；控件自带 bkimage 皮肤时保留皮肤自带的箭头，不再覆盖。
class ComboSkinControl final : public ComponentControl<DuiLib::CComboUI> {
public:
    void PaintStatusImage(HDC hDC) override {
        DuiLib::CComboUI::PaintStatusImage(hDC);
        paint_drop_arrow(hDC);
    }

    // duilib 的 CComboUI::PaintText 直接用条目颜色，禁用态正文和正常态一样黑；
    // 这里在禁用态临时把条目文字色换成灰，与按钮/编辑框的禁用观感一致。
    void PaintText(HDC hDC) override {
        if ((m_uButtonState & UISTATE_DISABLED) == 0) {
            DuiLib::CComboUI::PaintText(hDC);
            return;
        }
        const DWORD saved_text = m_ListInfo.dwTextColor;
        const DWORD saved_selected = m_ListInfo.dwSelectedTextColor;
        const DWORD disabled_color = 0xFF9AA5B1u;
        m_ListInfo.dwTextColor = disabled_color;
        m_ListInfo.dwSelectedTextColor = disabled_color;
        DuiLib::CComboUI::PaintText(hDC);
        m_ListInfo.dwTextColor = saved_text;
        m_ListInfo.dwSelectedTextColor = saved_selected;
    }

private:
    void paint_drop_arrow(HDC hDC) {
        const RECT rc = this->m_rcItem;
        if (rc.right - rc.left < 48 || rc.bottom - rc.top < 16) {
            return;
        }
        const LPCTSTR skin = this->GetBkImage();
        if (skin != nullptr && skin[0] != _T('\0')) {
            return;
        }
        if (!option_gdiplus_ready()) {
            return;
        }
        Gdiplus::Graphics graphics(hDC);
        if (graphics.GetLastStatus() != Gdiplus::Ok) {
            return;
        }
        graphics.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        graphics.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHalf);

        uint32_t color = 0xFF5A6472u;
        if ((this->m_uButtonState & UISTATE_DISABLED) != 0) {
            color = 0xFFB4BCC6u;
        } else if ((this->m_uButtonState & UISTATE_PUSHED) != 0) {
            color = 0xFF245FBBu;
        } else if ((this->m_uButtonState & UISTATE_HOT) != 0) {
            color = 0xFF2F6FD0u;
        }
        const Gdiplus::REAL center_x = static_cast<Gdiplus::REAL>(rc.right) - 13.0f;
        const Gdiplus::REAL center_y =
            (static_cast<Gdiplus::REAL>(rc.top) + static_cast<Gdiplus::REAL>(rc.bottom)) / 2.0f;
        const Gdiplus::PointF points[3] = {
            {center_x - 4.5f, center_y - 2.0f},
            {center_x, center_y + 2.5f},
            {center_x + 4.5f, center_y - 2.0f},
        };
        Gdiplus::Pen pen(option_gdiplus_color(color), 1.6f);
        pen.SetLineJoin(Gdiplus::LineJoinRound);
        graphics.DrawLines(&pen, points, 3);
    }
};

class ListSkinControl final : public ComponentControl<DuiLib::CListUI> {
public:
    void SetEnabled(bool bEnable = true) override {
        DuiLib::CListUI::SetEnabled(bEnable);
        sync_item_enabled(bEnable);
    }

    void SetAttribute(LPCTSTR pstrName, LPCTSTR pstrValue) override {
        DuiLib::CListUI::SetAttribute(pstrName, pstrValue);
        // XML 的 enabled="false" 可能在条目已 Add 之后才送到，补一次同步。
        if (pstrName != nullptr && _tcsicmp(pstrName, _T("enabled")) == 0) {
            sync_item_enabled(this->IsEnabled());
        }
    }

private:
    // duilib 的列表条目各自判定自己的 IsEnabled()：宿主禁用但条目仍启用时点击照样能
    // 选中（禁用形同虚设），文字也不会变灰。把宿主状态同步到每个条目。
    void sync_item_enabled(bool bEnable) {
        const int count = this->GetCount();
        for (int index = 0; index < count; ++index) {
            if (auto* item = this->GetItemAt(index)) {
                item->SetEnabled(bEnable);
            }
        }
    }
};

// ------------------------------------------------------------------ XML 控件工厂与事件挂接

// XML 控件由 CDialogBuilder 询问本工厂创建，原生控件不会转发鼠标/键盘/焦点事件；
// 工厂为内置组件返回可转发的包装控件（复选框/单选框/组合框/列表框另有自绘子类），
// Container、Window 等返回 nullptr 交回 duilib 内置实现。
class ControlFactory final : public DuiLib::IDialogBuilderCallback {
public:
    DuiLib::CControlUI* CreateControl(LPCTSTR pstrClass) override {
        if (pstrClass == nullptr) {
            return nullptr;
        }
        if (_tcsicmp(pstrClass, _T("Button")) == 0) {
            return new ComponentControl<DuiLib::CButtonUI>();
        }
        if (_tcsicmp(pstrClass, _T("CheckBox")) == 0) {
            return new OptionSkinControl<DuiLib::CCheckBoxUI, false>();
        }
        if (_tcsicmp(pstrClass, _T("Option")) == 0) {
            return new OptionSkinControl<DuiLib::COptionUI, true>();
        }
        if (_tcsicmp(pstrClass, _T("Combo")) == 0) {
            return new ComboSkinControl();
        }
        if (_tcsicmp(pstrClass, _T("List")) == 0) {
            return new ListSkinControl();
        }
        if (_tcsicmp(pstrClass, _T("Label")) == 0) {
            return new ComponentControl<DuiLib::CLabelUI>();
        }
        if (_tcsicmp(pstrClass, _T("Edit")) == 0) {
            return new ComponentControl<DuiLib::CEditUI>();
        }
        if (_tcsicmp(pstrClass, _T("RichEdit")) == 0) {
            return new ComponentControl<DuiLib::CRichEditUI>();
        }
        return nullptr;
    }
};

inline bool attach_event_sink(
    DuiLib::CControlUI* control,
    SuDuiComponentEventSinkV1 sink,
    void* user_data
) {
    if (control == nullptr || sink == nullptr) {
        return false;
    }
    if (auto* source = dynamic_cast<ComponentEventSource*>(control)) {
        source->set_event_sink(sink, user_data);
        return true;
    }
    return false;
}

}  // namespace sulang::dui
