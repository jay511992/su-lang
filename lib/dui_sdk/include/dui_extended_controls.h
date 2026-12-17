#pragma once

// 由 dui_component_sdk.h 引入，依赖 SDK 的属性与事件通道。
namespace sulang::dui {

inline void notify_component(DuiLib::CControlUI& control, LPCTSTR event, WPARAM value = 0) {
    if (auto* manager = control.GetManager()) manager->SendNotify(&control, event, value);
}

inline std::vector<std::wstring> split_component_text(const std::wstring& text, wchar_t delimiter) {
    std::vector<std::wstring> parts;
    if (text.empty()) return parts;
    size_t start = 0;
    for (;;) {
        const size_t end = text.find(delimiter, start);
        parts.push_back(text.substr(start, end - start));
        if (end == std::wstring::npos) return parts;
        start = end + 1;
    }
}

inline bool open_file_dialog(HWND owner, bool save, const std::wstring& title,
                             const std::wstring& directory, const std::wstring& filters,
                             const std::wstring& extension, std::wstring& filename,
                             int& filter_index, DWORD flags) {
    std::vector<wchar_t> buffer(32768);
    if (filename.size() >= buffer.size()) return false;
    std::copy(filename.begin(), filename.end(), buffer.begin());
    std::wstring filter = filters.empty() ? L"所有文件|*.*" : filters;
    std::replace(filter.begin(), filter.end(), L'|', L'\0');
    filter.push_back(L'\0');
    OPENFILENAMEW dialog{};
    dialog.lStructSize = sizeof(dialog);
    dialog.hwndOwner = owner;
    dialog.lpstrFilter = filter.c_str();
    const auto filter_count = 1 + (std::count)(filters.begin(), filters.end(), L'|') / 2;
    dialog.nFilterIndex = static_cast<DWORD>((std::min)(static_cast<ptrdiff_t>(filter_index), filter_count - 1) + 1);
    dialog.lpstrFile = buffer.data();
    dialog.nMaxFile = static_cast<DWORD>(buffer.size());
    dialog.lpstrTitle = title.empty() ? nullptr : title.c_str();
    dialog.lpstrInitialDir = directory.empty() ? nullptr : directory.c_str();
    dialog.lpstrDefExt = extension.empty() ? nullptr : extension.c_str();
    dialog.Flags = OFN_EXPLORER | flags;
    if (!(save ? ::GetSaveFileNameW(&dialog) : ::GetOpenFileNameW(&dialog))) return false;
    filename = buffer.data();
    filter_index = static_cast<int>(dialog.nFilterIndex) - 1;
    return true;
}

class ImageButtonControl final : public ComponentControl<DuiLib::CButtonUI>, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        LPCTSTR attribute = nullptr;
        if (std::strcmp(name, "image") == 0) attribute = L"normalimage";
        else if (std::strcmp(name, "hot_image") == 0) attribute = L"hotimage";
        else if (std::strcmp(name, "pushed_image") == 0) attribute = L"pushedimage";
        else if (std::strcmp(name, "disabled_image") == 0) attribute = L"disabledimage";
        if (!attribute) return kUnsupported;
        std::wstring value;
        if (!json_string(json, value)) return kInvalidValue;
        SetAttribute(attribute, resolve_image_path(value).c_str());
        RemoveCustomAttribute(attribute);
        AddCustomAttribute(attribute, value.c_str());
        Invalidate();
        return kSuccess;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        LPCTSTR attribute = nullptr;
        if (std::strcmp(name, "image") == 0) attribute = L"normalimage";
        else if (std::strcmp(name, "hot_image") == 0) attribute = L"hotimage";
        else if (std::strcmp(name, "pushed_image") == 0) attribute = L"pushedimage";
        else if (std::strcmp(name, "disabled_image") == 0) attribute = L"disabledimage";
        if (!attribute) return false;
        const auto* path = GetCustomAttribute(attribute);
        value = path ? path : L"";
        return true;
    }
};

