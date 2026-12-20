#pragma once

// SuLang DirectUI 组件 SDK：控件基于 duilib（DuiLib::CControlUI），
// 源码组件直接编译进宿主，动态库组件通过稳定 C ABI 交互。
#ifndef _WIN32
#error "SuLang DUI 组件 SDK 仅支持 Windows"
#endif

#include <UIlib.h>
#include "dui_cursor.h"
#include "dui_edit_input.h"
#include "dui_font.h"
#include "dui_grid_data.h"

// 勾选框与勾选标记需要亚像素级抗锯齿；GDI 的 RoundRect/Ellipse/LineTo 只有硬边，
// 因此改用随系统提供的 GDI+。gdiplus.lib 已随宿主构建链链接，这里再声明一次，
// 让单独编译该头文件的组件工程也能直接解析符号。
#include <gdiplus.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <windowsx.h>

#include <algorithm>
#include <climits>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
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
    std::wstring result(static_cast<size_t>(length), L'\0');
    if (!::MultiByteToWideChar(CP_UTF8, 0, text, -1, result.data(), length)) return {};
    result.pop_back();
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
    std::string result(static_cast<size_t>(length), '\0');
    if (!::WideCharToMultiByte(CP_UTF8, 0, text, -1, result.data(), length, nullptr, nullptr)) return {};
    result.pop_back();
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

class GridBinding {
public:
    virtual ~GridBinding() = default;
    virtual void refresh_grid_binding() = 0;
};

