#include "sample_component.h"

#include <cstring>

BEGIN_MESSAGE_MAP(CSuSampleButton, CButton)
    ON_WM_LBUTTONUP()
END_MESSAGE_MAP()

void CSuSampleButton::OnLButtonUp(UINT flags, CPoint point) {
    CButton::OnLButtonUp(flags, point);
    const std::string arguments = "[\"" + std::to_string(GetDlgCtrlID()) + "\"]";
    emit_event("sample_activated", arguments.c_str());
}

int CSuSampleButton::set_property_json(const char* name, const char* value_json) {
    if (name == nullptr || value_json == nullptr || std::strcmp(name, "accent") != 0) {
        return -1;
    }
    accent_ = value_json;
    Invalidate();
    return 0;
}

int CSuSampleButton::call_method_json(
    const char* name,
    const char* arguments_json,
    char* result,
    size_t result_size
) {
    if (name == nullptr || std::strcmp(name, "set_accent") != 0) {
        return -1;
    }
    const int status = set_property_json("accent", arguments_json);
    if (result != nullptr && result_size > 0) {
        result[0] = '\0';
    }
    return status;
}