class ShapeControl final : public ComponentControl<DuiLib::CContainerUI>, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "shape") == 0) {
            if (!json_int(json, shape_)) return kInvalidValue;
            shape_ = (std::clamp)(shape_, 0, 7);
        } else if (std::strcmp(name, "line_width") == 0) {
            if (!json_int(json, width_)) return kInvalidValue;
            width_ = (std::clamp)(width_, 0, 64);
        } else if (std::strcmp(name, "line_color") == 0) {
            if (!json_color(json, color_)) return kInvalidValue;
        } else if (std::strcmp(name, "fill_color") == 0) {
            uint32_t value = 0;
            if (!json_color(json, value)) return kInvalidValue;
            fill_color_ = value;
            use_fill_color_ = true;
        } else if (std::strcmp(name, "line_effect") == 0) {
            int effect = 0;
            if (!json_int(json, effect) || effect < 0 || effect > 2) return kInvalidValue;
            line_effect_ = effect;
        } else if (std::strcmp(name, "line_style") == 0) {
            int style = 0;
            if (!json_int(json, style) || style < 0 || style > 5) return kInvalidValue;
            line_style_ = style;
        } else {
            return kUnsupported;
        }
        Invalidate();
        return kSuccess;
    }

    void PaintBkColor(HDC dc) override {
        const RECT bounds = GetPos();
        if (use_fill_color_) ComponentControl::PaintBkColor(dc);
        RECT rc = bounds;
        if (shape_ == 1 || shape_ == 3 || shape_ == 5) {
            const LONG side = (std::min)(rc.right - rc.left, rc.bottom - rc.top);
            rc.right = rc.left + side;
            rc.bottom = rc.top + side;
        }
        constexpr int styles[] = {PS_NULL, PS_SOLID, PS_DASH, PS_DOT, PS_DASHDOT, PS_DASHDOTDOT};
        const DWORD fill = use_fill_color_ ? fill_color_ : GetBkColor();
        HBRUSH brush = (fill >> 24) ? ::CreateSolidBrush(option_gdi_color(fill)) : nullptr;
        const HGDIOBJ old_brush = ::SelectObject(dc, brush ? brush : ::GetStockObject(NULL_BRUSH));
        const int saved_background = ::SetBkMode(dc, TRANSPARENT);
        if (line_effect_ && line_style_) {
            // 两道相邻的系统高光和阴影形成边缘，填充在边缘下面绘制。
            const auto first = line_effect_ == 1 ? COLOR_3DSHADOW : COLOR_3DHIGHLIGHT;
            const auto second = line_effect_ == 1 ? COLOR_3DHIGHLIGHT : COLOR_3DSHADOW;
            const auto fill_pen = ::SelectObject(dc, ::GetStockObject(NULL_PEN));
            draw_outline(dc, rc);
            ::SelectObject(dc, fill_pen);
            ::SelectObject(dc, ::GetStockObject(NULL_BRUSH));
            draw_stroke(dc, rc, styles[line_style_], 1, ::GetSysColor(first));
            if (shape_ < 6) ::InflateRect(&rc, -1, -1);
            else ::OffsetRect(&rc, shape_ == 7, shape_ == 6);
            draw_stroke(dc, rc, styles[line_style_], 1, ::GetSysColor(second));
        } else {
            const int width = line_style_ == 1 ? width_ : 1;
            draw_stroke(dc, rc, color_ ? styles[line_style_] : PS_NULL, width, option_gdi_color(color_));
        }
        ::SetBkMode(dc, saved_background);
        ::SelectObject(dc, old_brush);
        if (brush) ::DeleteObject(brush);
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "line_color") != 0) return false;
        value = color_text(color_);
        return true;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "line_color") == 0 || std::strcmp(name, "fill_color") == 0) {
            const auto argb = std::strcmp(name, "line_color") == 0 ? color_ : use_fill_color_ ? fill_color_ : GetBkColor();
            value = argb ? static_cast<int>(option_gdi_color(argb)) : -16777216;
            return true;
        }
        if (std::strcmp(name, "shape") == 0) value = shape_;
        else if (std::strcmp(name, "line_width") == 0) value = width_;
        else if (std::strcmp(name, "line_effect") == 0) value = line_effect_;
        else if (std::strcmp(name, "line_style") == 0) value = line_style_;
        else return false;
        return true;
    }