inline void refresh_grid_bindings() {
    std::vector<std::wstring> names;
    for (const auto& [name, control] : control_registry()) {
        if (name == control->GetName().GetData() && dynamic_cast<GridBinding*>(control)) names.push_back(name);
    }
    // 刷新正文可能同步触发内容事件，回调可以改变控件注册表。
    for (const auto& name : names) {
        if (auto* binding = dynamic_cast<GridBinding*>(find_control(name))) binding->refresh_grid_binding();
    }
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

inline bool json_integer_array(const char* cursor, std::vector<int>& values) {
    skip_spaces(cursor);
    if (*cursor++ != '[') return false;
    skip_spaces(cursor);
    if (*cursor != ']') {
        while (true) {
            char* end = nullptr;
            const long number = std::strtol(cursor, &end, 10);
            if (end == cursor) return false;
            values.push_back(static_cast<int>(number));
            cursor = end;
            skip_spaces(cursor);
            if (*cursor != ',') break;
            ++cursor;
        }
    }
    if (*cursor++ != ']') return false;
    skip_spaces(cursor);
    return *cursor == '\0';
}

inline bool json_color(const char* value_json, uint32_t& argb) {
    int colorref = 0;
    if (json_int(value_json, colorref)) {
        if (colorref == -16777216) {
            argb = 0;
            return true;
        }
        if (colorref < 0 || colorref > 0xffffff) return false;
        const auto value = static_cast<uint32_t>(colorref);
        argb = 0xff000000u | ((value & 0xffu) << 16) | (value & 0xff00u) | ((value >> 16) & 0xffu);
        return true;
    }
    std::wstring text;
    if (!json_string(value_json, text)) return false;
    if (_wcsicmp(text.c_str(), L"transparent") == 0) {
        argb = 0;
        return true;
    }
    if ((text.size() != 7 && text.size() != 9) || text[0] != L'#'
        || text.find_first_not_of(L"0123456789abcdefABCDEF", 1) != std::wstring::npos) {
        return false;
    }
    const auto color = static_cast<uint32_t>(std::wcstoul(text.c_str() + 1, nullptr, 16));
    // color_text 返回 ARGB，旧工程里也有 RGB 格式，读回的颜色应能直接写回。
    argb = text.size() == 9 ? color : 0xFF000000u | color;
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

struct FontState final {
    SuDuiFont value;
    int id = 0;
};

inline auto& font_states() {
    static std::unordered_map<const DuiLib::CControlUI*, FontState> states;
    return states;
}

inline SuDuiFont component_font(const DuiLib::CControlUI& control) {
    const auto& states = font_states();
    const auto found = states.find(&control);
    if (found != states.end()) return found->second.value;
    SuDuiFont value;
    value.family = "Microsoft YaHei UI";
    return value;
}

inline bool is_font_property(const char* name) {
    return std::strcmp(name, "font_family") == 0 || std::strcmp(name, "font_size") == 0
        || std::strcmp(name, "font_angle") == 0 || std::strcmp(name, "font_bold") == 0
        || std::strcmp(name, "font_italic") == 0 || std::strcmp(name, "font_underline") == 0
        || std::strcmp(name, "font_strike_out") == 0;
}

inline int apply_font(DuiLib::CControlUI& control, const SuDuiFont& value) {
    auto* manager = control.GetManager();
    const auto family = utf8_to_wide(value.family.c_str());
    if (!manager || family.empty() || family.size() >= LF_FACESIZE || value.point_size < 1 || value.point_size > 1638) {
        return kInvalidValue;
    }
    LOGFONTW font{};
#ifdef SULANG_DESIGNER_DPI
    const int dpi = SULANG_DESIGNER_DPI;
#else
    const int dpi = manager->GetPaintDC() ? ::GetDeviceCaps(manager->GetPaintDC(), LOGPIXELSY) : 96;
#endif
    font.lfHeight = -(std::max)(1, ::MulDiv(value.point_size, dpi, 72));
    font.lfEscapement = font.lfOrientation = value.angle % 3600;
    font.lfWeight = value.bold ? FW_BOLD : FW_NORMAL;
    font.lfItalic = value.italic;
    font.lfUnderline = value.underline;
    font.lfStrikeOut = value.strike_out;
    font.lfCharSet = DEFAULT_CHARSET;
    ::wcscpy_s(font.lfFaceName, family.c_str());
    auto& states = font_states();
    const int id = next_font_id();
    const HFONT handle = manager->AddFont(id, font, true);
    if (!handle) return kInvalidValue;
    const auto previous = states.find(&control);
    const int previous_id = previous == states.end() ? 0 : previous->second.id;
    states[&control] = {value, id};
    control.SetAttribute(L"font", std::to_wstring(id).c_str());
    if (auto* edit = dynamic_cast<DuiLib::CEditUI*>(&control)) {
        if (const HWND window = edit->GetNativeEditHWND()) {
            ::SendMessageW(window, WM_SETFONT, reinterpret_cast<WPARAM>(handle), TRUE);
        }
    }
    if (auto* rich = dynamic_cast<DuiLib::CRichEditUI*>(&control)) {
        CHARFORMAT2 format{};
        format.cbSize = sizeof(format);
        format.dwMask = CFM_STRIKEOUT;
        format.dwEffects = value.strike_out ? CFE_STRIKEOUT : 0;
        rich->TxSendMessage(EM_SETCHARFORMAT, SCF_ALL, reinterpret_cast<LPARAM>(&format), nullptr);
    }
    if (previous_id) manager->RemoveFont(previous_id, true);
    control.Invalidate();
    return kSuccess;
}

inline void release_control_state(const DuiLib::CControlUI& control) {
    auto& states = font_states();
    if (const auto found = states.find(&control); found != states.end()) {
        if (auto* manager = control.GetManager()) manager->RemoveFont(found->second.id, true);
        states.erase(found);
    }
}

// 范围统一保留真实端点，原生滑块和滚动条内部只处理有限的非负位置。
// 这也避免 duilib 在长范围上以 int 计算像素乘积时溢出。
class RangeState {
public:
    int minimum = 0;
    int maximum = 100;
    int line_step = 1;
    int page_step = 10;
    bool track_drag = true;
    bool segmented = false;
    DWORD fill_color = 0xFF2D7DD2;

    int ticks() const {
        return static_cast<int>((std::clamp)(static_cast<int64_t>(maximum) - minimum, int64_t{0}, int64_t{10000}));
    }
    int to_position(int value) const {
        if (maximum == minimum) return 0;
        const auto offset = static_cast<int64_t>((std::clamp)(value, minimum, maximum)) - minimum;
        return static_cast<int>((offset * ticks() + (static_cast<int64_t>(maximum) - minimum) / 2)
                                / (static_cast<int64_t>(maximum) - minimum));
    }
    int from_position(int position) const {
        if (ticks() == 0) return minimum;
        return static_cast<int>(minimum + ((static_cast<int64_t>(maximum) - minimum) * (std::clamp)(position, 0, ticks())
                                + ticks() / 2) / ticks());
    }
    int step_to_position(int step) const {
        const auto span = static_cast<int64_t>(maximum) - minimum;
        return span == 0 ? 1 : static_cast<int>((std::clamp)(
            (static_cast<int64_t>(step) * ticks() + span / 2) / span, int64_t{1}, static_cast<int64_t>(ticks())));
    }
    int stepped_value(int current, int delta) const {
        return static_cast<int>((std::clamp)(static_cast<int64_t>(current) + delta,
            static_cast<int64_t>(minimum), static_cast<int64_t>(maximum)));
    }
    void set_minimum(int value) {
        minimum = value;
        maximum = (std::max)(minimum, maximum);
    }
    void set_maximum(int value) {
        maximum = (std::max)(minimum, value);
    }
    virtual int value() const = 0;
    virtual void set_value(int value) = 0;
    virtual void set_orientation(bool horizontal) = 0;
    virtual ~RangeState() = default;
};

// 扩展控件复用设计期属性和运行期调用的同一条分发路径。
class ExtendedControl {
public:
    virtual ~ExtendedControl() = default;
    virtual int set_extended_property(const char*, const char*) { return kUnsupported; }
    virtual int call_extended_method(const char*, const char*) { return kUnsupported; }
    virtual int call_extended_method(const char* name, const char* json, std::string& result) {
        result = "null";
        return call_extended_method(name, json);
    }
    virtual bool extended_integer(const char*, int&) const { return false; }
    virtual bool extended_text(const char*, std::wstring&) const { return false; }
    virtual bool extended_bool(const char*, bool&) const { return false; }
    virtual bool extended_strings(std::vector<std::wstring>&) const { return false; }
};

// 窗体模型和 duilib 浮动子控件采用不同的坐标基准。
inline bool component_geometry(const DuiLib::CControlUI& control, const char* name, int& result) {
    const RECT rc = control.GetPos();
    const auto* parent = control.GetParent();
    if (std::strcmp(name, "left") == 0) result = rc.left - (parent ? parent->GetPos().left : 0);
    else if (std::strcmp(name, "top") == 0) result = rc.top - (parent ? parent->GetPos().top : 0);
    else if (std::strcmp(name, "width") == 0) result = rc.right - rc.left;
    else if (std::strcmp(name, "height") == 0) result = rc.bottom - rc.top;
    else return false;
    return true;
}

inline bool get_range_integer(DuiLib::CControlUI& control, const char* name, int& result) {
    if (name == nullptr) return false;
    if (component_geometry(control, name, result)) return true;
    if (std::strcmp(name, "tab_order") == 0) {
        const auto text = control.GetCustomAttribute(_T("su_tab_order"));
        result = text ? _ttoi(text) : 0;
        return true;
    }
    if (auto* extended = dynamic_cast<ExtendedControl*>(&control)) {
        if (extended->extended_integer(name, result)) return true;
    }
    if (std::strcmp(name, "font_size") == 0 || std::strcmp(name, "font_angle") == 0) {
        const auto font = component_font(control);
        result = std::strcmp(name, "font_size") == 0 ? font.point_size : font.angle;
        return true;
    }
    if (const auto* label = dynamic_cast<DuiLib::CLabelUI*>(&control)) {
        const UINT style = label->GetTextStyle();
        if (std::strcmp(name, "alignment") == 0) {
            result = style & DT_RIGHT ? 2 : style & DT_CENTER ? 1 : 0;
            return true;
        }
        if (std::strcmp(name, "vertical_alignment") == 0) {
            result = style & DT_BOTTOM ? 2 : style & DT_VCENTER ? 1 : 0;
            return true;
        }
    }
    if (std::strcmp(name, "background_color") == 0 || std::strcmp(name, "text_color") == 0) {
        DWORD color = control.GetBkColor();
        if (std::strcmp(name, "text_color") == 0) {
            const auto* label = dynamic_cast<DuiLib::CLabelUI*>(&control);
            if (!label) return false;
            color = label->GetTextColor();
        }
        result = color ? static_cast<int>(RGB((color >> 16) & 255, (color >> 8) & 255, color & 255)) : -16777216;
        return true;
    }
    auto* range = dynamic_cast<RangeState*>(&control);
    if (range == nullptr) return false;
    if (std::strcmp(name, "minimum") == 0) result = range->minimum;
    else if (std::strcmp(name, "maximum") == 0) result = range->maximum;
    else if (std::strcmp(name, "value") == 0) result = range->value();
    else if (std::strcmp(name, "page_step") == 0) result = range->page_step;
    else if (std::strcmp(name, "line_step") == 0) result = range->line_step;
    else if (std::strcmp(name, "orientation") == 0) {
        auto* progress = dynamic_cast<DuiLib::CProgressUI*>(&control);
        if (!progress) return false;
        result = progress->IsHorizontal() ? 0 : 1;
    } else if (std::strcmp(name, "draw_mode") == 0) result = range->segmented ? 0 : 1;
    else return false;
    return true;
}

inline bool get_component_strings(DuiLib::CControlUI& control, std::vector<std::wstring>& values) {
    if (const auto* extended = dynamic_cast<ExtendedControl*>(&control)) {
        if (extended->extended_strings(values)) return true;
    }
    const auto collect = [&values](auto& list) {
        for (int i = 0; i < list.GetCount(); ++i) values.emplace_back(list.GetItemAt(i)->GetText().GetData());
        return true;
    };
    if (auto* combo = dynamic_cast<DuiLib::CComboUI*>(&control)) return collect(*combo);
    if (auto* list = dynamic_cast<DuiLib::CListUI*>(&control)) return collect(*list);
    return false;
}

inline DWORD component_color(DuiLib::CControlUI& control, const char* name) {
    if (std::strcmp(name, "fill_color") == 0) {
        if (auto* range = dynamic_cast<RangeState*>(&control)) return range->fill_color;
    } else if (std::strcmp(name, "text_color") == 0) {
        if (auto* rich = dynamic_cast<DuiLib::CRichEditUI*>(&control)) return rich->GetTextColor();
        if (auto* label = dynamic_cast<DuiLib::CLabelUI*>(&control)) return label->GetTextColor();
    } else if (std::strcmp(name, "background_color") == 0) {
        return control.GetBkColor();
    }
    return 0;
}

class ListSkinControl;

class ComponentCursorSource {
public:
    virtual ~ComponentCursorSource() = default;
    ComponentCursor& component_cursor() { return cursor_; }
    const ComponentCursor& component_cursor() const { return cursor_; }
    void set_tab_stop(bool enabled) { tab_stop_ = enabled ? 1 : 0; }
    void set_arrow_focus(bool enabled) { arrow_focus_ = enabled; }

    UINT focus_flags(UINT flags) const {
        if (tab_stop_ == 0) flags &= ~UIFLAG_TABSTOP;
        else if (tab_stop_ == 1) flags |= UIFLAG_TABSTOP;
        return flags | (arrow_focus_ ? UIFLAG_ARROWFOCUS : 0);
    }

private:
    ComponentCursor cursor_;
    int tab_stop_ = -1;
    bool arrow_focus_ = false;
};

class ComponentListItem final : public DuiLib::CListLabelElementUI {
public:
    UINT GetControlFlags() const override {
        const auto* owner = dynamic_cast<const ComponentCursorSource*>(m_pOwner);
        return DuiLib::CListLabelElementUI::GetControlFlags()
            | (IsEnabled() && IsMouseEnabled() && owner && owner->component_cursor().has_cursor()
                ? UIFLAG_SETCURSOR : 0);
    }

    bool set_multi_selected(bool selected) {
        if (m_bSelected == selected) return false;
        m_bSelected = selected;
        Invalidate();
        return true;
    }

    bool DoPaint(HDC dc, const RECT& paint, DuiLib::CControlUI* stop) override {
        const bool painted = DuiLib::CListLabelElementUI::DoPaint(dc, paint, stop);
        if (painted && IsFocused() && IsEnabled() && IsMouseEnabled()) {
            RECT outline = GetPos();
            ::InflateRect(&outline, -1, -1);
            if (!::IsRectEmpty(&outline)) ::DrawFocusRect(dc, &outline);
        }
        return painted;
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        if (event.Type == DuiLib::UIEVENT_SETCURSOR && IsEnabled() && IsMouseEnabled()) {
            if (auto* owner = dynamic_cast<ComponentCursorSource*>(m_pOwner);
                owner && owner->component_cursor().apply()) return;
        }
        if (process_list_input(event)) return;
        DuiLib::CListLabelElementUI::DoEvent(event);
    }

    int value = 0;

private:
    bool process_list_input(DuiLib::TEventUI& event);
};

inline int set_common_property_json(DuiLib::CControlUI& control, const char* name, const char* json) {
    if (std::strcmp(name, "mouse_pointer") == 0) {
        auto* source = dynamic_cast<ComponentCursorSource*>(&control);
        if (!source) return kUnsupported;
        std::wstring value;
        return json_string(json, value) && source->component_cursor().assign_base64(value) ? kSuccess : kInvalidValue;
    }
    if (std::strcmp(name, "tag") == 0 || std::strcmp(name, "remark") == 0 || std::strcmp(name, "name") == 0) {
        std::wstring value;
        if (!json_string(json, value)) return kInvalidValue;
        if (std::strcmp(name, "tag") == 0) control.SetUserData(value.c_str());
        else {
            const auto key = std::strcmp(name, "name") == 0 ? _T("su_component_name") : _T("su_remark");
            if (std::strcmp(name, "name") == 0 && value.empty()) return kInvalidValue;
            control.RemoveCustomAttribute(key);
            control.AddCustomAttribute(key, value.c_str());
        }
        return kSuccess;
    }
    if (std::strcmp(name, "tab_order") == 0 || std::strcmp(name, "tab_sequence") == 0) {
        int value = 0;
        if (!json_int(json, value) || value < 0) return kInvalidValue;
        const auto attribute = std::strcmp(name, "tab_order") == 0 ? _T("su_tab_order") : _T("su_tab_sequence");
        control.RemoveCustomAttribute(attribute);
        control.AddCustomAttribute(attribute, std::to_wstring(value).c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "tab_stop") == 0 || std::strcmp(name, "arrow_focus") == 0) {
        auto* source = dynamic_cast<ComponentCursorSource*>(&control);
        if (!source) return kUnsupported;
        bool value = false;
        if (!json_bool(json, value)) return kInvalidValue;
        if (std::strcmp(name, "tab_stop") == 0) source->set_tab_stop(value);
        else source->set_arrow_focus(value);
        return kSuccess;
    }
    if (std::strcmp(name, "disabled") == 0) {
        bool value = false;
        if (!json_bool(json, value)) return kInvalidValue;
        control.SetEnabled(!value);
        return kSuccess;
    }
    int unused = 0;
    if (!component_geometry(control, name, unused)) return kUnsupported;
    int value = 0;
    if (!json_int(json, value)) return kInvalidValue;
    const RECT before = control.GetPos();
    int64_t left = before.left;
    int64_t top = before.top;
    int64_t width = static_cast<int64_t>(before.right) - before.left;
    int64_t height = static_cast<int64_t>(before.bottom) - before.top;
    const auto* parent = control.GetParent();
    if (std::strcmp(name, "left") == 0) left = value + (parent ? static_cast<int64_t>(parent->GetPos().left) : 0);
    else if (std::strcmp(name, "top") == 0) top = value + (parent ? static_cast<int64_t>(parent->GetPos().top) : 0);
    else if (std::strcmp(name, "width") == 0) width = (std::max)(0, value);
    else height = (std::max)(0, value);
    if (control.IsFloat() && parent) {
        left -= parent->GetPos().left;
        top -= parent->GetPos().top;
    }
    const auto clamp = [](int64_t n) { return static_cast<LONG>((std::clamp)(n, int64_t{-0x3fffffff}, int64_t{0x3fffffff})); };
    control.SetPos({clamp(left), clamp(top), clamp(left + width), clamp(top + height)});
    return kSuccess;
}

inline int set_property_json(DuiLib::CControlUI& control, const char* name, const char* value_json) {
    if (name == nullptr) {
        return kInvalidValue;
    }
    if (const int common = set_common_property_json(control, name, value_json); common != kUnsupported) return common;
    if (auto* extended = dynamic_cast<ExtendedControl*>(&control)) {
        const int result = extended->set_extended_property(name, value_json);
        if (result != kUnsupported) return result;
    }
    if (auto* range = dynamic_cast<RangeState*>(&control)) {
        if (std::strcmp(name, "fill_color") == 0) {
            uint32_t color = 0;
            if (!json_color(value_json, color)) return kInvalidValue;
            range->fill_color = color;
            control.Invalidate();
            return kSuccess;
        }
        if (std::strcmp(name, "track_drag") == 0) {
            return json_bool(value_json, range->track_drag) ? kSuccess : kInvalidValue;
        }
        const bool is_minimum = std::strcmp(name, "minimum") == 0;
        const bool is_maximum = std::strcmp(name, "maximum") == 0;
        const bool is_value = std::strcmp(name, "value") == 0;
        const bool is_orientation = std::strcmp(name, "orientation") == 0;
        const bool is_draw_mode = std::strcmp(name, "draw_mode") == 0;
        const bool is_line_step = std::strcmp(name, "line_step") == 0;
        const bool is_page_step = std::strcmp(name, "page_step") == 0;
        if (is_minimum || is_maximum || is_value || is_orientation || is_draw_mode || is_line_step || is_page_step) {
            int value = 0;
            if (!json_int(value_json, value)) return kInvalidValue;
            const int current = range->value();
            if (is_minimum) range->set_minimum(value);
            if (is_maximum) range->set_maximum(value);
            if (is_orientation) range->set_orientation(value != 1);
            if (is_draw_mode) range->segmented = value == 0;
            if (is_line_step) range->line_step = (std::max)(1, value);
            if (is_page_step) range->page_step = (std::max)(1, value);
            range->set_value(is_value ? value : current);
            control.Invalidate();
            return kSuccess;
        }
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
        int alignment = 0;
        if (json_int(value_json, alignment)) {
            if (alignment < 0 || alignment > 2) return kInvalidValue;
            value = alignment == 0 ? L"left" : alignment == 1 ? L"center" : L"right";
        } else if (!json_string(value_json, value)) {
            return kInvalidValue;
        }
        control.SetAttribute(_T("align"), value.c_str());
        return kSuccess;
    }
    if (std::strcmp(name, "vertical_alignment") == 0) {
        int alignment = 0;
        if (!json_int(value_json, alignment) || alignment < 0 || alignment > 2) return kInvalidValue;
        control.SetAttribute(L"valign", alignment == 0 ? L"top" : alignment == 1 ? L"vcenter" : L"bottom");
        return kSuccess;
    }
    if (std::strcmp(name, "word_wrap") == 0) {
        auto* label = dynamic_cast<DuiLib::CLabelUI*>(&control);
        if (!label) return kUnsupported;
        bool wrap = false;
        if (!json_bool(value_json, wrap)) return kInvalidValue;
        const UINT style = label->GetTextStyle();
        label->SetTextStyle(wrap ? (style & ~DT_SINGLELINE) | DT_WORDBREAK : (style & ~DT_WORDBREAK) | DT_SINGLELINE);
        return kSuccess;
    }
    if (std::strcmp(name, "checked") == 0) {
        auto* option = dynamic_cast<DuiLib::COptionUI*>(&control);
        if (!option) return kUnsupported;
        bool value = false;
        if (!json_bool(value_json, value)) {
            return kInvalidValue;
        }
        option->Selected(value);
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
        control.RemoveCustomAttribute(_T("su_image"));
        control.AddCustomAttribute(_T("su_image"), value.c_str());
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
            auto* item = new ComponentListItem;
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
    // 历史工程的分项属性与源码中的整组字体共用同一状态。
    if (is_font_property(name)) {
        auto font = component_font(control);
        if (std::strcmp(name, "font_family") == 0) {
            std::wstring family;
            if (!json_string(value_json, family)) return kInvalidValue;
            font.family = wide_to_utf8(family.c_str());
        } else if (std::strcmp(name, "font_size") == 0) {
            if (!json_int(value_json, font.point_size)) return kInvalidValue;
        } else if (std::strcmp(name, "font_angle") == 0) {
            if (!json_int(value_json, font.angle)) return kInvalidValue;
        } else {
            bool value = false;
            if (!json_bool(value_json, value)) return kInvalidValue;
            if (std::strcmp(name, "font_bold") == 0) font.bold = value;
            else if (std::strcmp(name, "font_italic") == 0) font.italic = value;
            else if (std::strcmp(name, "font_underline") == 0) font.underline = value;
            else font.strike_out = value;
        }
        return apply_font(control, font);
    }
    if (std::strcmp(name, "font") == 0) {
        std::vector<std::wstring> fields;
        if (!json_string_array(value_json, fields) || fields.size() != 7) return kInvalidValue;
        SuDuiFont font;
        if (!json_int(wide_to_utf8(fields[0].c_str()).c_str(), font.angle)
            || !json_bool(wide_to_utf8(fields[1].c_str()).c_str(), font.bold)
            || !json_bool(wide_to_utf8(fields[2].c_str()).c_str(), font.italic)
            || !json_bool(wide_to_utf8(fields[3].c_str()).c_str(), font.strike_out)
            || !json_bool(wide_to_utf8(fields[4].c_str()).c_str(), font.underline)
            || !json_int(wide_to_utf8(fields[5].c_str()).c_str(), font.point_size)) return kInvalidValue;
        font.family = wide_to_utf8(fields[6].c_str());
        return apply_font(control, font);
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
    if (name == nullptr) {
        return kInvalidValue;
    }
    if (auto* extended = dynamic_cast<ExtendedControl*>(&control)) {
        std::string value;
        const int status = extended->call_extended_method(name, arguments_json, value);
        if (status == kSuccess) return write_result(value.c_str(), result, result_size);
        if (status != kUnsupported) return status;
    }
    if (std::strcmp(name, "set_focus") == 0) {
        control.SetFocus();
    } else if (std::strcmp(name, "show") == 0) {
        control.SetVisible(true);
    } else if (std::strcmp(name, "hide") == 0) {
        control.SetVisible(false);
    } else if (std::strcmp(name, "click") == 0) {
        control.Activate();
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
            control.SetText(_T(""));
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
        set_property_json(control, "image", "\"\"");
    } else {
        return kUnsupported;
    }
    return write_result("null", result, result_size);
}

// ------------------------------------------------------------------ 事件参数

inline const char* native_interaction_event(UINT message) {
    switch (message) {
    case WM_LBUTTONDOWN: return "mouse_left_down";
    case WM_LBUTTONUP: return "mouse_left_up";
    case WM_LBUTTONDBLCLK: return "double_click";
    case WM_RBUTTONDOWN: return "mouse_right_down";
    case WM_RBUTTONUP: return "mouse_right_up";
    case WM_MOUSEMOVE: return "mouse_move";
    case WM_KEYDOWN: return "key_down";
    case WM_KEYUP: return "key_up";
    default: return nullptr;
    }
}

inline std::string event_arguments_json(DuiLib::TNotifyUI& msg, const char* kind) {
    if (msg.pSender == nullptr || kind == nullptr) {
        return "[]";
    }
    DuiLib::CControlUI& control = *msg.pSender;
    if (std::strcmp(kind, "none") == 0) {
        return "[]";
    }
    if (std::strcmp(kind, "rectangle") == 0) {
        const auto* rect = reinterpret_cast<const RECT*>(msg.lParam);
        if (!rect) return "[0,0,0,0]";
        return "[" + std::to_string(rect->left) + "," + std::to_string(rect->top)
            + "," + std::to_string(rect->right) + "," + std::to_string(rect->bottom) + "]";
    }
    if (std::strcmp(kind, "integer") == 0) {
        return "[" + std::to_string(static_cast<int>(msg.wParam)) + "]";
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

    std::string string_value(size_t index, const char* fallback = "") const {
        const char* cursor = value_at(index);
        std::string result;
        if (cursor == nullptr || *cursor != '"') {
            return fallback;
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

    long long integer_value(size_t index, long long fallback = 0) const noexcept {
        const char* cursor = value_at(index);
        if (cursor == nullptr) {
            return fallback;
        }
        char* end = nullptr;
        const long long result = std::strtoll(cursor, &end, 10);
        return end != cursor ? result : fallback;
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

    bool boolean_value(size_t index, bool fallback = false) const noexcept {
        const char* cursor = value_at(index);
        if (cursor && std::strncmp(cursor, "true", 4) == 0) return true;
        if (cursor && std::strncmp(cursor, "false", 5) == 0) return false;
        return fallback;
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

    void set_event_sink(SuDuiComponentEventSinkV1 sink, void* user_data, bool include_sender = true) noexcept {
        event_sink_ = sink;
        event_user_data_ = user_data;
        include_sender_ = include_sender;
    }

protected:
    SuDuiComponentEventSinkV1 event_sink_ = nullptr;
    void* event_user_data_ = nullptr;
    bool include_sender_ = true;
};

template<class BaseControl>
class ComponentControl : public BaseControl, public ComponentEventSource, public ComponentCursorSource {
public:
    static_assert(std::is_base_of_v<DuiLib::CControlUI, BaseControl>, "组件基类必须派生自 CControlUI");

    ~ComponentControl() override {
        unregister_control(this);
        release_control_state(*this);
    }

    UINT GetControlFlags() const override {
        return focus_flags(BaseControl::GetControlFlags()) | (has_custom_cursor() ? UIFLAG_SETCURSOR : 0);
    }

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
        if (event.Type == DuiLib::UIEVENT_SETCURSOR && apply_custom_cursor()) return;
        BaseControl::DoEvent(event);
        dispatch_control_event(event);
    }

protected:
    bool has_custom_cursor() const {
        return this->IsEnabled() && this->IsMouseEnabled() && component_cursor().has_cursor();
    }

    bool apply_custom_cursor() const { return has_custom_cursor() && component_cursor().apply(); }

    void emit_event(const char* event_key, const char* arguments_json = "[]") {
        if (this->event_sink_ == nullptr || event_key == nullptr) {
            return;
        }
        this->event_sink_(this, event_key, arguments_json != nullptr ? arguments_json : "[]", this->event_user_data_);
    }

    // 第三方组件可继续使用 sender 通道，内置组件默认使用无参事件。
    void emit_named_event(const char* event_key) {
        if (this->event_sink_ == nullptr || event_key == nullptr) {
            return;
        }
        if (!this->include_sender_) {
            emit_event(event_key);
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
            this->GetTextStyle() | DT_SINGLELINE | DT_END_ELLIPSIS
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
// 列表框与组合框共用文档中的项目命令，项目数值随条目销毁。
template <class List>
int list_member_command(List& list, const char* name, const char* json, std::string& result) {
    const EventArguments args(json);
    const int count = list.GetCount();
    const auto requested = args.integer_value(0);
    const int index = requested >= 0 && requested < count ? static_cast<int>(requested) : -1;
    auto* item = index >= 0 ? list.GetItemAt(index) : nullptr;
    auto* data = dynamic_cast<ComponentListItem*>(item);

    if (std::strcmp(name, "item_count") == 0) {
        result = std::to_string(count);
    } else if (std::strcmp(name, "item_value") == 0) {
        result = std::to_string(data ? data->value : item ? 0 : -1);
    } else if (std::strcmp(name, "set_item_value") == 0) {
        if (data) data->value = static_cast<int>(args.integer_value(1));
        result = data ? "true" : "false";
    } else if (std::strcmp(name, "item_text") == 0) {
        result = json_string_value(item ? item->GetText().GetData() : L"");
    } else if (std::strcmp(name, "set_item_text") == 0) {
        if (item) {
            item->SetText(utf8_to_wide(args.string_value(1).c_str()).c_str());
            list.Invalidate();
        }
        result = item ? "true" : "false";
    } else if (std::strcmp(name, "delete_item") == 0) {
        result = item && list.RemoveAt(index) ? "true" : "false";
    } else if (std::strcmp(name, "select_item_text") == 0) {
        const auto prefix = utf8_to_wide(args.string_value(0).c_str());
        int selected = -1;
        for (int i = 0; i < count; ++i) {
            auto* candidate = list.GetItemAt(i);
            if (candidate && std::wstring_view(candidate->GetText().GetData()).starts_with(prefix)) {
                selected = list.SelectItem(i) ? i : -1;
                break;
            }
        }
        result = std::to_string(selected);
    } else if (std::strcmp(name, "add_item") == 0 || std::strcmp(name, "insert_item") == 0) {
        const bool insert = std::strcmp(name, "insert_item") == 0;
        if (insert && (requested < 0 || requested > count)) {
            result = "-1";
            return kSuccess;
        }
        const int position = insert ? static_cast<int>(requested) : count;
        auto entry = std::make_unique<ComponentListItem>();
        entry->SetText(utf8_to_wide(args.string_value(insert ? 1 : 0).c_str()).c_str());
        entry->value = static_cast<int>(args.integer_value(insert ? 2 : 1));
        entry->SetEnabled(list.IsEnabled());
        int item_height = 24;
        if (auto* manager = list.GetManager()) {
            if (auto* info = manager->GetFontInfo(0)) item_height = info->tm.tmHeight + 10;
        }
        entry->SetFixedHeight((std::clamp)(item_height, 18, 48));
        if (list.AddAt(entry.get(), position)) {
            entry.release();
            result = std::to_string(position);
        } else {
            result = "-1";
        }
    } else {
        return kUnsupported;
    }
    return kSuccess;
}

template <class List>
int set_list_property(List& list, const char* name, const char* json) {
    if (std::strcmp(name, "row_spacing") == 0) {
        int spacing = 0;
        if (!json_int(json, spacing)) return kInvalidValue;
        list.SetChildPadding((std::clamp)(spacing, 0, 32767));
        return kSuccess;
    }
    if (std::strcmp(name, "text_color") == 0) {
        uint32_t color = 0;
        if (!json_color(json, color)) return kInvalidValue;
        list.SetItemTextColor(0xFF000000u | color);
        list.SetSelectedItemTextColor(0xFF000000u | color);
        list.SetHotItemTextColor(0xFF000000u | color);
        list.Invalidate();
        return kSuccess;
    }
    return kUnsupported;
}

template <class List>
bool get_list_integer(const List& list, const char* name, int& value) {
    if (std::strcmp(name, "current_index") == 0) value = list.GetCurSel();
    else if (std::strcmp(name, "row_spacing") == 0) value = list.GetChildPadding();
    else if (std::strcmp(name, "text_color") == 0) {
        const DWORD color = list.GetItemTextColor();
        value = static_cast<int>(RGB((color >> 16) & 255, (color >> 8) & 255, color & 255));
    } else return false;
    return true;
}

class ComboSkinControl final : public ComponentControl<DuiLib::CComboUI>, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        return set_list_property(*this, name, json);
    }

    int call_extended_method(const char* name, const char* json, std::string& result) override {
        if (std::strcmp(name, "top_index") == 0) {
            result = std::to_string(GetTopIndex());
            return kSuccess;
        }
        if (std::strcmp(name, "set_top_index") == 0) {
            const auto index = EventArguments(json).integer_value(0, -1);
            result = index >= 0 && index < GetCount() && SetTopIndex(static_cast<int>(index)) ? "true" : "false";
            return kSuccess;
        }
        return list_member_command(*this, name, json, result);
    }

    bool extended_integer(const char* name, int& value) const override {
        return get_list_integer(*this, name, value);
    }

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

class ListSkinControl final : public ComponentControl<DuiLib::CListUI>, public ExtendedControl {
public:
    ListSkinControl() { EnableScrollBar(); }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "multi_select") == 0) {
            bool enabled = false;
            if (!json_bool(json, enabled)) return kInvalidValue;
            set_multi_select(enabled);
            return kSuccess;
        }
        if (multi_select_ && std::strcmp(name, "current_index") == 0) {
            int unused = 0;
            return json_int(json, unused) ? kSuccess : kInvalidValue;
        }
        return set_list_property(*this, name, json);
    }

    int call_extended_method(const char* name, const char* json, std::string& result) override {
        const bool read_top = std::strcmp(name, "top_index") == 0;
        if (read_top || std::strcmp(name, "set_top_index") == 0) {
            // 首次绘制前或条目更新后，先同步列表几何再读取滚动位置。
            if (IsUpdateNeeded() || GetList()->IsUpdateNeeded()) {
                SetPos(IsFloat() ? GetRelativePos() : GetPos(), false);
            }
            const RECT viewport = GetList()->GetClientPos();
            if (GetCount() == 0 || ::IsRectEmpty(&viewport)) {
                result = read_top ? "-1" : "false";
                return kSuccess;
            }
            if (read_top) {
                result = "-1";
                for (int index = 0; index < GetCount(); ++index) {
                    auto* item = GetItemAt(index);
                    if (!item->IsVisible()) continue;
                    const RECT row = item->GetPos();
                    if (row.top >= viewport.bottom) break;
                    if (row.bottom > viewport.top) {
                        result = std::to_string(index);
                        break;
                    }
                }
            } else {
                const auto index = EventArguments(json).integer_value(0, -1);
                auto* item = index >= 0 && index < GetCount() ? GetItemAt(static_cast<int>(index)) : nullptr;
                const bool valid = item && item->IsVisible();
                if (valid) {
                    SIZE scroll = GetScrollPos();
                    const int64_t requested = static_cast<int64_t>(scroll.cy) + item->GetPos().top - viewport.top;
                    scroll.cy = static_cast<LONG>((std::clamp)(requested, int64_t{0}, static_cast<int64_t>(GetScrollRange().cy)));
                    SetScrollPos(scroll);
                }
                result = valid ? "true" : "false";
            }
            return kSuccess;
        }
        if (const int status = selection_command(name, json, result); status != kUnsupported) return status;
        return list_member_command(*this, name, json, result);
    }

    bool extended_integer(const char* name, int& value) const override {
        return get_list_integer(*this, name, value);
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "multi_select") != 0) return false;
        value = multi_select_;
        return true;
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        if (multi_select_ && event.Type == DuiLib::UIEVENT_KEYDOWN && IsKeyboardEnabled() && IsEnabled()
            && handle_selection_key(event.chKey, event.wKeyState)) {
            dispatch_control_event(event);
            return;
        }
        ComponentControl::DoEvent(event);
    }

    bool AddAt(DuiLib::CControlUI* item, int index) override {
        if (!DuiLib::CListUI::AddAt(item, index)) return false;
        if (caret_index_ >= index) ++caret_index_;
        if (anchor_index_ >= index) ++anchor_index_;
        return true;
    }

    bool Remove(DuiLib::CControlUI* item, bool keep = false) override {
        const int index = GetItemIndex(item);
        if (!DuiLib::CListUI::Remove(item, keep)) return false;
        if (index >= 0) adjust_focus_after_remove(index);
        return true;
    }

    bool RemoveAt(int index, bool keep = false) override {
        if (!DuiLib::CListUI::RemoveAt(index, keep)) return false;
        adjust_focus_after_remove(index);
        return true;
    }

    void RemoveAll() override {
        DuiLib::CListUI::RemoveAll();
        caret_index_ = anchor_index_ = -1;
    }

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
    friend class ComponentListItem;

    void select_user_item(ComponentListItem& item, bool shift, bool control) {
        const int index = item.GetIndex();
        const int anchor = anchor_index_ >= 0 ? anchor_index_ : index;
        caret_index_ = index;
        if (!shift) anchor_index_ = index;
        bool changed = false;
        if (control && !shift) {
            changed = item.set_multi_selected(!item.IsSelected());
        } else {
            const int first = shift ? (std::min)(anchor, index) : index;
            const int last = shift ? (std::max)(anchor, index) : index;
            for (int i = 0; i < GetCount(); ++i) {
                auto* row = item_at(i);
                if (row == nullptr || !row->IsEnabled() || !row->IsVisible()) continue;
                const bool selected = (i >= first && i <= last) || (control && row->IsSelected());
                changed |= row->set_multi_selected(selected);
            }
        }
        item.SetFocus();
        if (changed && GetManager()) GetManager()->SendNotify(this, DUI_MSGTYPE_ITEMSELECT, index, -1);
    }

    ComponentListItem* item_at(int index) const {
        return dynamic_cast<ComponentListItem*>(GetItemAt(index));
    }

    void adjust_focus_after_remove(int index) {
        if (caret_index_ > index) --caret_index_;
        else if (caret_index_ == index) caret_index_ = (std::min)(index, GetCount() - 1);
        if (anchor_index_ > index) --anchor_index_;
        else if (anchor_index_ == index) anchor_index_ = caret_index_;
    }

    void set_multi_select(bool enabled) {
        if (multi_select_ == enabled) return;
        if (enabled) {
            const int selected = GetCurSel();
            SelectItem(-1, false, false);
            if (auto* item = item_at(selected)) item->set_multi_selected(true);
            caret_index_ = anchor_index_ = selected;
        } else {
            int first = -1;
            for (int i = 0; i < GetCount(); ++i) {
                if (auto* item = item_at(i); item && item->set_multi_selected(false) && first < 0) first = i;
            }
            if (first >= 0) SelectItem(first, false, false);
            caret_index_ = anchor_index_ = -1;
        }
        multi_select_ = enabled;
    }

    int focus_index() const {
        return multi_select_ ? (caret_index_ >= 0 ? caret_index_ : GetCount() > 0 ? 0 : -1) : GetCurSel();
    }

    bool handle_selection_key(TCHAR key, WORD key_state) {
        const int current = focus_index();
        const bool shift = (key_state & MK_SHIFT) != 0;
        const bool control = (key_state & MK_CONTROL) != 0;
        int index = -1;
        switch (key) {
        case VK_UP: index = FindSelectable((std::max)(0, current - 1), false); break;
        case VK_DOWN: index = FindSelectable(current + 1, true); break;
        case VK_HOME: index = FindSelectable(0, true); break;
        case VK_END: index = FindSelectable(GetCount() - 1, false); break;
        case VK_SPACE: index = current; break;
        case VK_RETURN:
            if (auto* item = item_at(current)) item->Activate();
            return true;
        default: return false;
        }
        if (auto* item = item_at(index)) {
            EnsureVisible(index);
            if (key == VK_SPACE || !control || shift) select_user_item(*item, shift, control);
            else {
                caret_index_ = index;
                item->SetFocus();
            }
        }
        return true;
    }

    int selection_command(const char* name, const char* json, std::string& result) {
        const EventArguments arguments(json);
        const auto requested = arguments.integer_value(0, -1);
        const int index = requested >= 0 && requested < GetCount() ? static_cast<int>(requested) : -1;
        auto* item = item_at(index);
        if (std::strcmp(name, "selected_count") == 0 || std::strcmp(name, "selected_indices") == 0) {
            const bool array = std::strcmp(name, "selected_indices") == 0;
            int count = 0;
            if (array) result = "[";
            for (int i = 0; i < GetCount(); ++i) {
                const auto* row = item_at(i);
                if (row == nullptr || !row->IsSelected()) continue;
                if (array) {
                    if (count > 0) result += ',';
                    result += std::to_string(i);
                }
                ++count;
            }
            if (array) result += ']';
            else result = std::to_string(count);
        } else if (std::strcmp(name, "is_item_selected") == 0) {
            result = item && item->IsSelected() ? "true" : "false";
        } else if (std::strcmp(name, "set_item_selected") == 0) {
            const bool selected = arguments.boolean_value(1, true);
            bool valid = item && item->IsVisible() && item->IsEnabled();
            if (valid && multi_select_) {
                item->set_multi_selected(selected);
            } else if (valid && selected) {
                valid = SelectItem(index, false, false);
            } else if (valid && GetCurSel() == index) {
                SelectItem(-1, false, false);
            }
            result = valid ? "true" : "false";
        } else if (std::strcmp(name, "caret_index") == 0) {
            result = std::to_string(focus_index());
        } else if (std::strcmp(name, "set_caret_index") == 0) {
            bool valid = item && item->IsVisible() && item->IsEnabled();
            if (valid && multi_select_) {
                caret_index_ = anchor_index_ = index;
                EnsureVisible(index);
            } else if (valid) {
                valid = SelectItem(index, false, false);
            }
            result = valid ? "true" : "false";
        } else if (multi_select_ && std::strcmp(name, "select_item_text") == 0) {
            result = "-1";
        } else {
            return kUnsupported;
        }
        return kSuccess;
    }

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

    bool multi_select_ = false;
    int caret_index_ = -1;
    int anchor_index_ = -1;
};

inline bool ComponentListItem::process_list_input(DuiLib::TEventUI& event) {
    if (!IsEnabled() || !IsMouseEnabled()) return false;
    auto* list = dynamic_cast<ListSkinControl*>(GetOwner());
    if (list == nullptr || !list->IsEnabled()) return false;
    if (event.Type == DuiLib::UIEVENT_DBLCLICK && list->GetManager()) {
        DuiLib::CListLabelElementUI::DoEvent(event);
        list->GetManager()->SendNotify(list, L"listitemdoubleclick");
        return true;
    }
    if (event.Type != DuiLib::UIEVENT_BUTTONDOWN || !list->multi_select_) return false;
    if (auto* manager = GetManager()) manager->SendNotify(this, DUI_MSGTYPE_ITEMCLICK);
    list->select_user_item(*this, (event.wKeyState & MK_SHIFT) != 0, (event.wKeyState & MK_CONTROL) != 0);
    return true;
}

inline void paint_component_border(HDC dc, RECT bounds, int style) {
    switch (style) {
    case 1: ::DrawEdge(dc, &bounds, EDGE_SUNKEN, BF_RECT); break;
    case 2: ::DrawEdge(dc, &bounds, EDGE_RAISED, BF_RECT); break;
    case 3: ::DrawEdge(dc, &bounds, BDR_SUNKENOUTER, BF_RECT); break;
    case 4: ::DrawEdge(dc, &bounds, EDGE_ETCHED, BF_RECT); break;
    case 5: ::FrameRect(dc, &bounds, ::GetSysColorBrush(COLOR_3DSHADOW)); break;
    default: break;
    }
}

template <class Edit>
class EditComponentControl final : public ComponentControl<Edit>, public ExtendedControl, public GridBinding {
public:
    static constexpr bool single_line = std::is_same_v<Edit, DuiLib::CEditUI>;

    ~EditComponentControl() override {
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            if (const HWND window = this->GetNativeEditHWND()) {
                ::RemoveWindowSubclass(window, native_cursor_proc, 1);
            }
        }
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        if constexpr (single_line) {
            if (spin_mode_ && this->IsEnabled() && this->IsMouseEnabled() && event.Type == DuiLib::UIEVENT_BUTTONDOWN) {
                const auto box = spin_bounds();
                if (::PtInRect(&box, event.ptMouse)) {
                    step_spin(event.ptMouse.y < (box.top + box.bottom) / 2 ? 1 : -1);
                    this->dispatch_control_event(event);
                    return;
                }
            }
            if (event.Type == DuiLib::UIEVENT_SETFOCUS || event.Type == DuiLib::UIEVENT_BUTTONDOWN) {
                // 基类会把当前按下消息转给原生编辑窗，转发期间只由外层发送一次事件。
                const bool forwarding = forwarding_mouse_;
                forwarding_mouse_ = event.Type == DuiLib::UIEVENT_BUTTONDOWN;
                Edit::DoEvent(event);
                forwarding_mouse_ = forwarding;
                if (const HWND window = this->GetNativeEditHWND()) {
                    ::SetWindowSubclass(window, native_cursor_proc, 1, reinterpret_cast<DWORD_PTR>(this));
                }
                this->dispatch_control_event(event);
                return;
            }
        }
        ComponentControl<Edit>::DoEvent(event);
    }

    LRESULT MessageHandler(UINT message, WPARAM wp, LPARAM lp, bool& handled) {
        if constexpr (!single_line) {
            if (this->IsVisible() && this->IsEnabled() && this->IsFocused() && handle_input(
                this->GetManager()->GetPaintWindow(), message, wp, lp)) {
                handled = true;
                return 0;
            }
            return Edit::MessageHandler(message, wp, lp, handled);
        }
        return 0;
    }

    void SetText(LPCTSTR text) override {
        Edit::SetText(text);
        if constexpr (!single_line) {
            if (alignment_) apply_alignment();
        }
    }

    void PaintBorder(HDC dc) override {
        if constexpr (single_line) {
            if (spin_mode_) {
                RECT up = spin_bounds(), down = up;
                up.bottom = down.top = (up.top + up.bottom) / 2;
                const auto state = this->IsEnabled() ? 0 : DFCS_INACTIVE;
                ::DrawFrameControl(dc, &up, DFC_SCROLL, DFCS_SCROLLUP | state);
                ::DrawFrameControl(dc, &down, DFC_SCROLL, DFCS_SCROLLDOWN | state);
            }
        }
        paint_component_border(dc, this->GetPos(), border_style_);
    }

    void PaintText(HDC dc) override {
        if constexpr (single_line) {
            if (hide_selection_ || !this->IsEnabled() || this->GetNativeEditHWND()) {
                Edit::PaintText(dc);
                return;
            }
            const auto selected = selection();
            if (selected.cpMin == selected.cpMax || !this->GetManager()) {
                Edit::PaintText(dc);
                return;
            }
            const auto original = this->GetText();
            const std::wstring text = this->IsPasswordMode()
                ? std::wstring(original.GetLength(), this->GetPasswordChar())
                : std::wstring(original.GetData());
            RECT bounds = this->GetPos();
            const RECT padding = this->GetTextPadding();
            bounds.left += padding.left;
            bounds.right -= padding.right;
            bounds.top += padding.top;
            bounds.bottom -= padding.bottom;
            constexpr UINT flags = DT_SINGLELINE | DT_NOPREFIX;
            const auto old_font = ::SelectObject(dc, this->GetManager()->GetFont(this->GetFont()));
            SIZE total{}, head{}, tail{};
            ::GetTextExtentPoint32W(dc, text.c_str(), static_cast<int>(text.size()), &total);
            ::GetTextExtentPoint32W(dc, text.c_str(), selected.cpMin, &head);
            ::GetTextExtentPoint32W(dc, text.c_str(), selected.cpMax, &tail);
            ::SelectObject(dc, old_font);
            if (total.cx < bounds.right - bounds.left) {
                const auto gap = bounds.right - bounds.left - total.cx;
                bounds.left += alignment_ == 1 ? gap / 2 : alignment_ == 2 ? gap : 0;
            }
            RECT highlight{bounds.left + head.cx, (bounds.top + bounds.bottom - total.cy) / 2,
                           bounds.left + tail.cx, (bounds.top + bounds.bottom + total.cy) / 2};
            const int clipped = ::SaveDC(dc);
            if (clipped) ::IntersectClipRect(dc, bounds.left, bounds.top, bounds.right, bounds.bottom);
            DuiLib::CRenderEngine::DrawText(dc, this->GetManager(), bounds, text.c_str(),
                this->GetTextColor(), this->GetFont(), flags | DT_VCENTER);
            ::FillRect(dc, &highlight, ::GetSysColorBrush(COLOR_HIGHLIGHT));
            if (clipped) {
                ::IntersectClipRect(dc, highlight.left, highlight.top, highlight.right, highlight.bottom);
                const COLORREF fg = ::GetSysColor(COLOR_HIGHLIGHTTEXT);
                const DWORD argb = 0xff000000 | (GetRValue(fg) << 16) | (GetGValue(fg) << 8) | GetBValue(fg);
                DuiLib::CRenderEngine::DrawText(dc, this->GetManager(), bounds, text.c_str(), argb,
                    this->GetFont(), flags | DT_VCENTER);
                ::RestoreDC(dc, clipped);
            }
        }
    }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "data_source") == 0 || std::strcmp(name, "data_column") == 0) {
            auto& field = std::strcmp(name, "data_source") == 0 ? data_source_ : data_column_;
            if (!json_string(json, field)) return kInvalidValue;
            refresh_grid_binding();
            return kSuccess;
        }
        if constexpr (single_line) {
            if (std::strcmp(name, "spin_mode") == 0) {
                if (!edit_integer(json, spin_mode_, 2)) return kInvalidValue;
                apply_spin_padding();
                if (const HWND native = this->GetNativeEditHWND()) {
                    // 原生编辑窗口跟随文本内边距改变宽度。
                    this->SetPos(this->IsFloat() ? this->GetRelativePos() : this->GetPos());
                    if (::IsWindow(native)) ::InvalidateRect(native, nullptr, TRUE);
                }
                this->Invalidate();
                return kSuccess;
            }
            if (std::strcmp(name, "spin_minimum") == 0 || std::strcmp(name, "spin_maximum") == 0) {
                int value = 0;
                if (!json_int(json, value) || value < -32767 || value > 32767) return kInvalidValue;
                if (std::strcmp(name, "spin_minimum") == 0) {
                    spin_minimum_ = value;
                    spin_maximum_ = (std::max)(spin_maximum_, value);
                } else spin_maximum_ = (std::max)(spin_minimum_, value);
                return kSuccess;
            }
        }
        if (std::strcmp(name, "border_style") == 0) {
            if (!edit_integer(json, border_style_, 5)) return kInvalidValue;
            this->Invalidate();
            return kSuccess;
        }
        if (std::strcmp(name, "alignment") == 0) {
            if (!edit_integer(json, alignment_, 2)) {
                std::wstring legacy;
                if (!json_string(json, legacy)) return kInvalidValue;
                if (legacy == L"left") alignment_ = 0;
                else if (legacy == L"center") alignment_ = 1;
                else if (legacy == L"right") alignment_ = 2;
                else return kInvalidValue;
            }
            apply_alignment();
            return kSuccess;
        }
        if (std::strcmp(name, "hide_selection") == 0) {
            if (!json_bool(json, hide_selection_)) return kInvalidValue;
            if constexpr (!single_line) {
                auto style = this->GetWinStyle() & ~ES_NOHIDESEL;
                if (!hide_selection_) style |= ES_NOHIDESEL;
                this->SetWinStyle(style);
                this->HideSelection(hide_selection_ && !this->IsFocused(), TRUE);
            }
            this->Invalidate();
            return kSuccess;
        }
        if (std::strcmp(name, "scrollbars") == 0) {
            if (!edit_integer(json, scrollbars_, 3)) return kInvalidValue;
            if constexpr (!single_line) {
                const bool horizontal = (scrollbars_ & 1) != 0, vertical = (scrollbars_ & 2) != 0;
                auto style = this->GetWinStyle() & ~(WS_HSCROLL | WS_VSCROLL | ES_AUTOHSCROLL | ES_DISABLENOSCROLL);
                if (horizontal) style |= WS_HSCROLL | ES_AUTOHSCROLL;
                if (vertical) style |= WS_VSCROLL | ES_AUTOVSCROLL;
                if (scrollbars_) style |= ES_DISABLENOSCROLL;
                this->SetWinStyle(style);
                this->SetWordWrap(!horizontal);
                this->EnableScrollBar(vertical, horizontal);
                this->NeedUpdate();
            }
            return kSuccess;
        }
        if (std::strcmp(name, "input_mode") == 0) {
            if (!edit_integer(json, input_mode_, 11)) return kInvalidValue;
            apply_input_mode();
            return kSuccess;
        }
        if (std::strcmp(name, "convert_mode") == 0) {
            return edit_integer(json, convert_mode_, 2) ? kSuccess : kInvalidValue;
        }
        if (std::strcmp(name, "read_only") == 0 || std::strcmp(name, "password") == 0) {
            bool value = false;
            if (!json_bool(json, value)) return kInvalidValue;
            const int mode = std::strcmp(name, "read_only") == 0 ? 1 : 2;
            if (value || input_mode_ == mode) {
                input_mode_ = value ? mode : 0;
                apply_input_mode();
            }
            return kSuccess;
        }
        const bool selection_start = std::strcmp(name, "selection_start") == 0;
        if (selection_start || std::strcmp(name, "selection_length") == 0) {
            int value = 0;
            if (!json_int(json, value) || value < -1) return kInvalidValue;
            const long length = text_length();
            const CHARRANGE selected = selection();
            if (selection_start) {
                const long start = value == -1 ? length : (std::min)(length, static_cast<long>(value));
                this->SetSel(start, start + (std::min)(length - start, selected.cpMax - selected.cpMin));
                if (value == -1) scroll_caret();
            } else if (value == -1) {
                this->SetSel(0, length);
            } else {
                this->SetSel(selected.cpMin, selected.cpMin + (std::min)(length - selected.cpMin, static_cast<long>(value)));
            }
            return kSuccess;
        }
        if (std::strcmp(name, "selected_text") == 0) {
            std::wstring value;
            if (!json_string(json, value)) return kInvalidValue;
            replace_selection(value, true);
            return kSuccess;
        }
        if (std::strcmp(name, "max_length") == 0) {
            int limit = 0;
            if (!json_int(json, limit)) return kInvalidValue;
            max_length_ = (std::max)(0, limit);
            if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
                this->SetMaxChar(static_cast<UINT>(max_length_));
            } else {
                // RichEdit 的 0 会恢复为 32767，须显式提供其最大文本长度。
                this->SetLimitText(max_length_ == 0 ? INT_MAX : max_length_);
            }
            return kSuccess;
        }
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            if (std::strcmp(name, "password_char") == 0) {
                std::wstring value;
                if (!json_string(json, value)) return kInvalidValue;
                const wchar_t mask = value.empty() ? L'*' : value.front();
                const wchar_t character = mask == 0 || (mask >= 0xd800 && mask <= 0xdfff) ? L'*' : mask;
                this->SetPasswordChar(character);
                if (const HWND window = this->GetNativeEditHWND()) {
                    // SetPasswordChar 会向已聚焦的原生窗口发消息，普通输入时恢复原生明文显示。
                    if (!this->IsPasswordMode()) ::SendMessageW(window, EM_SETPASSWORDCHAR, 0, 0);
                    ::InvalidateRect(window, nullptr, TRUE);
                }
                return kSuccess;
            }
        }
        return kUnsupported;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "border_style") == 0) value = border_style_;
        else if (std::strcmp(name, "alignment") == 0) value = alignment_;
        else if (std::strcmp(name, "input_mode") == 0) value = input_mode_;
        else if (std::strcmp(name, "convert_mode") == 0) value = convert_mode_;
        else if (std::strcmp(name, "scrollbars") == 0) value = scrollbars_;
        else if (single_line && std::strcmp(name, "spin_mode") == 0) value = spin_mode_;
        else if (single_line && std::strcmp(name, "spin_minimum") == 0) value = spin_minimum_;
        else if (single_line && std::strcmp(name, "spin_maximum") == 0) value = spin_maximum_;
        else if (std::strcmp(name, "text_color") == 0) {
            const auto color = const_cast<EditComponentControl*>(this)->GetTextColor();
            value = color ? static_cast<int>(RGB((color >> 16) & 255, (color >> 8) & 255, color & 255)) : -16777216;
        } else if (std::strcmp(name, "max_length") == 0) value = max_length_;
        else if (std::strcmp(name, "selection_start") == 0) value = selection().cpMin;
        else if (std::strcmp(name, "selection_length") == 0) {
            const auto selected = selection();
            value = selected.cpMax - selected.cpMin;
        } else return false;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "allow_multiline") == 0) value = !single_line;
        else if (std::strcmp(name, "hide_selection") == 0) value = hide_selection_;
        else if (std::strcmp(name, "read_only") == 0) value = input_mode_ == 1;
        else if (single_line && std::strcmp(name, "password") == 0) value = input_mode_ == 2;
        else return false;
        return true;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "data_source") == 0 || std::strcmp(name, "data_column") == 0) {
            value = std::strcmp(name, "data_source") == 0 ? data_source_ : data_column_;
            return true;
        }
        if (std::strcmp(name, "selected_text") == 0) {
            if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
                const auto selected = selection();
                const auto text = this->GetText();
                value.assign(text.GetData() + selected.cpMin, selected.cpMax - selected.cpMin);
            } else {
                value = this->GetSelText().GetData();
            }
            return true;
        }
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            if (std::strcmp(name, "password_char") == 0) {
                value.assign(1, this->GetPasswordChar());
                return true;
            }
        }
        if (std::strcmp(name, "text_color") == 0) {
            const auto color = const_cast<EditComponentControl*>(this)->GetTextColor();
            value = color_text(color);
            return true;
        }
        return false;
    }

    void refresh_grid_binding() override {
        if (data_source_.empty() || data_column_.empty()) return;
        auto* control = find_control(data_source_);
        if (!control || control->GetManager() != this->GetManager()) return;
        auto* source = dynamic_cast<GridDataSource*>(control);
        if (!source) return;
        const auto& data = source->grid_data();
        const auto named = std::find(data.columns.begin(), data.columns.end(), data_column_);
        size_t column = static_cast<size_t>(named - data.columns.begin());
        if (named == data.columns.end()) {
            wchar_t* end = nullptr;
            const auto ordinal = std::wcstoll(data_column_.c_str(), &end, 10);
            if (*end || ordinal <= 0 || static_cast<uint64_t>(ordinal) > data.columns.size()) return;
            column = static_cast<size_t>(ordinal - 1);
        }
        const auto row = static_cast<size_t>(source->grid_current_row());
        const std::wstring value = row < data.rows.size() && column < data.rows[row].size() ? data.rows[row][column] : L"";
        if (value != this->GetText().GetData()) this->SetText(value.c_str());
    }

    int call_extended_method(const char* name, const char* json) override {
        if (std::strcmp(name, "append_text") != 0) return kUnsupported;
        std::vector<std::wstring> parts;
        if (!json_string_array(json, parts) || parts.empty()) return kInvalidValue;
        std::wstring text;
        for (const auto& part : parts) text += part;
        const long end = text_length();
        this->SetSel(end, end);
        replace_selection(text, false);
        return kSuccess;
    }

