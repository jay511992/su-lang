#pragma once

// 原生子窗口承载系统控件，统一处理裁剪、布局和消息转发。
namespace sulang::dui {

class NativeControl : public ComponentControl<DuiLib::CContainerUI>, public ExtendedControl {
public:
    ~NativeControl() override {
        if (host_) ::DestroyWindow(host_);
    }

    UINT GetControlFlags() const override { return focus_flags(ComponentControl::GetControlFlags() | UIFLAG_TABSTOP); }

    void DoInit() override {
        if (host_ || !GetManager()) return;
        const INITCOMMONCONTROLSEX classes{sizeof(classes), ICC_WIN95_CLASSES | ICC_DATE_CLASSES};
        ::InitCommonControlsEx(&classes);
        host_ = ::CreateWindowExW(0, L"STATIC", nullptr,
            WS_CHILD | WS_CLIPCHILDREN | WS_CLIPSIBLINGS, 0, 0, 0, 0,
            GetManager()->GetPaintWindow(), nullptr, ::GetModuleHandleW(nullptr), nullptr);
        if (!host_) return;
        ::SetWindowSubclass(host_, host_proc, 1, reinterpret_cast<DWORD_PTR>(this));
        GetManager()->AddNativeWindow(this, host_);
        initialize_native();
        sync_native();
    }

    void SetPos(RECT rc, bool invalidate = true) override {
        ComponentControl::SetPos(rc, invalidate);
        sync_native();
    }

    void SetVisible(bool visible) override {
        ComponentControl::SetVisible(visible);
        sync_native();
    }

    void SetInternVisible(bool visible) override {
        ComponentControl::SetInternVisible(visible);
        sync_native();
    }

    void SetEnabled(bool enabled) override {
        ComponentControl::SetEnabled(enabled);
        if (host_) ::EnableWindow(host_, enabled);
        if (child_) ::EnableWindow(child_, enabled);
    }

    void SetFocus() override {
        ComponentControl::SetFocus();
        if (child_ && IsEnabled() && IsVisible()) ::SetFocus(child_);
    }

    void DoEvent(DuiLib::TEventUI& event) override {
        ComponentControl::DoEvent(event);
        if (event.Type == DuiLib::UIEVENT_SETFOCUS && child_ && IsEnabled()
            && IsVisible() && !::IsChild(host_, ::GetFocus())) {
            ::SetFocus(child_);
        }
    }

protected:
    virtual void initialize_native() = 0;
    virtual LRESULT native_notify(NMHDR&) { return 0; }
    virtual void native_command(WORD) {}

    HWND create_child(PCWSTR window_class, DWORD styles, DWORD extended = 0) {
        if (!host_) return nullptr;
        child_ = ::CreateWindowExW(extended, window_class, nullptr, WS_CHILD | WS_VISIBLE | styles,
            0, 0, 0, 0, host_, nullptr, ::GetModuleHandleW(nullptr), nullptr);
        if (child_) {
            ::SendMessageW(child_, WM_SETFONT, reinterpret_cast<WPARAM>(::GetStockObject(DEFAULT_GUI_FONT)), FALSE);
            ::SetWindowSubclass(child_, child_proc, 1, reinterpret_cast<DWORD_PTR>(this));
            ::EnableWindow(child_, IsEnabled());
        }
        return child_;
    }

    HWND child() const { return child_; }

    virtual RECT native_bounds() const { return GetPos(); }

private:
    void sync_native() {
        if (!host_) return;
        const RECT rc = native_bounds();
        RECT clipped = rc;
        for (auto* parent = GetParent(); parent; parent = parent->GetParent()) {
            const auto* content = dynamic_cast<const ComponentContentBounds*>(parent);
            const RECT bounds = content ? content->content_bounds() : parent->GetPos();
            if (!parent->IsVisible() || !::IntersectRect(&clipped, &clipped, &bounds)) {
                ::SetRectEmpty(&clipped);
                break;
            }
        }
        const bool visible = IsVisible() && !::IsRectEmpty(&clipped);
        if (!visible) {
            ::ShowWindow(host_, SW_HIDE);
            return;
        }
        const int width = rc.right - rc.left;
        const int height = rc.bottom - rc.top;
        ::SetWindowPos(host_, nullptr, clipped.left, clipped.top,
                       clipped.right - clipped.left, clipped.bottom - clipped.top,
                       SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW);
        if (child_) {
            ::SetWindowPos(child_, nullptr, rc.left - clipped.left, rc.top - clipped.top,
                           width, height, SWP_NOZORDER | SWP_NOACTIVATE);
        }
    }

    static LRESULT CALLBACK host_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp,
                                     UINT_PTR id, DWORD_PTR data) {
        auto& self = *reinterpret_cast<NativeControl*>(data);
        if (msg == WM_SETCURSOR && LOWORD(lp) == HTCLIENT && self.apply_custom_cursor()) return TRUE;
        if (msg == WM_NOTIFY && lp) {
            auto& notification = *reinterpret_cast<NMHDR*>(lp);
            if (notification.hwndFrom == self.child_) return self.native_notify(notification);
        }
        if (msg == WM_COMMAND && reinterpret_cast<HWND>(lp) == self.child_) self.native_command(HIWORD(wp));
        if (msg == WM_NCDESTROY) {
            if (auto* manager = self.GetManager()) manager->RemoveNativeWindow(hwnd);
            self.host_ = nullptr;
            self.child_ = nullptr;
            ::RemoveWindowSubclass(hwnd, host_proc, id);
        }
        return ::DefSubclassProc(hwnd, msg, wp, lp);
    }

