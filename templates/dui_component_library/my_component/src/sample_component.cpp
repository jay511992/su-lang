#include "sample_component.h"

#include <cstring>

void CSuSampleButton::DoEvent(DuiLib::TEventUI& event) {
    if (event.Type == DuiLib::UIEVENT_BUTTONUP) {
        const std::string arguments = "[" + sulang::dui::json_string_value(GetName().GetData()) + "]";
        emit_event("sample_activated", arguments.c_str());
    }
    DuiLib::CButtonUI::DoEvent(event);
}

int CSuSampleButton::set_property_json(const char* name, const char* value_json) {
    if (name == nullptr || value_json == nullptr) {
        return sulang::dui::kInvalidValue;
    }
    if (std::strcmp(name, "accent") == 0) {
        std::wstring value;
        if (!sulang::dui::json_string(value_json, value)) {
            return sulang::dui::kInvalidValue;
        }
        uint32_t argb = 0;
        if (!sulang::dui::json_color(value_json, argb)) {
            return sulang::dui::kInvalidValue;
        }
        accent_ = value;
        SetBkColor(argb);
        Invalidate();
        return sulang::dui::kSuccess;
    }
    // 字体等通用属性由 DUI SDK 统一适配。
    return sulang::dui::ComponentControl<DuiLib::CButtonUI>::set_property_json(name, value_json);
}

int CSuSampleButton::call_method_json(
    const char* name,
    const char* arguments_json,
    char* result,
    size_t result_size
) {
    if (name != nullptr && std::strcmp(name, "set_accent") == 0) {
        return set_property_json("accent", arguments_json);
    }
    return sulang::dui::ComponentControl<DuiLib::CButtonUI>::call_method_json(
        name, arguments_json, result, result_size
    );
}