private:
    RECT spin_bounds() const {
        RECT box = this->GetPos();
        ::InflateRect(&box, -1, -1);
        box.left = (std::max)(box.left, box.right - 18);
        return box;
    }

    void apply_spin_padding() {
        auto padding = this->GetTextPadding();
        if (spin_mode_) {
            if (!spin_padding_) spin_padding_ = padding.right;
            padding.right = *spin_padding_ + 18;
        } else if (spin_padding_) {
            padding.right = *spin_padding_;
            spin_padding_.reset();
        }
        this->SetTextPadding(padding);
    }

    void step_spin(int direction) {
        auto* manager = this->GetManager();
        if (!manager) return;
        if (spin_mode_ == 2) {
            manager->SendNotify(this, L"editspinpressed", static_cast<WPARAM>(direction));
        } else if (!this->IsReadOnly()) {
            const auto current = this->GetText();
            const int64_t value = std::clamp<int64_t>(std::wcstoll(current.GetData(), nullptr, 10), -32767, 32767);
            const std::wstring text = std::to_wstring(std::clamp<int64_t>(value + direction, spin_minimum_, spin_maximum_));
            if (text != current.GetData()) {
                if (this->GetNativeEditHWND()) {
                    this->SetSel(0, -1);
                    replace_selection(text, true);
                } else {
                    this->SetText(text.c_str());
                    manager->SendNotify(this, DUI_MSGTYPE_TEXTCHANGED);
                }
            }
        }
    }

    static bool edit_integer(const char* json, int& field, int maximum) {
        int value = 0;
        if (!json_int(json, value) || value < 0 || value > maximum) return false;
        field = value;
        return true;
    }

    void apply_alignment() {
        if constexpr (single_line) {
            constexpr UINT align[] = {DT_LEFT, DT_CENTER, DT_RIGHT};
            constexpr LONG_PTR native[] = {ES_LEFT, ES_CENTER, ES_RIGHT};
            this->SetTextStyle((this->GetTextStyle() & ~(DT_CENTER | DT_RIGHT)) | align[alignment_]);
            if (const HWND window = this->GetNativeEditHWND()) {
                const auto style = ::GetWindowLongPtrW(window, GWL_STYLE);
                ::SetWindowLongPtrW(window, GWL_STYLE, (style & ~(ES_CENTER | ES_RIGHT)) | native[alignment_]);
                ::InvalidateRect(window, nullptr, TRUE);
            }
        } else {
            constexpr WORD align[] = {PFA_LEFT, PFA_CENTER, PFA_RIGHT};
            const CHARRANGE existing = selection();
            PARAFORMAT2 format{};
            format.cbSize = sizeof(format);
            format.dwMask = PFM_ALIGNMENT;
            format.wAlignment = align[alignment_];
            this->SetSel(0, -1);
            this->SetParaFormat(format);
            this->SetSel(existing.cpMin, existing.cpMax);
        }
        this->Invalidate();
    }

    void apply_input_mode() {
        this->SetReadOnly(input_mode_ == 1);
        if constexpr (single_line) {
            this->SetPasswordMode(input_mode_ == 2);
            if (const HWND window = this->GetNativeEditHWND()) {
                ::SendMessageW(window, EM_SETPASSWORDCHAR, this->IsPasswordMode() ? this->GetPasswordChar() : 0, 0);
                ::InvalidateRect(window, nullptr, TRUE);
            }
        } else {
            LONG style = this->GetWinStyle() & ~ES_PASSWORD;
            this->SetWinStyle(style | (input_mode_ == 2 ? ES_PASSWORD : 0));
        }
        this->Invalidate();
    }

    bool handle_input(HWND window, UINT message, WPARAM wp, LPARAM lp) {
        if (this->IsReadOnly() || (input_mode_ < 3 && !convert_mode_)) return false;
        std::wstring incoming;
        if (message == WM_CHAR || message == WM_IME_CHAR) {
            if (wp < 32 && wp != L'\r' && wp != L'\t') return false;
            if (wp == L'\r' || wp == L'\t') return input_mode_ >= 3;
            incoming.assign(1, static_cast<wchar_t>(wp));
        } else if (message == WM_PASTE ||
            (message == WM_KEYDOWN && ((wp == 'V' && ::GetKeyState(VK_CONTROL) < 0) ||
                (wp == VK_INSERT && ::GetKeyState(VK_SHIFT) < 0)))) {
            incoming = edit_clipboard_text(window);
        } else if (message == WM_IME_COMPOSITION && (lp & GCS_RESULTSTR)) {
            incoming = edit_ime_commit(window);
        } else return false;
        if (incoming.empty()) return message != WM_IME_COMPOSITION;
        if constexpr (single_line) {
            if (const auto end = incoming.find_first_of(L"\r\n"); end != std::wstring::npos) incoming.resize(end);
        }
        if (incoming.empty()) return true;
        incoming = convert_edit_input(incoming, convert_mode_);
        if (input_mode_ >= 3) {
            const auto old = this->GetText();
            const auto sel = selection();
            std::wstring candidate(old.GetData());
            candidate.replace(sel.cpMin, sel.cpMax - sel.cpMin, incoming);
            if (!valid_edit_input(candidate, input_mode_)) return true;
        }
        replace_selection(incoming, true);
        return true;
    }

    static LRESULT CALLBACK native_cursor_proc(HWND window, UINT message, WPARAM wp, LPARAM lp,
                                              UINT_PTR id, DWORD_PTR data) {
        auto* self = reinterpret_cast<EditComponentControl*>(data);
        if (message == WM_SETCURSOR && LOWORD(lp) == HTCLIENT && self->apply_custom_cursor()) return TRUE;
        if (!self->forwarding_mouse_ && self->IsEnabled()) {
            if (const auto* event = native_interaction_event(message)) {
                self->emit_named_event(event);
                if (!::IsWindow(window)) return 0;
            }
        }
        if (message == WM_NCDESTROY) ::RemoveWindowSubclass(window, native_cursor_proc, id);
        else if (message == WM_KEYDOWN && self->spin_mode_ && (wp == VK_UP || wp == VK_DOWN)) {
            self->step_spin(wp == VK_UP ? 1 : -1);
            return 0;
        } else if (self->handle_input(window, message, wp, lp)) return 0;
        return ::DefSubclassProc(window, message, wp, lp);
    }

    long text_length() const {
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            return this->m_sText.GetLength();
        } else {
            return (std::max)(0L, this->GetTextLength(GTL_NUMCHARS | GTL_PRECISE));
        }
    }

    CHARRANGE selection() const {
        CHARRANGE range{};
        this->GetSel(range.cpMin, range.cpMax);
        return range;
    }

    void replace_selection(const std::wstring& value, bool undo) {
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            if (const HWND window = this->GetNativeEditHWND()) {
                ::SendMessageW(window, EM_REPLACESEL, undo, reinterpret_cast<LPARAM>(value.c_str()));
            } else {
                const auto selected = selection();
                const long length = text_length();
                const long remaining = length - (selected.cpMax - selected.cpMin);
                const size_t available = max_length_ == 0 ? value.size()
                    : static_cast<size_t>((std::max)(0L, static_cast<long>(max_length_) - remaining));
                size_t count = (std::min)(available, value.size());
                // 不截断 UTF-16 代理对。
                if (count > 0 && count < value.size() && value[count] >= 0xdc00 && value[count] <= 0xdfff
                    && value[count - 1] >= 0xd800 && value[count - 1] <= 0xdbff) --count;
                std::wstring updated(this->m_sText.GetData(), length);
                updated.replace(selected.cpMin, selected.cpMax - selected.cpMin, value, 0, count);
                const long end = selected.cpMin + static_cast<long>(count);
                const bool changed = updated != this->m_sText.GetData();
                if (changed) this->SetText(updated.c_str());
                this->SetSel(end, end);
                if (changed && this->GetManager()) this->GetManager()->SendNotify(this, DUI_MSGTYPE_TEXTCHANGED);
            }
        } else {
            this->ReplaceSel(value.c_str(), undo);
        }
    }

    void scroll_caret() {
        if constexpr (std::is_same_v<Edit, DuiLib::CEditUI>) {
            if (const HWND window = this->GetNativeEditHWND()) ::SendMessageW(window, EM_SCROLLCARET, 0, 0);
        } else {
            this->ScrollCaret();
        }
    }

    int max_length_ = 0;
    int border_style_ = 5, alignment_ = 0, scrollbars_ = 0, input_mode_ = 0, convert_mode_ = 0;
    bool hide_selection_ = true;
    bool forwarding_mouse_ = false;
    int spin_mode_ = 0, spin_minimum_ = -32767, spin_maximum_ = 32767;
    std::optional<LONG> spin_padding_;
    std::wstring data_source_, data_column_;
};