    static LRESULT CALLBACK child_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp,
                                      UINT_PTR id, DWORD_PTR data) {
        auto& self = *reinterpret_cast<NativeControl*>(data);
        if (msg == WM_SETCURSOR && LOWORD(lp) == HTCLIENT && self.apply_custom_cursor()) return TRUE;
        if (self.IsEnabled()) {
            if (const auto* event = native_interaction_event(msg)) {
                self.emit_named_event(event);
                if (!::IsWindow(hwnd)) return 0;
            }
        }
        switch (msg) {
        case WM_SETFOCUS:
            if (auto* manager = self.GetManager()) manager->SetFocus(&self, false);
            break;
        case WM_KILLFOCUS:
            if (auto* manager = self.GetManager(); manager && manager->GetFocus() == &self
                && !::IsChild(self.host_, reinterpret_cast<HWND>(wp))) {
                manager->SetFocus(nullptr);
            }
            break;
        case WM_NCDESTROY:
            self.child_ = nullptr;
            ::RemoveWindowSubclass(hwnd, child_proc, id);
            break;
        default: break;
        }
        return ::DefSubclassProc(hwnd, msg, wp, lp);
    }

    HWND host_ = nullptr;
    HWND child_ = nullptr;
};

inline bool component_date(const std::wstring& text, SYSTEMTIME& result) {
    if (text.size() != 10 || text[4] != L'-' || text[7] != L'-') return false;
    for (size_t index = 0; index < text.size(); ++index) {
        if (index != 4 && index != 7 && (text[index] < L'0' || text[index] > L'9')) return false;
    }
    SYSTEMTIME candidate{};
    candidate.wYear = static_cast<WORD>(std::stoi(text.substr(0, 4)));
    candidate.wMonth = static_cast<WORD>(std::stoi(text.substr(5, 2)));
    candidate.wDay = static_cast<WORD>(std::stoi(text.substr(8, 2)));
    FILETIME file_time{};
    if (!::SystemTimeToFileTime(&candidate, &file_time)) return false;
    result = candidate;
    return true;
}

class DateControl final : public NativeControl {
public:
    explicit DateControl(bool calendar) : calendar_(calendar) {}

    int set_extended_property(const char* name, const char* json) override {
        if (calendar_) {
            const int result = set_calendar_property(name, json);
            if (result != kUnsupported) return result;
        }
        const bool minimum = std::strcmp(name, "minimum_date") == 0;
        const bool maximum = std::strcmp(name, "maximum_date") == 0;
        if (!minimum && !maximum && std::strcmp(name, "date") != 0) return kUnsupported;
        std::wstring value;
        SYSTEMTIME date{};
        if (!json_string(json, value) || (!value.empty() && !component_date(value, date))) return kInvalidValue;
        if (minimum || maximum) {
            dates_[maximum ? 1 : 0] = date;
            if (date.wYear && dates_[0].wYear && dates_[1].wYear
                && date_value(dates_[0]) > date_value(dates_[1])) {
                dates_[maximum ? 0 : 1] = date;
            }
            const WPARAM flags = (dates_[0].wYear ? GDTR_MIN : 0) | (dates_[1].wYear ? GDTR_MAX : 0);
            ::SendMessageW(child(), calendar_ ? MCM_SETRANGE : DTM_SETRANGE, flags,
                           reinterpret_cast<LPARAM>(dates_));
            date = selected_date();
        } else if (value.empty()) {
            ::GetLocalTime(&date);
        }
        if (dates_[0].wYear && date_value(date) < date_value(dates_[0])) date = dates_[0];
        if (dates_[1].wYear && date_value(date) > date_value(dates_[1])) date = dates_[1];
        if (date.wYear) {
            ::SendMessageW(child(), calendar_ ? MCM_SETCURSEL : DTM_SETSYSTEMTIME, GDT_VALID,
                           reinterpret_cast<LPARAM>(&date));
        }
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (!calendar_) return false;
        if (std::strcmp(name, "first_day_of_week") == 0) value = first_day_;
        else if (std::strcmp(name, "month_step") == 0) value = month_step_;
        else return false;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (!calendar_) return false;
        const DWORD flag = calendar_style_flag(name);
        if (!flag) return false;
        value = (calendar_style_ & flag) != 0;
        return true;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        SYSTEMTIME date{};
        if (std::strcmp(name, "minimum_date") == 0) date = dates_[0];
        else if (std::strcmp(name, "maximum_date") == 0) date = dates_[1];
        else if (std::strcmp(name, "date") == 0) {
            date = selected_date();
        } else if (calendar_ && std::strcmp(name, "today") == 0) {
            if (child()) ::SendMessageW(child(), MCM_GETTODAY, 0, reinterpret_cast<LPARAM>(&date));
            else if (today_.wYear) date = today_;
            else ::GetLocalTime(&date);
        } else return false;
        if (date.wYear == 0) value.clear();
        else {
            wchar_t text[16]{};
            ::swprintf_s(text, L"%04u-%02u-%02u", static_cast<unsigned>(date.wYear),
                         static_cast<unsigned>(date.wMonth), static_cast<unsigned>(date.wDay));
            value = text;
        }
        return true;
    }

protected:
    void initialize_native() override {
        create_child(calendar_ ? MONTHCAL_CLASSW : DATETIMEPICK_CLASSW,
                     calendar_ ? calendar_style_ : DTS_SHORTDATEFORMAT);
        if (calendar_ && child()) {
            ::SendMessageW(child(), MCM_SETFIRSTDAYOFWEEK, 0, first_day_);
            ::SendMessageW(child(), MCM_SETMONTHDELTA, month_step_, 0);
            if (today_.wYear) ::SendMessageW(child(), MCM_SETTODAY, 0, reinterpret_cast<LPARAM>(&today_));
        }
    }