private:
    void draw_stroke(HDC dc, const RECT& rc, int style, int width, COLORREF color) const {
        const HPEN pen = width && style != PS_NULL ? ::CreatePen(style, width, color) : nullptr;
        const HGDIOBJ old_pen = ::SelectObject(dc, pen ? pen : ::GetStockObject(NULL_PEN));
        draw_outline(dc, rc);
        ::SelectObject(dc, old_pen);
        if (pen) ::DeleteObject(pen);
    }

    void draw_outline(HDC dc, const RECT& rc) const {
        if (::IsRectEmpty(&rc)) return;
        if (shape_ == 2 || shape_ == 3) {
            ::Ellipse(dc, rc.left, rc.top, rc.right, rc.bottom);
        } else if (shape_ == 4 || shape_ == 5) {
            ::RoundRect(dc, rc.left, rc.top, rc.right, rc.bottom, 12, 12);
        } else if (shape_ == 6 || shape_ == 7) {
            const LONG x = rc.left + (rc.right - rc.left) / 2;
            const LONG y = rc.top + (rc.bottom - rc.top) / 2;
            ::MoveToEx(dc, shape_ == 6 ? rc.left : x, shape_ == 6 ? y : rc.top, nullptr);
            ::LineTo(dc, shape_ == 6 ? rc.right : x, shape_ == 6 ? y : rc.bottom);
        } else {
            ::Rectangle(dc, rc.left, rc.top, rc.right, rc.bottom);
        }
    }

    int shape_ = 0;
    int width_ = 1;
    int line_effect_ = 0;
    int line_style_ = 1;
    uint32_t color_ = 0xff64748b;
    uint32_t fill_color_ = 0;
    bool use_fill_color_ = false;
};

class CanvasControl final : public ComponentControl<DuiLib::CControlUI>, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "line_color") == 0) {
            return json_color(json, color_) ? kSuccess : kInvalidValue;
        }
        if (std::strcmp(name, "line_width") == 0) {
            if (!json_int(json, width_)) return kInvalidValue;
            width_ = (std::clamp)(width_, 1, 64);
            return kSuccess;
        }
        return kUnsupported;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "line_color") != 0) return false;
        value = color_text(color_);
        return true;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "line_color") == 0) {
            value = color_ ? static_cast<int>(option_gdi_color(color_)) : -16777216;
            return true;
        }
        if (std::strcmp(name, "line_width") != 0) return false;
        value = width_;
        return true;
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "clear") != 0) return kUnsupported;
        strokes_.clear();
        drawing_ = false;
        Invalidate();
        return kSuccess;
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        const RECT rc = GetPos();
        const POINT point{event.ptMouse.x - rc.left, event.ptMouse.y - rc.top};
        if (event.Type == DuiLib::UIEVENT_BUTTONDOWN && IsEnabled()) {
            strokes_.push_back({color_, width_, {point}});
            drawing_ = true;
        } else if (event.Type == DuiLib::UIEVENT_MOUSEMOVE && drawing_ && !strokes_.empty()) {
            if (::GetKeyState(VK_LBUTTON) < 0) {
                auto& points = strokes_.back().points;
                if (points.back().x != point.x || points.back().y != point.y) {
                    points.push_back(point);
                    Invalidate();
                }
            } else {
                drawing_ = false;
            }
        } else if (event.Type == DuiLib::UIEVENT_BUTTONUP && drawing_) {
            drawing_ = false;
        }
        ComponentControl::DoEvent(event);
    }

    void PaintText(HDC dc) override {
        const RECT rc = GetPos();
        RECT repaint{};
        if (::IntersectRect(&repaint, &rc, &m_rcPaint)) {
            ::OffsetRect(&repaint, -rc.left, -rc.top);
            if (auto* manager = GetManager()) {
                manager->SendNotify(this, L"canvasdraw", 0, reinterpret_cast<LPARAM>(&repaint));
            }
        }
        const int saved = ::SaveDC(dc);
        if (saved == 0) return;
        ::IntersectClipRect(dc, rc.left, rc.top, rc.right, rc.bottom);
        ::OffsetViewportOrgEx(dc, rc.left, rc.top, nullptr);
        for (const auto& stroke : strokes_) {
            if (stroke.points.size() < 2) continue;
            if (HPEN pen = ::CreatePen(PS_SOLID, stroke.width, option_gdi_color(stroke.color))) {
                const auto old = ::SelectObject(dc, pen);
                ::Polyline(dc, stroke.points.data(), static_cast<int>(stroke.points.size()));
                ::SelectObject(dc, old);
                ::DeleteObject(pen);
            }
        }
        ::RestoreDC(dc, saved);
    }

private:
    struct Stroke { uint32_t color; int width; std::vector<POINT> points; };
    std::vector<Stroke> strokes_;
    bool drawing_ = false;
    uint32_t color_ = 0xff202124;
    int width_ = 1;
};