// ------------------------------------------------------------------ XML 控件工厂与事件挂接

// XML 控件由 CDialogBuilder 询问本工厂创建，原生控件不会转发鼠标/键盘/焦点事件；
// 工厂为内置组件返回可转发的包装控件（复选框/单选框/组合框/列表框另有自绘子类），
// Container、Window 等返回 nullptr 交回 duilib 内置实现。
template<class Base>
class BorderedRangeControl : public ComponentControl<Base>, public RangeState, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "border_style") != 0) return kUnsupported;
        int style = 0;
        if (!json_int(json, style) || style < 0 || style > 5) return kInvalidValue;
        border_style_ = style;
        this->Invalidate();
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "border_style") != 0) return false;
        value = border_style_;
        return true;
    }

    void PaintBorder(HDC dc) override { paint_component_border(dc, this->GetPos(), border_style_); }

protected:
    int border_style_ = 0;
};

class ProgressSkinControl final : public BorderedRangeControl<DuiLib::CProgressUI> {
public:
    ProgressSkinControl() { border_style_ = 5; }

    int value() const override { return value_; }

    void set_value(int value) override {
        value_ = (std::clamp)(value, minimum, maximum);
        SetMaxValue((std::max)(1, ticks()));
        SetValue(to_position(value_));
    }