    LRESULT native_notify(NMHDR& msg) override {
        if (msg.code == (calendar_ ? MCN_SELCHANGE : DTN_DATETIMECHANGE)) {
            notify_component(*this, L"datechanged");
        }
        return 0;
    }

private:
    static DWORD calendar_style_flag(const char* name) {
        if (std::strcmp(name, "show_week_numbers") == 0) return MCS_WEEKNUMBERS;
        if (std::strcmp(name, "hide_today") == 0) return MCS_NOTODAY;
        if (std::strcmp(name, "hide_today_circle") == 0) return MCS_NOTODAYCIRCLE;
        return 0;
    }

    int set_calendar_property(const char* name, const char* json) {
        if (const DWORD flag = calendar_style_flag(name)) {
            bool enabled = false;
            if (!json_bool(json, enabled)) return kInvalidValue;
            calendar_style_ = enabled ? calendar_style_ | flag : calendar_style_ & ~flag;
            if (child()) {
                const auto style = ::GetWindowLongPtrW(child(), GWL_STYLE);
                const auto next = enabled ? style | flag : style & ~static_cast<LONG_PTR>(flag);
                if (next != style) {
                    ::SetWindowLongPtrW(child(), GWL_STYLE, next);
                    ::SetWindowPos(child(), nullptr, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
                    ::InvalidateRect(child(), nullptr, TRUE);
                }
            }
            return kSuccess;
        }
        if (std::strcmp(name, "today") == 0) {
            std::wstring value;
            SYSTEMTIME date{};
            if (!json_string(json, value) || (!value.empty() && !component_date(value, date))) return kInvalidValue;
            today_ = date;
            if (child()) {
                ::SendMessageW(child(), MCM_SETTODAY, 0, today_.wYear ? reinterpret_cast<LPARAM>(&today_) : 0);
            }
            return kSuccess;
        }
        const bool first_day = std::strcmp(name, "first_day_of_week") == 0;
        if (!first_day && std::strcmp(name, "month_step") != 0) return kUnsupported;
        int value = 0;
        if (!json_int(json, value)) return kInvalidValue;
        if (first_day) {
            first_day_ = (std::clamp)(value, 0, 6);
            if (child()) ::SendMessageW(child(), MCM_SETFIRSTDAYOFWEEK, 0, first_day_);
        } else {
            month_step_ = (std::clamp)(value, 1, 65535);
            if (child()) ::SendMessageW(child(), MCM_SETMONTHDELTA, month_step_, 0);
        }
        return kSuccess;
    }

    static unsigned date_value(const SYSTEMTIME& date) {
        return date.wYear * 10000u + date.wMonth * 100u + date.wDay;
    }

    SYSTEMTIME selected_date() const {
        SYSTEMTIME date{};
        ::SendMessageW(child(), calendar_ ? MCM_GETCURSEL : DTM_GETSYSTEMTIME,
                       0, reinterpret_cast<LPARAM>(&date));
        return date;
    }

    const bool calendar_;
    int first_day_ = 0;
    int month_step_ = 1;
    DWORD calendar_style_ = 0;
    SYSTEMTIME today_{};
    SYSTEMTIME dates_[2]{};
};

class SpinControl final : public NativeControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "orientation") == 0) {
            int orientation = 0;
            if (!json_int(json, orientation) || orientation < 0 || orientation > 1) return kInvalidValue;
            horizontal_ = orientation == 0;
            sync_style();
            return kSuccess;
        }
        if (std::strcmp(name, "hot_track") == 0) {
            if (!json_bool(json, hot_track_)) return kInvalidValue;
            sync_style();
            return kSuccess;
        }
        const bool minimum = std::strcmp(name, "minimum") == 0;
        const bool maximum = std::strcmp(name, "maximum") == 0;
        if (!minimum && !maximum && std::strcmp(name, "value") != 0) return kUnsupported;
        int value = 0;
        if (!json_int(json, value)) return kInvalidValue;
        if (minimum) {
            minimum_ = value;
            maximum_ = (std::max)(minimum_, maximum_);
        } else if (maximum) {
            maximum_ = value;
            minimum_ = (std::min)(maximum_, minimum_);
        }
        const int position = minimum || maximum ? current_value() : value;
        ::SendMessageW(child(), UDM_SETRANGE32, static_cast<WPARAM>(minimum_), maximum_);
        ::SendMessageW(child(), UDM_SETPOS32, 0, (std::clamp)(position, minimum_, maximum_));
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "orientation") == 0) value = horizontal_ ? 0 : 1;
        else if (std::strcmp(name, "minimum") == 0) value = minimum_;
        else if (std::strcmp(name, "maximum") == 0) value = maximum_;
        else if (std::strcmp(name, "value") == 0) value = current_value();
        else return false;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "hot_track") != 0) return false;
        value = hot_track_;
        return true;
    }

protected:
    void initialize_native() override {
        create_child(UPDOWN_CLASSW, UDS_ARROWKEYS | UDS_HOTTRACK | UDS_HORZ);
        ::SendMessageW(child(), UDM_SETRANGE32, static_cast<WPARAM>(minimum_), maximum_);
    }

    LRESULT native_notify(NMHDR& msg) override {
        if (msg.code == UDN_DELTAPOS) {
            const auto& delta = reinterpret_cast<const NMUPDOWN&>(msg);
            notify_component(*this, L"spinpressed", static_cast<WPARAM>(delta.iDelta < 0 ? -1 : 1));
        }
        return 0;
    }

private:
    void sync_style() {
        if (!child()) return;
        auto style = ::GetWindowLongPtrW(child(), GWL_STYLE) & ~(UDS_HORZ | UDS_HOTTRACK);
        if (horizontal_) style |= UDS_HORZ;
        if (hot_track_) style |= UDS_HOTTRACK;
        ::SetWindowLongPtrW(child(), GWL_STYLE, style);
        ::SetWindowPos(child(), nullptr, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }

    bool horizontal_ = true;
    bool hot_track_ = true;
    int current_value() const { return static_cast<int>(::SendMessageW(child(), UDM_GETPOS32, 0, 0)); }
    int minimum_ = 0;
    int maximum_ = 100;
};