class HyperlinkControl final : public ComponentControl<DuiLib::CButtonUI>, public ExtendedControl {
public:
    HyperlinkControl() {
        SetTextColor(0xff1559a5);
        SetHotTextColor(0xff0d407b);
    }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "url") != 0) return kUnsupported;
        return json_string(json, url_) ? kSuccess : kInvalidValue;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "url") != 0) return false;
        value = url_;
        return true;
    }

    bool Activate() override {
        return IsEnabled() && IsVisible() && open_link();
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "open") != 0) return kUnsupported;
        return open_link() ? kSuccess : kInvalidValue;
    }

private:
    bool open_link() {
        auto scheme = url_.substr(0, url_.find(L':'));
        for (auto& ch : scheme) {
            if (ch >= L'A' && ch <= L'Z') ch += L'a' - L'A';
        }
        if (scheme != L"http" && scheme != L"https" && scheme != L"mailto") return false;
        if (url_.find(L':') == std::wstring::npos) return false;
        auto* manager = GetManager();
        const auto result = ::ShellExecuteW(manager ? manager->GetPaintWindow() : nullptr,
                                            L"open", url_.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        if (reinterpret_cast<INT_PTR>(result) <= 32) return false;
        notify_component(*this, L"linkclicked");
        return true;
    }

    std::wstring url_;
};

class ColorPickerControl final : public ComponentControl<DuiLib::CButtonUI>, public ExtendedControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "allow_transparent") == 0) {
            if (!json_bool(json, transparent_)) return kInvalidValue;
            if (!transparent_ && color_ == 0) color_ = 0xff3399ff;
        } else if (std::strcmp(name, "color") == 0) {
            uint32_t color = 0;
            if (!json_color(json, color) || (color == 0 && !transparent_)) return kInvalidValue;
            color_ = color;
        } else return kUnsupported;
        Invalidate();
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "color") != 0) return false;
        value = color_ == 0 ? -16777216 : static_cast<int>(option_gdi_color(color_));
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "allow_transparent") != 0) return false;
        value = transparent_;
        return true;
    }

    bool Activate() override {
        return IsEnabled() && IsVisible() && select_color();
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "open") != 0) return kUnsupported;
        select_color();
        return kSuccess;
    }

    void PaintText(HDC dc) override {
        ComponentControl::PaintText(dc);
        const RECT rc = GetPos();
        const RECT chip{rc.left + 5, rc.top + 5, (std::min)(rc.left + 19, rc.right - 5), rc.bottom - 5};
        if (::IsRectEmpty(&chip)) return;
        if (color_ == 0) {
            ::FrameRect(dc, &chip, static_cast<HBRUSH>(::GetStockObject(GRAY_BRUSH)));
            ::MoveToEx(dc, chip.left, chip.bottom - 1, nullptr);
            ::LineTo(dc, chip.right, chip.top);
        } else if (auto brush = ::CreateSolidBrush(option_gdi_color(color_))) {
            ::FillRect(dc, &chip, brush);
            ::DeleteObject(brush);
        }
    }

private:
    bool select_color() {
        if (!GetManager() || !IsEnabled()) return false;
        if (transparent_ && ::GetKeyState(VK_SHIFT) < 0) {
            color_ = 0;
            Invalidate();
            notify_component(*this, L"colorchanged");
            return true;
        }
        CHOOSECOLORW dialog{};
        dialog.lStructSize = sizeof(dialog);
        dialog.hwndOwner = GetManager()->GetPaintWindow();
        dialog.rgbResult = option_gdi_color(color_);
        dialog.lpCustColors = custom_colors_;
        dialog.Flags = CC_FULLOPEN | CC_RGBINIT;
        if (!::ChooseColorW(&dialog)) return false;
        color_ = 0xff000000u | (GetRValue(dialog.rgbResult) << 16)
            | (GetGValue(dialog.rgbResult) << 8) | GetBValue(dialog.rgbResult);
        Invalidate();
        notify_component(*this, L"colorchanged");
        return true;
    }

    bool transparent_ = false;
    uint32_t color_ = 0xff3399ff;
    COLORREF custom_colors_[16]{};
};

// 功能组件保留设计器中的图标与属性，运行时不占用客户区。
class TimerControl final : public ComponentControl<DuiLib::CControlUI>, public ExtendedControl {
public:
    void DoInit() override {
        SetVisible(false);
        SetMouseEnabled(false);
    }