    void set_orientation(bool horizontal) override { SetHorizontal(horizontal); }

    void PaintStatusImage(HDC dc) override {
        RECT filled = GetPos();
        const int inset = border_style_ == 1 || border_style_ == 2 || border_style_ == 4 ? 2 : border_style_ ? 1 : 0;
        ::InflateRect(&filled, -inset, -inset);
        if (::IsRectEmpty(&filled)) return;
        const int extent = IsHorizontal() ? filled.right - filled.left : filled.bottom - filled.top;
        const int pixels = static_cast<int>(static_cast<int64_t>(extent) * GetValue() / GetMaxValue());
        if (pixels <= 0) return;
        if (IsHorizontal()) filled.right = filled.left + pixels;
        else filled.top = filled.bottom - pixels;
        const DWORD color = IsEnabled() ? fill_color : 0xFF9BA9B8;
        if (!segmented) {
            DuiLib::CRenderEngine::DrawColor(dc, filled, color);
            return;
        }
        RECT clip{};
        if (::GetClipBox(dc, &clip) == NULLREGION) return;
        const int leading = IsHorizontal() ? clip.left - filled.left : filled.bottom - clip.bottom;
        const int trailing = IsHorizontal() ? clip.right - filled.left : filled.bottom - clip.top;
        for (int offset = (std::max)(0, leading / 10 * 10); offset < (std::min)(pixels, trailing); offset += 10) {
            RECT block = filled;
            if (IsHorizontal()) {
                block.left += offset;
                block.right = (std::min)(block.right, block.left + 8);
            } else {
                block.bottom -= offset;
                block.top = (std::max)(block.top, block.bottom - 8);
            }
            DuiLib::CRenderEngine::DrawColor(dc, block, color);
        }
    }

private:
    int value_ = 0;
};