class AnimationControl final : public NativeControl {
public:
    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "center_playback") == 0 || std::strcmp(name, "transparent_background") == 0) {
            const bool center = std::strcmp(name, "center_playback") == 0;
            auto& flag = center ? center_playback_ : transparent_background_;
            bool requested = false;
            if (!json_bool(json, requested)) return kInvalidValue;
            if (flag != requested) {
                flag = requested;
                if (child()) {
                    const auto style = ::GetWindowLongPtrW(child(), GWL_STYLE);
                    ::SetWindowLongPtrW(child(), GWL_STYLE, (style & ~(ACS_CENTER | ACS_TRANSPARENT)) | playback_style());
                    // 播放器在打开 AVI 时读取透明样式。重开资源以应用新的样式。
                    const bool resume = playing_;
                    load_file();
                    playing_ = resume;
                    update_playback();
                    ::InvalidateRect(child(), nullptr, TRUE);
                }
            }
            return kSuccess;
        }
        if (std::strcmp(name, "file_path") == 0) {
            if (!json_string(json, file_)) return kInvalidValue;
            const bool resume = playing_;
            const bool loaded = load_file();
            playing_ = resume;
            if (!loaded) return kInvalidValue;
        } else if (std::strcmp(name, "repeat_count") == 0) {
            if (!json_int(json, repeat_) || repeat_ < -1) return kInvalidValue;
        } else if (std::strcmp(name, "playing") == 0) {
            if (!json_bool(json, playing_)) return kInvalidValue;
        } else return kUnsupported;
        update_playback();
        return kSuccess;
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "play") == 0) playing_ = true;
        else if (std::strcmp(name, "stop") == 0) playing_ = false;
        else return kUnsupported;
        update_playback();
        return kSuccess;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "file_path") != 0) return false;
        value = file_;
        return true;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "repeat_count") != 0) return false;
        value = repeat_;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (std::strcmp(name, "playing") == 0) value = playing_;
        else if (std::strcmp(name, "center_playback") == 0) value = center_playback_;
        else if (std::strcmp(name, "transparent_background") == 0) value = transparent_background_;
        else return false;
        return true;
    }

protected:
    void initialize_native() override { create_child(ANIMATE_CLASSW, playback_style()); }

    void native_command(WORD code) override {
        if (code == ACN_STOP) playing_ = false;
    }

private:
    DWORD playback_style() const {
        return (center_playback_ ? ACS_CENTER : 0) | (transparent_background_ ? ACS_TRANSPARENT : 0);
    }

    bool load_file() {
        opened_ = false;
        ::SendMessageW(child(), ACM_OPENW, 0, 0);
        if (!file_.empty()) {
            const auto path = resolve_image_path(file_);
            opened_ = ::SendMessageW(child(), ACM_OPENW, 0, reinterpret_cast<LPARAM>(path.c_str())) != 0;
        }
        return file_.empty() || opened_;
    }

    void update_playback() {
        if (opened_ && playing_ && repeat_ != 0) {
            ::SendMessageW(child(), ACM_PLAY, static_cast<WPARAM>(repeat_), MAKELPARAM(0, -1));
        } else {
            ::SendMessageW(child(), ACM_STOP, 0, 0);
        }
    }

    std::wstring file_;
    int repeat_ = -1;
    bool playing_ = false;
    bool opened_ = false;
    bool center_playback_ = true;
    bool transparent_background_ = true;
};

// 文件、目录和驱动器共享选择状态。仅加载当前目录的直接子项。
class PathListControl final : public NativeControl {
public:
    enum class Kind { file, directory, drive };
    explicit PathListControl(Kind kind) : kind_(kind) {}

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "selected_path") == 0) {
            std::wstring path;
            if (!json_string(json, path)) return kInvalidValue;
            select_path(path);
        } else if (std::strcmp(name, "directory") == 0) {
            if (!json_string(json, directory_)) return kInvalidValue;
            refresh();
        } else if (std::strcmp(name, "pattern") == 0 && kind_ == Kind::file) {
            if (!json_string(json, pattern_)) return kInvalidValue;
            refresh();
        } else return kUnsupported;
        return kSuccess;
    }

    int call_extended_method(const char* name, const char*) override {
        if (std::strcmp(name, "refresh") != 0) return kUnsupported;
        refresh();
        return kSuccess;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "selected_path") == 0) value = selected_;
        else if (std::strcmp(name, "directory") == 0) value = directory_;
        else if (std::strcmp(name, "pattern") == 0) value = pattern_;
        else return false;
        return true;
    }

protected:
    void initialize_native() override {
        if (kind_ == Kind::drive) {
            create_child(WC_COMBOBOXW, CBS_DROPDOWNLIST | WS_VSCROLL);
            refresh();
        } else {
            create_child(WC_LISTBOXW, LBS_NOTIFY | LBS_NOINTEGRALHEIGHT | WS_VSCROLL, WS_EX_CLIENTEDGE);
        }
    }

    void native_command(WORD code) override {
        if (code == (kind_ == Kind::drive ? CBN_SELCHANGE : LBN_SELCHANGE)) {
            const auto index = ::SendMessageW(child(), message(LB_GETCURSEL, CB_GETCURSEL), 0, 0);
            selected_ = index >= 0 && static_cast<size_t>(index) < paths_.size() ? paths_[index] : L"";
            notify_component(*this, kind_ == Kind::file ? L"filechanged"
                : kind_ == Kind::directory ? L"directorychanged" : L"drivechanged");
        } else if (kind_ == Kind::file && code == LBN_DBLCLK) {
            notify_component(*this, L"filedoubleclick");
        }
    }

