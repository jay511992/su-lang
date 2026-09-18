#include "sample_component.h"

#include <atlconv.h>
#include <cstdlib>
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
    if (name == nullptr || value_json == nullptr) {
        return -1;
    }
    if (std::strcmp(name, "font_family") == 0) {
        const size_t length = std::strlen(value_json);
        if (length < 2 || value_json[0] != '"' || value_json[length - 1] != '"') {
            return -2;
        }
        const std::string utf8(value_json + 1, length - 2);
        USES_CONVERSION;
        CString family;
        family = CA2W(utf8.c_str(), CP_UTF8);
        family.Trim();
        if (family.IsEmpty()
            || !apply_font(family, font_size_, font_bold_, font_italic_, font_underline_)) {
            return -2;
        }
        font_family_ = family;
        return 0;
    }
    if (std::strcmp(name, "font_size") == 0) {
        char* end = nullptr;
        const long size = std::strtol(value_json, &end, 10);
        if (end == value_json || *end != '\0' || size < 6 || size > 72) {
            return -2;
        }
        if (!apply_font(
                font_family_, static_cast<int>(size), font_bold_, font_italic_, font_underline_)) {
            return -2;
        }
        font_size_ = static_cast<int>(size);
        return 0;
    }
    if (std::strcmp(name, "font_bold") == 0
        || std::strcmp(name, "font_italic") == 0
        || std::strcmp(name, "font_underline") == 0) {
        bool value = false;
        if (std::strcmp(value_json, "true") == 0) {
            value = true;
        } else if (std::strcmp(value_json, "false") != 0) {
            return -2;
        }
        const bool bold = std::strcmp(name, "font_bold") == 0 ? value : font_bold_;
        const bool italic = std::strcmp(name, "font_italic") == 0 ? value : font_italic_;
        const bool underline = std::strcmp(name, "font_underline") == 0 ? value : font_underline_;
        if (!apply_font(font_family_, font_size_, bold, italic, underline)) {
            return -2;
        }
        font_bold_ = bold;
        font_italic_ = italic;
        font_underline_ = underline;
        return 0;
    }
    if (std::strcmp(name, "accent") == 0) {
        accent_ = value_json;
        Invalidate();
        return 0;
    }
    return -1;
}

bool CSuSampleButton::apply_font(
    const CString& family, int size, bool bold, bool italic, bool underline
) {
    LOGFONT description{};
    description.lfHeight = size * 10;
    description.lfWeight = bold ? FW_BOLD : FW_NORMAL;
    description.lfItalic = italic ? TRUE : FALSE;
    description.lfUnderline = underline ? TRUE : FALSE;
    wcsncpy_s(
        description.lfFaceName,
        _countof(description.lfFaceName),
        family.GetString(),
        _TRUNCATE
    );
    CFont next_font;
    if (!next_font.CreatePointFontIndirect(&description)) {
        return false;
    }
    CFont* previous_font = GetFont();
    SetFont(&next_font, TRUE);
    if (previous_font == &font_) {
        SetFont(nullptr, FALSE);
    }
    font_.DeleteObject();
    font_.Attach(static_cast<HFONT>(next_font.Detach()));
    SetFont(&font_, TRUE);
    return true;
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