class SliderSkinControl final : public BorderedRangeControl<DuiLib::CSliderUI> {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "allow_selection") == 0) {
            if (!json_bool(json, allow_selection_)) return kInvalidValue;
        } else if (auto* target = property_value(name)) {
            int value = 0;
            if (!json_int(json, value)) return kInvalidValue;
            if (target == &tick_style_ && (value < 0 || value > 3)) return kInvalidValue;
            if ((target == &tick_frequency_ && value < 1) || (target == &selection_length_ && value < 0)) return kInvalidValue;
            *target = value;
            clamp_selection();
        } else return BorderedRangeControl::set_extended_property(name, json);
        Invalidate();
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (const auto* field = property_value(name)) {
            value = *field;
            return true;
        }
        return BorderedRangeControl::extended_integer(name, value);
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "allow_selection") != 0) return false;
        value = allow_selection_;
        return true;
    }

    int value() const override {
        return GetValue() == position_ ? value_ : from_position(GetValue());
    }

    void set_value(int value) override {
        clamp_selection();
        value_ = (std::clamp)(value, minimum, maximum);
        position_ = to_position(value_);
        SetMaxValue((std::max)(1, ticks()));
        SetChangeStep(step_to_position(line_step));
        SetValue(position_);
    }

    void set_orientation(bool horizontal) override { SetHorizontal(horizontal); }

    void DoEvent(DuiLib::TEventUI& event) override {
        const bool keyboard = event.Type == DuiLib::UIEVENT_KEYDOWN;
        const bool wheel = event.Type == DuiLib::UIEVENT_SCROLLWHEEL && IsMouseEnabled();
        if (IsEnabled() && GetManager() != nullptr && ticks() > 0 && (keyboard || wheel)) {
            const bool decrease = keyboard ? event.chKey == VK_LEFT || event.chKey == VK_DOWN : LOWORD(event.wParam) == SB_LINEDOWN;
            const bool increase = keyboard ? event.chKey == VK_RIGHT || event.chKey == VK_UP : LOWORD(event.wParam) == SB_LINEUP;
            const bool next_page = keyboard && event.chKey == VK_NEXT;
            const bool previous_page = keyboard && event.chKey == VK_PRIOR;
            if (decrease || increase || next_page || previous_page) {
                const int old_value = value();
                const int step = next_page || previous_page ? page_step : line_step;
                set_value(stepped_value(old_value, increase || previous_page ? step : -step));
                if (old_value != value()) GetManager()->SendNotify(this, DUI_MSGTYPE_VALUECHANGED);
                dispatch_control_event(event);
                return;
            }
        }
        const int before = GetValue();
        ComponentControl<DuiLib::CSliderUI>::DoEvent(event);
        if (before != GetValue() && position_ != GetValue()) {
            position_ = GetValue();
            value_ = from_position(position_);
        }
    }

    void PaintStatusImage(HDC dc) override {
        RECT track = GetPos();
        RECT thumb = GetThumbRect();
        const bool horizontal = IsHorizontal();
        const int half = horizontal ? (thumb.right - thumb.left) / 2 : (thumb.bottom - thumb.top) / 2;
        const int first = horizontal ? track.left + half : track.bottom - half;
        const int travel = horizontal ? track.right - track.left - 2 * half : track.bottom - track.top - 2 * half;
        const auto pixel = [&](int value) {
            const auto offset = static_cast<int64_t>(to_position(value)) * (std::max)(0, travel) / GetMaxValue();
            return first + static_cast<int>(horizontal ? offset : -offset);
        };
        if (IsHorizontal()) {
            track.top = (track.top + track.bottom) / 2 - 2;
            track.bottom = track.top + 4;
        } else {
            track.left = (track.left + track.right) / 2 - 2;
            track.right = track.left + 4;
        }
        DuiLib::CRenderEngine::DrawColor(dc, track, 0xFFBBC7D4);
        if (allow_selection_ && selection_length_ > 0) {
            const int start = pixel(selection_start_);
            const int end = pixel(selection_start_ + selection_length_);
            const RECT selection = horizontal ? RECT{start, track.top, end, track.bottom}
                                              : RECT{track.left, end, track.right, start};
            DuiLib::CRenderEngine::DrawColor(dc, selection, IsEnabled() ? 0xFF3478BC : 0xFF9BA9B8);
        }
        if (tick_style_ && travel > 0) {
            const auto paint_tick = [&](int position) {
                if (tick_style_ & 1) {
                    const RECT line = horizontal ? RECT{position, thumb.top - 4, position + 1, thumb.top - 1}
                                                 : RECT{thumb.left - 4, position, thumb.left - 1, position + 1};
                    DuiLib::CRenderEngine::DrawColor(dc, line, 0xFF64748B);
                }
                if (tick_style_ & 2) {
                    const RECT line = horizontal ? RECT{position, thumb.bottom + 1, position + 1, thumb.bottom + 4}
                                                 : RECT{thumb.right + 1, position, thumb.right + 4, position + 1};
                    DuiLib::CRenderEngine::DrawColor(dc, line, 0xFF64748B);
                }
            };
            const int64_t span = static_cast<int64_t>(maximum) - minimum;
            const int64_t pixel_step = (span + travel - 1) / travel;
            const int64_t stride = (std::max)(int64_t{1}, (pixel_step + tick_frequency_ - 1) / tick_frequency_) * tick_frequency_;
            for (int64_t value = minimum; value < maximum; value += stride) paint_tick(pixel(static_cast<int>(value)));
            paint_tick(pixel(maximum));
        }
        DuiLib::CRenderEngine::DrawColor(dc, thumb, IsEnabled() ? 0xFF3478BC : 0xFF9BA9B8);
    }