private:
    UINT message(UINT list, UINT combo) const { return kind_ == Kind::drive ? combo : list; }

    void select_path(const std::wstring& path) {
        int index = -1;
        for (size_t i = 0; !path.empty() && i < paths_.size(); ++i) {
            if (_wcsicmp(path.c_str(), paths_[i].c_str()) == 0) {
                index = static_cast<int>(i);
                break;
            }
        }
        if (path.empty() && kind_ == Kind::drive && !paths_.empty()) index = 0;
        ::SendMessageW(child(), message(LB_SETCURSEL, CB_SETCURSEL), static_cast<WPARAM>(index), 0);
        selected_ = index < 0 ? L"" : paths_[static_cast<size_t>(index)];
    }

    void refresh() {
        if (!child()) return;
        std::vector<std::pair<std::wstring, std::wstring>> entries;
        if (kind_ == Kind::drive) {
            const DWORD mask = ::GetLogicalDrives();
            for (unsigned i = 0; i < 26; ++i) {
                if (!(mask & (1u << i))) continue;
                const std::wstring label{static_cast<wchar_t>(L'A' + i), L':', L'\\'};
                entries.emplace_back(label, label);
            }
        } else if (!directory_.empty()) {
            std::wstring root = directory_;
            if (root.back() != L'\\' && root.back() != L'/') root += L'\\';
            const std::wstring pattern = kind_ == Kind::file && !pattern_.empty() ? pattern_ : L"*";
            if (pattern.find_first_of(L"\\/:") == std::wstring::npos) {
                WIN32_FIND_DATAW entry{};
                const HANDLE search = ::FindFirstFileW((root + pattern).c_str(), &entry);
                if (search != INVALID_HANDLE_VALUE) {
                    do {
                        const bool directory = (entry.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
                        if (directory != (kind_ == Kind::directory)) continue;
                        const std::wstring name = entry.cFileName;
                        if (name == L"." || name == L"..") continue;
                        entries.emplace_back(name, root + name);
                    } while (::FindNextFileW(search, &entry));
                    ::FindClose(search);
                }
            }
            std::sort(entries.begin(), entries.end());
        }
        const auto previous = selected_;
        ::SendMessageW(child(), WM_SETREDRAW, FALSE, 0);
        ::SendMessageW(child(), message(LB_RESETCONTENT, CB_RESETCONTENT), 0, 0);
        paths_.clear();
        for (const auto& [label, path] : entries) {
            const LRESULT index = ::SendMessageW(child(), message(LB_ADDSTRING, CB_ADDSTRING),
                                                 0, reinterpret_cast<LPARAM>(label.c_str()));
            if (index >= 0) paths_.push_back(path);
        }
        select_path(previous);
        ::SendMessageW(child(), WM_SETREDRAW, TRUE, 0);
        ::InvalidateRect(child(), nullptr, TRUE);
    }

    const Kind kind_;
    std::wstring directory_, selected_, pattern_ = L"*";
    std::vector<std::wstring> paths_;
};

class ChoiceControl final : public NativeControl, public ComponentContentBounds {
public:
    explicit ChoiceControl(bool tabs) : tabs_(tabs) {}

    RECT content_bounds() const override {
        RECT bounds = GetPos();
        if (tabs_) bounds.top = native_bounds().bottom;
        return bounds;
    }

    void SetVisible(bool visible) override {
        NativeControl::SetVisible(visible);
        update_pages();
    }

    void SetInternVisible(bool visible) override {
        NativeControl::SetInternVisible(visible);
        update_pages();
    }

    void bind_page(DuiLib::CControlUI* control, int page) {
        pages_.emplace_back(control, page);
        update_pages();
    }

    int set_extended_property(const char* name, const char* json) override {
        if (std::strcmp(name, "items") == 0) {
            std::vector<std::wstring> items;
            if (!json_string_array(json, items)) return kInvalidValue;
            replace_items(std::move(items));
        } else if (std::strcmp(name, "current_index") == 0) {
            int index = -1;
            if (!json_int(json, index)) return kInvalidValue;
            select(index);
        } else if (tabs_) {
            return kUnsupported;
        } else if (std::strcmp(name, "checked_indices") == 0) {
            std::wstring indices;
            if (!json_string(json, indices)) return kInvalidValue;
            update_checks(indices);
        } else if (std::strcmp(name, "single_check") == 0) {
            if (!json_bool(json, single_check_)) return kInvalidValue;
            enforce_single_check(first_checked());
        } else if (std::strcmp(name, "row_spacing") == 0) {
            int spacing = 0;
            if (!json_int(json, spacing)) return kInvalidValue;
            row_spacing_ = (std::clamp)(spacing, 0, 255);
            apply_row_spacing();
        } else if (std::strcmp(name, "text_color") == 0) {
            if (!json_color(json, text_color_)) return kInvalidValue;
            ListView_SetTextColor(child(), native_color(text_color_, COLOR_WINDOWTEXT));
        } else if (std::strcmp(name, "background_color") == 0) {
            if (!json_color(json, background_color_)) return kInvalidValue;
            apply_background();
        } else return kUnsupported;
        return kSuccess;
    }

    int call_extended_method(const char* name, const char*) override {
        if (tabs_ || std::strcmp(name, "clear") != 0) return kUnsupported;
        replace_items({});
        return kSuccess;
    }