    void SetEnabled(bool enabled) override {
        ComponentControl::SetEnabled(enabled);
        reset_timer();
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        if (event.Type == DuiLib::UIEVENT_TIMER && event.wParam == 1 && active_ && IsEnabled()) {
            notify_component(*this, L"timertick");
            return;
        }
        ComponentControl::DoEvent(event);
    }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "interval") != 0) return kUnsupported;
        int interval = 0;
        if (!json_int(json, interval) || interval < 0) return kInvalidValue;
        interval_ = interval;
        requested_ = true;
        reset_timer();
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "interval") != 0) return false;
        value = interval_;
        return true;
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "start") == 0) requested_ = true;
        else if (std::strcmp(name, "stop") == 0) requested_ = false;
        else return kUnsupported;
        reset_timer();
        return kSuccess;
    }

private:
    void reset_timer() {
        auto* manager = GetManager();
        if (!manager) return;
        if (active_) manager->KillTimer(this, 1);
        active_ = requested_ && IsEnabled() && interval_ > 0
            && manager->SetTimer(this, 1, static_cast<UINT>(interval_));
    }

    int interval_ = 0;
    bool requested_ = true;
    bool active_ = false;
};

class CommonDialogControl final : public ComponentControl<DuiLib::CControlUI>, public ExtendedControl {
public:
    void DoInit() override {
        SetVisible(false);
        SetMouseEnabled(false);
    }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "dialog_type") == 0) {
            int value = 0;
            if (!json_int(json, value) || value < 0 || value > 2) return kInvalidValue;
            type_ = value;
            return kSuccess;
        }
        if (std::strcmp(name, "filter_index") == 0) {
            int value = 0;
            if (!json_int(json, value) || value < 0) return kInvalidValue;
            filter_index_ = value;
            return kSuccess;
        }
        if (std::strcmp(name, "font_color") == 0) {
            uint32_t color = 0;
            if (!json_color(json, color) || !color) return kInvalidValue;
            font_color_ = option_gdi_color(color);
            return kSuccess;
        }
        if (std::strcmp(name, "font_point_size") == 0) {
            int value = 0;
            if (!json_int(json, value) || value < 1 || value > 3276) return kInvalidValue;
            font_size_ = value;
            return kSuccess;
        }
        if (auto* flag = file_option(name)) return json_bool(json, *flag) ? kSuccess : kInvalidValue;
        auto* target = text_property(name);
        return !target ? kUnsupported : json_string(json, *target) ? kSuccess : kInvalidValue;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "dialog_type") == 0) value = type_;
        else if (std::strcmp(name, "filter_index") == 0) value = filter_index_;
        else if (std::strcmp(name, "font_color") == 0) value = static_cast<int>(font_color_);
        else if (std::strcmp(name, "font_point_size") == 0) value = font_size_;
        else return false;
        return true;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (const auto* target = text_property(name)) {
            value = *target;
            return true;
        }
        return false;
    }

    bool extended_bool(const char* name, bool& value) const override {
        const bool* flag = file_option(name);
        if (!flag) return false;
        value = *flag;
        return true;
    }

    int call_extended_method(const char* name, const char*, std::string& result) override {
        if (std::strcmp(name, "open") != 0) return kUnsupported;
        result = "false";
        if (!GetManager() || !IsEnabled()) return kSuccess;
        HWND owner = GetManager()->GetPaintWindow();
        if (type_ == 2) {
            result = choose_font(owner) ? "true" : "false";
            return kSuccess;
        }
        const bool save = type_ == 1;
        DWORD flags = 0;
        if (overwrite_prompt_ && save) flags |= OFN_OVERWRITEPROMPT;
        if (file_must_exist_ && !save) flags |= OFN_FILEMUSTEXIST;
        if (create_prompt_ && !save) flags |= OFN_CREATEPROMPT;
        if (path_must_exist_) flags |= OFN_PATHMUSTEXIST;
        if (no_change_dir_) flags |= OFN_NOCHANGEDIR;
        const bool accepted = open_file_dialog(owner,
            save, GetText().GetData(), directory_, filter_, extension_, path_, filter_index_, flags);
        result = accepted ? "true" : "false";
        return kSuccess;
    }