private:
    int* property_value(std::string_view name) {
        if (name == "tick_style") return &tick_style_;
        if (name == "tick_frequency") return &tick_frequency_;
        if (name == "selection_start") return &selection_start_;
        if (name == "selection_length") return &selection_length_;
        return nullptr;
    }

    const int* property_value(std::string_view name) const {
        return const_cast<SliderSkinControl*>(this)->property_value(name);
    }

    void clamp_selection() {
        selection_start_ = (std::clamp)(selection_start_, minimum, maximum);
        selection_length_ = static_cast<int>((std::min)(
            static_cast<int64_t>(selection_length_), static_cast<int64_t>(maximum) - selection_start_));
    }

    int position_ = 0;
    int value_ = 0;
    int tick_style_ = 0, tick_frequency_ = 1;
    int selection_start_ = 0, selection_length_ = 0;
    bool allow_selection_ = false;
};

class ScrollBarSkinControl final : public ComponentControl<DuiLib::CScrollBarUI>, public RangeState {
public:
    ScrollBarSkinControl() {
        SetThumbColor(0xFF7D92A8);
        SetButton1Color(0xFFADBAC7);
        SetButton2Color(0xFFADBAC7);
    }

    int value() const override {
        return GetScrollPos() == position_ ? value_ : from_position(GetScrollPos());
    }