    int call_extended_method(const char* name, const char* json, std::string& result) override {
        if (!tabs_) return list_command(name, json, result);
        if (std::strcmp(name, "tab_count") == 0) {
            result = std::to_string(titles_.size());
            return kSuccess;
        }
        const EventArguments args(json);
        const auto index = args.integer_value(0);
        const bool valid = index > 0 && static_cast<size_t>(index) <= titles_.size();
        if (std::strcmp(name, "tab_name") == 0) {
            result = json_string_value(valid ? titles_[static_cast<size_t>(index - 1)] : L"");
            return kSuccess;
        }
        if (std::strcmp(name, "set_tab_name") == 0) {
            result = "false";
            if (!valid) return kSuccess;
            const auto title = utf8_to_wide(args.string_value(1).c_str());
            TCITEMW item{};
            item.mask = TCIF_TEXT;
            item.pszText = const_cast<wchar_t*>(title.c_str());
            if (TabCtrl_SetItem(child(), static_cast<int>(index - 1), &item)) {
                titles_[static_cast<size_t>(index - 1)] = title;
                result = "true";
            }
            return kSuccess;
        }
        return kUnsupported;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "current_index") == 0) {
            value = tabs_ ? TabCtrl_GetCurSel(child()) : ListView_GetNextItem(child(), -1, LVNI_SELECTED);
            return true;
        }
        if (tabs_) return false;
        if (std::strcmp(name, "row_spacing") == 0) {
            value = row_spacing_;
        } else if (std::strcmp(name, "text_color") == 0) {
            value = static_cast<int>(ListView_GetTextColor(child()));
        } else if (std::strcmp(name, "background_color") == 0) {
            value = static_cast<int>(ListView_GetBkColor(child()));
        } else return false;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        if (tabs_ || std::strcmp(name, "single_check") != 0) return false;
        value = single_check_;
        return true;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (tabs_ || std::strcmp(name, "checked_indices") != 0) return false;
        value.clear();
        const int count = ListView_GetItemCount(child());
        for (int i = 0; i < count; ++i) {
            if (!ListView_GetCheckState(child(), i)) continue;
            if (!value.empty()) value += L',';
            value += std::to_wstring(i);
        }
        return true;
    }

    bool extended_strings(std::vector<std::wstring>& values) const override {
        values = titles_;
        return true;
    }

protected:
    void initialize_native() override {
        if (tabs_) {
            create_child(WC_TABCONTROLW, TCS_TABS);
        } else {
            create_child(WC_LISTVIEWW, LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS | LVS_NOCOLUMNHEADER, WS_EX_CLIENTEDGE);
            ListView_SetExtendedListViewStyle(child(), LVS_EX_CHECKBOXES | LVS_EX_FULLROWSELECT | LVS_EX_DOUBLEBUFFER);
            LVCOLUMNW column{};
            column.mask = LVCF_WIDTH;
            column.cx = 140;
            ListView_InsertColumn(child(), 0, &column);
        }
    }

    void SetPos(RECT rc, bool invalidate = true) override {
        NativeControl::SetPos(rc, invalidate);
        if (!tabs_ && child()) {
            RECT bounds{};
            ::GetClientRect(child(), &bounds);
            ListView_SetColumnWidth(child(), 0, bounds.right);
        }
    }

    RECT native_bounds() const override {
        RECT rc = GetPos();
#ifdef SULANG_DESIGNER_DPI
        const int header = ::MulDiv(28, SULANG_DESIGNER_DPI, 96);
#else
        constexpr int header = 28;
#endif
        if (tabs_) rc.bottom = (std::min)(rc.bottom, rc.top + header);
        return rc;
    }

    LRESULT native_notify(NMHDR& msg) override {
        if (building_) return 0;
        if (tabs_ && msg.code == NM_CLICK) {
            notify_component(*this, L"tabclick");
        } else if (tabs_ && msg.code == TCN_SELCHANGING) {
            bool allowed = true;
            if (auto* manager = GetManager()) {
                manager->SendNotify(this, L"tabchanging", 0, reinterpret_cast<LPARAM>(&allowed));
            }
            return allowed ? FALSE : TRUE;
        } else if (tabs_ && msg.code == TCN_SELCHANGE) {
            update_pages();
            notify_component(*this, L"tabchanged");
        } else if (!tabs_ && msg.code == NM_DBLCLK) {
            notify_component(*this, L"checklistdoubleclick");
        } else if (!tabs_ && msg.code == LVN_ITEMCHANGING) {
            // “允许”为假的项目拒绝用户改变勾选状态；程序内部修改时 building_ 已拦截在前。
            const auto& item = reinterpret_cast<const NMLISTVIEW&>(msg);
            const bool check_changed = (item.uChanged & LVIF_STATE)
                && (item.uOldState & LVIS_STATEIMAGEMASK) != (item.uNewState & LVIS_STATEIMAGEMASK);
            if (check_changed && !is_allowed(item.iItem)) return TRUE;
        } else if (!tabs_ && msg.code == LVN_ITEMCHANGED) {
            const auto& item = reinterpret_cast<const NMLISTVIEW&>(msg);
            if ((item.uNewState & LVIS_SELECTED) && !(item.uOldState & LVIS_SELECTED)) {
                notify_component(*this, L"checklistselection");
            }
            if ((item.uOldState & LVIS_STATEIMAGEMASK) != (item.uNewState & LVIS_STATEIMAGEMASK)) {
                enforce_single_check(item.iItem);
                notify_component(*this, L"checkstatechanged");
            }
        }
        return 0;
    }