private:
    bool choose_font(HWND owner) {
        LOGFONTW font{};
        int dpi = 96;
        if (HDC dc = ::GetDC(owner)) {
            dpi = ::GetDeviceCaps(dc, LOGPIXELSY);
            ::ReleaseDC(owner, dc);
        }
        font.lfHeight = -::MulDiv(font_size_, dpi, 72);
        font.lfCharSet = DEFAULT_CHARSET;
        font.lfWeight = font_bold_ ? FW_BOLD : FW_NORMAL;
        font.lfItalic = font_italic_;
        font.lfUnderline = font_underline_;
        font.lfStrikeOut = font_strike_out_;
        ::wcsncpy_s(font.lfFaceName, font_name_.c_str(), _TRUNCATE);
        CHOOSEFONTW dialog{};
        dialog.lStructSize = sizeof(dialog);
        dialog.hwndOwner = owner;
        dialog.lpLogFont = &font;
        dialog.Flags = CF_SCREENFONTS | CF_EFFECTS | CF_INITTOLOGFONTSTRUCT;
        dialog.rgbColors = font_color_;
        if (!::ChooseFontW(&dialog)) return false;
        font_name_ = font.lfFaceName;
        font_size_ = (dialog.iPointSize + 5) / 10;
        font_color_ = dialog.rgbColors;
        font_bold_ = font.lfWeight >= FW_BOLD;
        font_italic_ = font.lfItalic != 0;
        font_underline_ = font.lfUnderline != 0;
        font_strike_out_ = font.lfStrikeOut != 0;
        return true;
    }

    template<class Self>
    static auto text_property_for(Self& self, const char* name) -> decltype(&self.path_) {
        if (std::strcmp(name, "font_name") == 0) return &self.font_name_;
        if (std::strcmp(name, "selected_path") == 0) return &self.path_;
        if (std::strcmp(name, "directory") == 0) return &self.directory_;
        if (std::strcmp(name, "filter") == 0) return &self.filter_;
        if (std::strcmp(name, "default_extension") == 0) return &self.extension_;
        return nullptr;
    }

    std::wstring* text_property(const char* name) { return text_property_for(*this, name); }
    const std::wstring* text_property(const char* name) const { return text_property_for(*this, name); }

    template<class Self>
    static auto file_option_for(Self& self, const char* name) -> decltype(&self.create_prompt_) {
        if (std::strcmp(name, "font_bold") == 0) return &self.font_bold_;
        if (std::strcmp(name, "font_italic") == 0) return &self.font_italic_;
        if (std::strcmp(name, "font_underline") == 0) return &self.font_underline_;
        if (std::strcmp(name, "font_strike_out") == 0) return &self.font_strike_out_;
        if (std::strcmp(name, "create_prompt") == 0) return &self.create_prompt_;
        if (std::strcmp(name, "file_must_exist") == 0) return &self.file_must_exist_;
        if (std::strcmp(name, "overwrite_prompt") == 0) return &self.overwrite_prompt_;
        if (std::strcmp(name, "path_must_exist") == 0) return &self.path_must_exist_;
        if (std::strcmp(name, "no_change_dir") == 0) return &self.no_change_dir_;
        return nullptr;
    }

    bool* file_option(const char* name) { return file_option_for(*this, name); }
    const bool* file_option(const char* name) const { return file_option_for(*this, name); }

    bool create_prompt_ = false;
    bool file_must_exist_ = true;
    bool overwrite_prompt_ = true;
    bool path_must_exist_ = true;
    bool no_change_dir_ = true;
    int filter_index_ = 0;
    int font_size_ = 9;
    COLORREF font_color_ = RGB(0, 0, 0);
    bool font_bold_ = false;
    bool font_italic_ = false;
    bool font_underline_ = false;
    bool font_strike_out_ = false;
    std::wstring font_name_ = L"宋体";
    std::wstring path_, directory_, filter_, extension_;
    int type_ = 0;
};

inline DuiLib::CControlUI* create_extended_control(LPCTSTR name) {
    if (_tcsicmp(name, L"SuImageButton") == 0) return new ImageButtonControl();
    if (_tcsicmp(name, L"SuShape") == 0) return new ShapeControl();
    if (_tcsicmp(name, L"SuCanvas") == 0) return new CanvasControl();
    if (_tcsicmp(name, L"SuHyperlink") == 0) return new HyperlinkControl();
    if (_tcsicmp(name, L"SuColorPicker") == 0) return new ColorPickerControl();
    if (_tcsicmp(name, L"SuTimer") == 0) return new TimerControl();
    if (_tcsicmp(name, L"SuCommonDialog") == 0) return new CommonDialogControl();
    return nullptr;
}

}  // namespace sulang::dui