    void set_value(int value) override {
        value_ = (std::clamp)(value, minimum, maximum);
        position_ = to_position(value_);
        SetLineSize(step_to_position(line_step));
        SetScrollRange(ticks());
        SetScrollPos(position_, false);
    }

    void set_orientation(bool horizontal) override { SetHorizontal(horizontal); }

    void DoEvent(DuiLib::TEventUI& event) override {
        const bool captured = (m_uThumbState & UISTATE_CAPTURED) != 0;
        if (IsEnabled() && IsMouseEnabled()
            && (event.Type == DuiLib::UIEVENT_BUTTONDOWN || event.Type == DuiLib::UIEVENT_DBLCLICK)
            && !::PtInRect(&m_rcThumb, event.ptMouse)
            && !::PtInRect(&m_rcButton1, event.ptMouse) && !::PtInRect(&m_rcButton2, event.ptMouse)) {
            const bool reverse = IsHorizontal() ? event.ptMouse.x < m_rcThumb.left : event.ptMouse.y < m_rcThumb.top;
            const int old_value = value();
            set_value(stepped_value(old_value, reverse ? -page_step : page_step));
            if (old_value != value() && GetManager() != nullptr) {
                GetManager()->SendNotify(this, DUI_MSGTYPE_SCROLL);
            }
            dispatch_control_event(event);
            return;
        }
        // 原生控件通过定时器提交拖动位置，关闭跟踪时改为松手提交。
        if (captured && event.Type == DuiLib::UIEVENT_TIMER && event.wParam == DEFAULT_TIMERID && !track_drag) return;
        if (captured && event.Type == DuiLib::UIEVENT_BUTTONUP) {
            // 先按松手坐标重新计算偏移，防止末次移动未经过原生定时器。
            DuiLib::TEventUI move = event;
            move.Type = DuiLib::UIEVENT_MOUSEMOVE;
            DuiLib::CScrollBarUI::DoEvent(move);
            SetScrollPos(m_nLastScrollPos + m_nLastScrollOffset);
        }
        ComponentControl<DuiLib::CScrollBarUI>::DoEvent(event);
    }

private:
    int position_ = 0;
    int value_ = 0;
};

// 容器页区供原生子窗口裁剪；普通控件使用完整客户区。
class ComponentContentBounds {
public:
    virtual ~ComponentContentBounds() = default;
    virtual RECT content_bounds() const = 0;
};

class GroupBoxControl final : public ComponentControl<DuiLib::CContainerUI>, public ExtendedControl {
public:
    void SetAttribute(LPCTSTR name, LPCTSTR value) override {
        if (_tcsicmp(name, L"align") == 0) {
            alignment_ = _tcsicmp(value, L"right") == 0 ? DT_RIGHT
                : _tcsicmp(value, L"center") == 0 ? DT_CENTER : DT_LEFT;
            Invalidate();
            return;
        }
        if (_tcsicmp(name, L"font") == 0) {
            font_ = _ttoi(value);
            Invalidate();
            return;
        }
        if (_tcsicmp(name, L"textcolor") == 0) {
            color_ = static_cast<DWORD>(std::wcstoul(*value == L'#' ? value + 1 : value, nullptr, 16));
            Invalidate();
            return;
        }
        ComponentControl::SetAttribute(name, value);
    }

    UINT GetTextStyle() const { return alignment_; }

    bool extended_integer(const char* name, int& result) const override {
        if (std::strcmp(name, "alignment") == 0) {
            result = alignment_ == DT_CENTER ? 1 : alignment_ == DT_RIGHT ? 2 : 0;
        } else if (std::strcmp(name, "text_color") == 0) {
            result = color_ ? static_cast<int>(option_gdi_color(color_)) : -16777216;
        } else {
            return false;
        }
        return true;
    }

private:
    UINT alignment_ = DT_LEFT;
    DWORD color_ = 0xff202124;
    int font_ = 0;

public:
    void PaintText(HDC dc) override {
        auto* manager = GetManager();
        if (manager == nullptr) return;
        const auto text = GetText();
        RECT bounds = GetPos();
        RECT frame = bounds;
        const auto* font = manager->GetFontInfo(font_);
        const int text_height = font ? font->tm.tmHeight : 16;
        frame.top += text.IsEmpty() ? 0 : text_height / 2;
        if (frame.top >= frame.bottom) return;
        if (text.IsEmpty()) {
            DuiLib::CRenderEngine::DrawRect(dc, frame, 1, 0xFF9AA5B1);
            return;
        }
        RECT caption = {0, 0, 0, 0};
        DuiLib::CRenderEngine::DrawText(dc, manager, caption, text.GetData(), color_, font_, DT_SINGLELINE | DT_CALCRECT);
        const int width = (std::clamp)(static_cast<int>(caption.right - caption.left) + 8, 0,
                                        (std::max)(0, static_cast<int>(bounds.right - bounds.left) - 12));
        int left = bounds.left + 6;
        if (GetTextStyle() & DT_CENTER) left = (bounds.left + bounds.right - width) / 2;
        if (GetTextStyle() & DT_RIGHT) left = bounds.right - width - 6;
        caption = {left, bounds.top, left + width, bounds.top + text_height};
        const int saved = ::SaveDC(dc);
        if (saved != 0) ::ExcludeClipRect(dc, caption.left, caption.top, caption.right, caption.bottom);
        DuiLib::CRenderEngine::DrawRect(dc, frame, 1, 0xFF9AA5B1);
        if (saved != 0) ::RestoreDC(dc, saved);
        if (width <= 8) return;
        caption.left += 4;
        caption.right -= 4;
        DuiLib::CRenderEngine::DrawText(dc, manager, caption, text.GetData(), color_, font_, DT_SINGLELINE | DT_END_ELLIPSIS);
    }
};

}  // namespace sulang::dui

#include "dui_extended_controls.h"
#include "dui_native_controls.h"

namespace sulang::dui {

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
            return new EditComponentControl<DuiLib::CEditUI>();
        }
        if (_tcsicmp(pstrClass, _T("RichEdit")) == 0) {
            return new EditComponentControl<DuiLib::CRichEditUI>();
        }
        if (_tcsicmp(pstrClass, _T("Progress")) == 0) return new ProgressSkinControl();
        if (_tcsicmp(pstrClass, _T("Slider")) == 0) return new SliderSkinControl();
        if (_tcsicmp(pstrClass, _T("ScrollBar")) == 0) return new ScrollBarSkinControl();
        if (_tcsicmp(pstrClass, _T("SuGroupBox")) == 0) return new GroupBoxControl();
        if (auto* control = create_extended_control(pstrClass)) return control;
        return create_native_control(pstrClass);
    }
};

inline bool attach_event_sink(
    DuiLib::CControlUI* control,
    SuDuiComponentEventSinkV1 sink,
    void* user_data,
    bool include_sender = true
) {
    if (control == nullptr || sink == nullptr) {
        return false;
    }
    if (auto* source = dynamic_cast<ComponentEventSource*>(control)) {
        source->set_event_sink(sink, user_data, include_sender);
        return true;
    }
    return false;
}

}  // namespace sulang::dui