private:
    void replace_items(std::vector<std::wstring> items) {
        building_ = true;
        ::SendMessageW(child(), WM_SETREDRAW, FALSE, 0);
        if (tabs_) TabCtrl_DeleteAllItems(child());
        else {
            ListView_DeleteAllItems(child());
            allowed_.clear();
        }
        for (size_t i = 0; i < items.size(); ++i) {
            if (tabs_) {
                TCITEMW item{};
                item.mask = TCIF_TEXT;
                item.pszText = items[i].data();
                TabCtrl_InsertItem(child(), i, &item);
            } else {
                LVITEMW item{};
                item.mask = LVIF_TEXT | LVIF_PARAM;
                item.iItem = static_cast<int>(i);
                item.pszText = items[i].data();
                insert_list_item(item);
            }
        }
        ::SendMessageW(child(), WM_SETREDRAW, TRUE, 0);
        ::InvalidateRect(child(), nullptr, TRUE);
        titles_ = std::move(items);
        building_ = false;
        update_pages();
    }

    void select(int index) {
        building_ = true;
        if (tabs_) {
            TabCtrl_SetCurSel(child(), index >= 0 && index < TabCtrl_GetItemCount(child()) ? index : -1);
        } else {
            ListView_SetItemState(child(), -1, 0, LVIS_SELECTED | LVIS_FOCUSED);
            if (index >= 0 && index < ListView_GetItemCount(child())) {
                ListView_SetItemState(child(), index, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
            }
        }
        building_ = false;
        update_pages();
    }

    void update_checks(const std::wstring& indices) {
        building_ = true;
        const int count = ListView_GetItemCount(child());
        for (int i = 0; i < count; ++i) ListView_SetCheckState(child(), i, FALSE);
        for (const auto& part : split_component_text(indices, L',')) {
            wchar_t* end = nullptr;
            const long index = std::wcstol(part.c_str(), &end, 10);
            if (!part.empty() && end && end != part.c_str() && !*end && index >= 0 && index < count) {
                ListView_SetCheckState(child(), index, TRUE);
            }
        }
        building_ = false;
    }

    // 列表命令统一入口：项目索引一律零基，越界返回失败值，与 duilib 列表框语义一致。
    int list_command(const char* name, const char* json, std::string& result) {
        const EventArguments args(json);
        const int count = ListView_GetItemCount(child());
        const auto bounded = [count](long long index) {
            return index >= 0 && index < count ? static_cast<int>(index) : -1;
        };
        if (std::strcmp(name, "item_count") == 0) {
            result = std::to_string(count);
        } else if (std::strcmp(name, "top_index") == 0) {
            result = std::to_string(ListView_GetTopIndex(child()));
        } else if (std::strcmp(name, "item_value") == 0) {
            LVITEMW item{};
            item.mask = LVIF_PARAM;
            item.iItem = bounded(args.integer_value(0));
            result = std::to_string(item.iItem < 0 || !ListView_GetItem(child(), &item) ? -1 : static_cast<int>(item.lParam));
        } else if (std::strcmp(name, "set_item_value") == 0) {
            LVITEMW item{};
            item.mask = LVIF_PARAM;
            item.iItem = bounded(args.integer_value(0));
            item.lParam = static_cast<LPARAM>(args.integer_value(1));
            result = ListView_SetItem(child(), &item) ? "true" : "false";
        } else if (std::strcmp(name, "item_text") == 0) {
            result = json_string_value(item_text(bounded(args.integer_value(0))));
        } else if (std::strcmp(name, "set_item_text") == 0) {
            const int index = bounded(args.integer_value(0));
            const auto text = utf8_to_wide(args.string_value(1).c_str());
            if (index >= 0) {
                LVITEMW item{};
                item.iSubItem = 0;
                item.pszText = const_cast<wchar_t*>(text.c_str());
                ::SendMessageW(child(), LVM_SETITEMTEXTW, static_cast<WPARAM>(index), reinterpret_cast<LPARAM>(&item));
            }
            result = index >= 0 ? "true" : "false";
        } else if (std::strcmp(name, "add_item") == 0 || std::strcmp(name, "insert_item") == 0) {
            const bool insert = std::strcmp(name, "insert_item") == 0;
            const long long requested = insert ? args.integer_value(0) : count;
            const int position = insert ? (requested < 0 || requested > count ? -1 : static_cast<int>(requested)) : count;
            const auto text = utf8_to_wide(args.string_value(insert ? 1 : 0).c_str());
            const int value = static_cast<int>(args.integer_value(insert ? 2 : 1));
            LVITEMW item{};
            item.mask = LVIF_TEXT | LVIF_PARAM;
            item.iItem = position;
            item.pszText = const_cast<wchar_t*>(text.c_str());
            item.lParam = static_cast<LPARAM>(value);
            result = std::to_string(position < 0 ? -1 : insert_list_item(item));
        } else if (std::strcmp(name, "delete_item") == 0) {
            const int index = bounded(args.integer_value(0));
            if (index >= 0) {
                building_ = true;
                ListView_DeleteItem(child(), index);
                building_ = false;
                if (static_cast<size_t>(index) < allowed_.size()) allowed_.erase(allowed_.begin() + index);
            }
            result = index >= 0 ? "true" : "false";
        } else if (std::strcmp(name, "select_item_text") == 0) {
            const auto prefix = utf8_to_wide(args.string_value(0).c_str());
            int found = -1;
            for (int i = 0; i < count && found < 0; ++i) {
                if (item_text(i).starts_with(prefix)) {
                    select(i);
                    found = i;
                }
            }
            result = std::to_string(found);
        } else if (std::strcmp(name, "set_top_index") == 0) {
            const int index = bounded(args.integer_value(0));
            if (index >= 0) ListView_EnsureVisible(child(), index, FALSE);
            result = index >= 0 ? "true" : "false";
        } else if (std::strcmp(name, "is_item_checked") == 0) {
            const int index = bounded(args.integer_value(0));
            result = index >= 0 && ListView_GetCheckState(child(), index) ? "true" : "false";
        } else if (std::strcmp(name, "set_item_checked") == 0) {
            const int index = bounded(args.integer_value(0));
            if (index >= 0) {
                const bool before = ListView_GetCheckState(child(), index) != 0;
                building_ = true;
                ListView_SetCheckState(child(), index, args.boolean_value(1, true));
                building_ = false;
                enforce_single_check(index);
                if (before != (ListView_GetCheckState(child(), index) != 0)) {
                    notify_component(*this, L"checkstatechanged");
                }
            }
            result = index >= 0 ? "true" : "false";
        } else if (std::strcmp(name, "is_item_allowed") == 0) {
            result = is_allowed(bounded(args.integer_value(0))) ? "true" : "false";
        } else if (std::strcmp(name, "set_item_allowed") == 0) {
            const int index = bounded(args.integer_value(0));
            if (index >= 0) allowed_[static_cast<size_t>(index)] = args.boolean_value(1, true);
            result = index >= 0 ? "true" : "false";
        } else return kUnsupported;
        return kSuccess;
    }

    // 插入条目并同步“允许”标记；返回实际插入位置，失败返回 -1。
    int insert_list_item(const LVITEMW& item) {
        const int index = ListView_InsertItem(child(), &item);
        if (index >= 0) allowed_.insert(allowed_.begin() + index, true);
        return index;
    }

    // MinGW 的 ListView_GetItemText 是语句宏，这里直接发 LVM_GETITEMTEXTW 以取得返回长度。
    std::wstring item_text(int index) const {
        std::wstring buffer(256, L'\0');
        while (index >= 0) {
            LVITEMW item{};
            item.iSubItem = 0;
            item.cchTextMax = static_cast<int>(buffer.size());
            item.pszText = buffer.data();
            const auto length = static_cast<int>(::SendMessageW(
                child(), LVM_GETITEMTEXTW, static_cast<WPARAM>(index), reinterpret_cast<LPARAM>(&item)));
            if (length < item.cchTextMax - 1) {
                buffer.resize(static_cast<size_t>(length));
                return buffer;
            }
            buffer.resize(buffer.size() * 2);
        }
        return {};
    }

    bool is_allowed(int index) const {
        return index >= 0 && (static_cast<size_t>(index) >= allowed_.size() || allowed_[static_cast<size_t>(index)]);
    }

    int first_checked() const {
        const int count = ListView_GetItemCount(child());
        for (int i = 0; i < count; ++i) {
            if (ListView_GetCheckState(child(), i)) return i;
        }
        return -1;
    }

    // 单选：只保留 index 的勾选，其余项目全部取消；不触发“选中状态被改变”事件。
    void enforce_single_check(int index) {
        if (!single_check_ || index < 0 || !ListView_GetCheckState(child(), index)) return;
        building_ = true;
        const int count = ListView_GetItemCount(child());
        for (int i = 0; i < count; ++i) {
            if (i != index && ListView_GetCheckState(child(), i)) ListView_SetCheckState(child(), i, FALSE);
        }
        building_ = false;
    }

    // 报表视图的行高跟随小图标列表的高度，用 1 像素宽的空图像列表撑出行间距。
    void apply_row_spacing() {
        if (auto* previous = ListView_SetImageList(child(), nullptr, LVSIL_SMALL)) ::ImageList_Destroy(previous);
        if (row_spacing_ <= 0) return;
        const int height = text_height() + row_spacing_;
        if (HIMAGELIST images = ::ImageList_Create(1, (std::max)(height, 1), ILC_COLOR32, 1, 1)) {
            ListView_SetImageList(child(), images, LVSIL_SMALL);
        }
    }

    int text_height() const {
        HDC dc = ::GetDC(child());
        if (!dc) return 0;
        auto* font = reinterpret_cast<HFONT>(::SendMessageW(child(), WM_GETFONT, 0, 0));
        auto* previous = font ? static_cast<HFONT>(::SelectObject(dc, font)) : nullptr;
        TEXTMETRICW metrics{};
        const int height = ::GetTextMetricsW(dc, &metrics) ? metrics.tmHeight : 0;
        if (previous) ::SelectObject(dc, previous);
        ::ReleaseDC(child(), dc);
        return height;
    }

    void apply_background() {
        const auto color = native_color(background_color_, COLOR_WINDOW);
        ListView_SetBkColor(child(), color);
        ListView_SetTextBkColor(child(), color);
    }

    // SuLang 颜色为 ARGB；0 表示透明，退回系统色。
    static COLORREF native_color(uint32_t argb, int system) {
        if (argb == 0) return ::GetSysColor(system);
        return RGB((argb >> 16) & 0xff, (argb >> 8) & 0xff, argb & 0xff);
    }

    void update_pages() {
        if (!tabs_) return;
        const int page = TabCtrl_GetCurSel(child());
        for (const auto& [control, index] : pages_) {
            control->SetInternVisible(IsVisible() && index == page);
        }
    }

    std::vector<std::pair<DuiLib::CControlUI*, int>> pages_;
    std::vector<std::wstring> titles_;
    // 与列表条目一一对应：是否允许用户改变该项目勾选状态。
    std::vector<bool> allowed_;
    uint32_t text_color_ = 0xff000000u;
    uint32_t background_color_ = 0xffffffffu;
    int row_spacing_ = 0;
    bool single_check_ = false;
    const bool tabs_;
    bool building_ = false;
};

}  // namespace sulang::dui

#include "dui_grid.h"

namespace sulang::dui {

inline DuiLib::CControlUI* create_native_control(LPCTSTR name) {
    if (_tcsicmp(name, L"SuAnimation") == 0) return new AnimationControl();
    if (_tcsicmp(name, L"SuFileBox") == 0) return new PathListControl(PathListControl::Kind::file);
    if (_tcsicmp(name, L"SuDirectoryBox") == 0) return new PathListControl(PathListControl::Kind::directory);
    if (_tcsicmp(name, L"SuDriveBox") == 0) return new PathListControl(PathListControl::Kind::drive);
    if (_tcsicmp(name, L"SuDatePicker") == 0) return new DateControl(false);
    if (_tcsicmp(name, L"SuCalendar") == 0) return new DateControl(true);
    if (_tcsicmp(name, L"SuSpin") == 0) return new SpinControl();
    if (_tcsicmp(name, L"SuGrid") == 0) return new GridControl();
    if (_tcsicmp(name, L"SuCheckedList") == 0) return new ChoiceControl(false);
    if (_tcsicmp(name, L"SuTabs") == 0) return new ChoiceControl(true);
    return nullptr;
}

}  // namespace sulang::dui
