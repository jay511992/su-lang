#pragma once

namespace sulang::dui {

class GridControl final : public NativeControl, public GridDataSource {
public:
    GridData& grid_data() override { return local_; }
    int grid_current_row() const override { return (std::max)(0, selection_.row); }

    int set_extended_property(const char* name, const char* json) override {
        if (auto* flag = bool_property(name)) {
            if (!json_bool(json, *flag)) return kInvalidValue;
            if (!enable_selection_ && std::strcmp(name, "enable_selection") == 0 && selection_.row >= 0) {
                set_selection({selection_.row, selection_.column, 1, 1}, false);
            }
            redraw();
            return kSuccess;
        }
        if (std::strcmp(name, "scale") == 0) {
            int value = 0;
            if (!json_int(json, value) || value < 20 || value > 1000) return kInvalidValue;
            scale_ = value;
            apply_editor_font();
            redraw();
            return kSuccess;
        }
        if (auto* color = color_property(name)) {
            uint32_t value = 0;
            if (!json_color(json, value)) return kInvalidValue;
            *color = value ? static_cast<int>(option_gdi_color(value)) : -16777216;
            redraw();
            return kSuccess;
        }
        if (std::strcmp(name, "current_index") == 0) {
            int index = -1;
            if (!json_int(json, index)) return kInvalidValue;
            set_selection({index, 0, 1, enable_selection_ ? column_count() : 1}, false);
            return kSuccess;
        }
        std::wstring value;
        if (std::strcmp(name, "data_source") == 0) {
            if (!json_string(json, value)) return kInvalidValue;
            finish_edit(false, false);
            source_name_ = std::move(value);
        } else if (std::strcmp(name, "columns") == 0) {
            if (!json_string(json, value)) return kInvalidValue;
            finish_edit(false, false);
            local_.columns = split_component_text(value, L'|');
        } else if (std::strcmp(name, "rows") == 0) {
            if (!json_string(json, value)) return kInvalidValue;
            finish_edit(false, false);
            local_.rows = parse_rows(value, L'|');
        } else {
            return kUnsupported;
        }
        clamp_selection();
        redraw_tables();
        return kSuccess;
    }

    bool extended_integer(const char* name, int& value) const override {
        if (std::strcmp(name, "current_index") == 0) value = selection_.row;
        else if (std::strcmp(name, "scale") == 0) value = scale_;
        else if (const auto* color = color_property(name)) value = *color;
        else return false;
        return true;
    }

    bool extended_bool(const char* name, bool& value) const override {
        const auto* flag = bool_property(name);
        if (!flag) return false;
        value = *flag;
        return true;
    }

    bool extended_text(const char* name, std::wstring& value) const override {
        if (std::strcmp(name, "data_source") == 0) value = source_name_;
        else if (std::strcmp(name, "columns") == 0) value = join(data().columns, L"|");
        else if (std::strcmp(name, "rows") == 0) {
            value.clear();
            const auto& rows = data().rows;
            for (size_t i = 0; i < rows.size(); ++i) {
                if (i) value += L'\n';
                value += join(rows[i], L"|");
            }
        } else return false;
        return true;
    }

    int call_extended_method(const char* name, const char* json, std::string& result) override {
        const std::string_view method(name);
        const EventArguments args(json);
        const Region requested{
            coordinate(args.integer_value(0)), coordinate(args.integer_value(1)),
            count(args.integer_value(2, 1)), count(args.integer_value(3, 1)),
        };
        const Region all{0, 0, row_count(), column_count()};
        result = "null";
        clamp_selection();
        if (method == "caret_row") result = std::to_string(selection_.row + 1);
        else if (method == "caret_column") result = std::to_string(selection_.column + 1);
        else if (method == "selected_rows") result = std::to_string(selection_.rows);
        else if (method == "selected_columns") result = std::to_string(selection_.columns);
        else if (method == "set_caret") set_selection({requested.row, requested.column, 1, 1}, false);
        else if (method == "select_cells") set_selection(requested, false);
        else if (method == "select_all") set_selection(all, false);
        else if (method == "fit_width") fit_width();
        else if (method == "copy_cells") copy(requested);
        else if (method == "copy_all") copy(all);
        else if (method == "paste_cells") paste(requested.row, requested.column);
        else if (method == "paste_at_caret") paste((std::max)(selection_.row, 0), (std::max)(selection_.column, 0));
        else if (method == "clear") {
            finish_edit(false, false);
            data().rows.clear();
            clamp_selection();
            redraw_tables();
        } else if (method == "print") {
            const auto title = utf8_to_wide(args.string_value(1, "报表").c_str());
            result = json_string_value(print_grid(title, args.boolean_value(0, true)));
        } else if (method == "print_preview") {
            preview_grid();
        } else return kUnsupported;
        return kSuccess;
    }

protected:
    void initialize_native() override {
        WNDCLASSW cls{};
        cls.style = CS_DBLCLKS;
        cls.lpfnWndProc = grid_proc;
        cls.hInstance = ::GetModuleHandleW(nullptr);
        cls.hCursor = ::LoadCursorW(nullptr, IDC_ARROW);
        cls.lpszClassName = L"SuLangGridControl";
        if (!::RegisterClassW(&cls) && ::GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return;
        if (create_child(cls.lpszClassName, WS_HSCROLL | WS_VSCROLL | WS_TABSTOP, WS_EX_CLIENTEDGE)) {
            ::SetWindowLongPtrW(child(), GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
        }
    }

private:
    struct Region {
        int row = -1, column = -1, rows = 0, columns = 0;
        bool operator==(const Region&) const = default;
    };

    // 维持坐标运算和区域扩展的安全范围。
    static constexpr int max_rows = 100000, max_columns = 4096;
    static constexpr size_t max_cells = 2000000;

    static int count(long long value) { return static_cast<int>(std::clamp(value, 0LL, static_cast<long long>(max_rows))); }
    static int coordinate(long long value) { return value > 0 && value <= max_rows ? static_cast<int>(value - 1) : -1; }

    bool* bool_property(std::string_view key) {
        if (key == "enable_selection") return &enable_selection_;
        if (key == "show_ruler") return &show_ruler_;
        if (key == "show_empty_lines") return &show_empty_lines_;
        if (key == "disable_resize_row") return &disable_resize_row_;
        if (key == "disable_resize_column") return &disable_resize_column_;
        if (key == "auto_extend") return &auto_extend_;
        return nullptr;
    }
    const bool* bool_property(std::string_view key) const { return const_cast<GridControl*>(this)->bool_property(key); }

    int* color_property(std::string_view key) {
        if (key == "line_color") return &line_color_;
        if (key == "background_color") return &background_color_;
        return nullptr;
    }
    const int* color_property(std::string_view key) const { return const_cast<GridControl*>(this)->color_property(key); }

    GridDataSource* data_source() const {
        if (!source_name_.empty()) {
            auto* control = find_control(source_name_);
            if (control && control != this && control->GetManager() == GetManager()) {
                return dynamic_cast<GridDataSource*>(control);
            }
        }
        return nullptr;
    }

    GridData& data() const {
        auto* source = data_source();
        return source ? source->grid_data() : const_cast<GridData&>(local_);
    }

    int row_count() const {
        return static_cast<int>((std::min)(data().rows.size(), static_cast<size_t>(max_rows)));
    }
    int column_count() const {
        return static_cast<int>((std::min)(data().columns.size(), static_cast<size_t>(max_columns)));
    }

    static std::wstring join(const std::vector<std::wstring>& values, const wchar_t* separator) {
        std::wstring text;
        for (size_t i = 0; i < values.size(); ++i) {
            if (i) text += separator;
            text += values[i];
        }
        return text;
    }

    static std::vector<std::vector<std::wstring>> parse_rows(std::wstring text, wchar_t separator) {
        if (text.empty()) return {};
        std::vector<std::vector<std::wstring>> rows;
        std::vector<std::wstring> cells;
        std::wstring cell;
        bool quoted = false;
        for (size_t i = 0; i < text.size(); ++i) {
            const wchar_t c = text[i];
            if (separator == L'\t' && c == L'"' && (quoted || cell.empty())) {
                if (quoted && i + 1 < text.size() && text[i + 1] == L'"') {
                    cell += c;
                    ++i;
                } else quoted = !quoted;
            } else if (!quoted && (c == separator || c == L'\r' || c == L'\n')) {
                cells.push_back(std::move(cell));
                cell.clear();
                if (c == separator) continue;
                if (c == L'\r' && i + 1 < text.size() && text[i + 1] == L'\n') ++i;
                rows.push_back(std::move(cells));
                cells.clear();
            } else cell += c;
        }
        if (!cells.empty() || !cell.empty() || (text.back() != L'\r' && text.back() != L'\n') || separator == L'|') {
            cells.push_back(std::move(cell));
            rows.push_back(std::move(cells));
        }
        return rows;
    }

    std::wstring_view cell_text(int row, int column) const {
        const auto& cells = data().rows[row];
        return static_cast<size_t>(column) < cells.size() ? std::wstring_view(cells[column]) : std::wstring_view{};
    }

    Region bounded(Region region) const {
        if (region.row < 0 || region.column < 0 || region.row >= row_count() ||
            region.column >= column_count() || region.rows <= 0 || region.columns <= 0) return {};
        region.rows = (std::min)(region.rows, row_count() - region.row);
        region.columns = (std::min)(region.columns, column_count() - region.column);
        return region;
    }

    void clamp_selection() { selection_ = bounded(selection_); }

    void set_selection(Region region, bool user, bool reveal = true) {
        const Region previous = selection_;
        selection_ = bounded(region);
        const Region changed = selection_;
        if (reveal && selection_.row >= 0) reveal_caret();
        if (previous == selection_ && !reveal) return;
        redraw();
        if (previous.row != changed.row) refresh_grid_bindings();
        if (!user) return;
        if (previous.row != changed.row || previous.column != changed.column) {
            notify_component(*this, L"gridselection");
        }
        if (previous.rows != changed.rows || previous.columns != changed.columns) {
            notify_component(*this, L"gridselectionsize");
        }
    }

    int scaled(int value) const { return (std::max)(1, ::MulDiv(value, scale_, 100)); }
    int ruler_left() const { return show_ruler_ ? scaled(42) : 0; }
    int ruler_top() const { return show_ruler_ ? scaled(24) : 0; }
    int row_height(int index) const {
        const auto it = row_heights_.find(index);
        return scaled(it == row_heights_.end() ? 22 : it->second);
    }
    int column_width(int index) const {
        const auto it = column_widths_.find(index);
        return scaled(it == column_widths_.end() ? 116 : it->second);
    }

    void fit_width() {
        RECT rc{};
        if (!child() || !::GetClientRect(child(), &rc) || !column_count()) return;
        long long nominal = show_ruler_ ? 42 : 0;
        for (int index = 0; index < column_count(); ++index) {
            auto it = column_widths_.find(index);
            nominal += it == column_widths_.end() ? 116 : it->second;
        }
        // 客户区宽度包含当前可用的整个水平绘制范围。
        scale_ = static_cast<int>(std::clamp(rc.right * 100LL / nominal, 20LL, 1000LL));
        left_column_ = 0;
        redraw();
    }

    void reveal_caret() {
        RECT rc{};
        if (!child() || !::GetClientRect(child(), &rc)) return;
        reveal_axis(selection_.row, top_row_, rc.bottom - ruler_top(), [this](int i) { return row_height(i); });
        reveal_axis(selection_.column, left_column_, rc.right - ruler_left(), [this](int i) { return column_width(i); });
    }

    template<class Size>
    static void reveal_axis(int index, int& first, int space, Size size) {
        if (index < first) {
            first = index;
            return;
        }
        int used = 0;
        for (int i = index; i >= first; --i) {
            used += size(i);
            if (used > space) {
                first = (std::min)(index, i + 1);
                return;
            }
        }
    }

    void redraw() const {
        if (child()) ::InvalidateRect(child(), nullptr, FALSE);
    }

    void redraw_tables() const {
        redraw();
        // 绑定同一数据源的表格共享内容和尺寸变化。
        for (const auto& [name, control] : control_registry()) {
            if (auto* grid = dynamic_cast<GridControl*>(control); grid && grid != this && &grid->data() == &data()) {
                grid->redraw();
            }
        }
        refresh_grid_bindings();
    }

    COLORREF background() const { return background_color_ < 0 ? ::GetSysColor(COLOR_WINDOW) : background_color_; }
    COLORREF grid_line() const { return line_color_ < 0 ? ::GetSysColor(COLOR_3DSHADOW) : line_color_; }

    static void draw_caption(HDC dc, RECT box, std::wstring_view text, UINT flags = DT_LEFT) {
        box.left += 4;
        box.right -= 4;
        if (!text.empty() && box.right > box.left) {
            ::DrawTextW(dc, text.data(), static_cast<int>(text.size()), &box,
                flags | DT_NOPREFIX | DT_SINGLELINE | DT_VCENTER | DT_END_ELLIPSIS);
        }
    }

    HFONT create_scaled_font() const {
        LOGFONTW font{};
        ::GetObjectW(::GetStockObject(DEFAULT_GUI_FONT), sizeof(font), &font);
        font.lfHeight = -scaled(14);
        return ::CreateFontIndirectW(&font);
    }

    void apply_editor_font() {
        if (!editor_) return;
        const auto font = create_scaled_font();
        ::SendMessageW(editor_, WM_SETFONT, reinterpret_cast<WPARAM>(font ? font : ::GetStockObject(DEFAULT_GUI_FONT)), TRUE);
        if (editor_font_) ::DeleteObject(editor_font_);
        editor_font_ = font;
    }

    void paint(HDC dc, RECT bounds) {
        clamp_selection();
        const auto brush = ::CreateSolidBrush(background());
        ::FillRect(dc, &bounds, brush);
        ::DeleteObject(brush);
        ::SetBkMode(dc, TRANSPARENT);
        ::SetTextColor(dc, ::GetSysColor(IsEnabled() ? COLOR_WINDOWTEXT : COLOR_GRAYTEXT));
        const auto scaled_font = create_scaled_font();
        const auto old_font = ::SelectObject(dc, scaled_font ? static_cast<HGDIOBJ>(scaled_font) : ::GetStockObject(DEFAULT_GUI_FONT));
        const auto solid = ::CreatePen(PS_SOLID, 1, grid_line());
        const auto dashed = ::CreatePen(PS_DOT, 1, grid_line());
        const auto old_pen = ::SelectObject(dc, solid);
        const int columns = column_count(), rows = row_count();
        top_row_ = std::clamp(top_row_, 0, (std::max)(rows - 1, 0));
        left_column_ = std::clamp(left_column_, 0, (std::max)(columns - 1, 0));
        const int left = ruler_left(), top = ruler_top();
        if (show_ruler_) {
            RECT header{0, 0, bounds.right, top};
            RECT side{0, top, left, bounds.bottom};
            ::FillRect(dc, &header, ::GetSysColorBrush(COLOR_BTNFACE));
            ::FillRect(dc, &side, ::GetSysColorBrush(COLOR_BTNFACE));
        }
        const auto& values = data();
        const bool focused = ::GetFocus() == child() || editor_;
        int right = left, shown_columns = 0;
        for (int column = left_column_; column < columns && right < bounds.right; ++column, ++shown_columns) {
            const int width = column_width(column);
            RECT heading{right, 0, right + width, top};
            if (top) draw_caption(dc, heading, values.columns[column]);
            int bottom = top;
            for (int row = top_row_; row < rows && bottom < bounds.bottom; ++row) {
                const int height = row_height(row);
                RECT box{right, bottom, right + width, bottom + height};
                const bool selected = row >= selection_.row && row < selection_.row + selection_.rows
                    && column >= selection_.column && column < selection_.column + selection_.columns;
                if (selected) {
                    ::FillRect(dc, &box, ::GetSysColorBrush(focused ? COLOR_HIGHLIGHT : COLOR_3DLIGHT));
                    if (focused) ::SetTextColor(dc, ::GetSysColor(COLOR_HIGHLIGHTTEXT));
                }
                const auto& cells = values.rows[row];
                const auto text = static_cast<size_t>(column) < cells.size()
                    ? std::wstring_view(cells[column]) : std::wstring_view{};
                draw_caption(dc, box, text);
                if (selected && focused) ::SetTextColor(dc, ::GetSysColor(IsEnabled() ? COLOR_WINDOWTEXT : COLOR_GRAYTEXT));
                if (!text.empty() || show_empty_lines_) {
                    ::SelectObject(dc, text.empty() ? dashed : solid);
                    ::MoveToEx(dc, box.right - 1, box.top, nullptr);
                    ::LineTo(dc, box.right - 1, box.bottom);
                    ::MoveToEx(dc, box.left, box.bottom - 1, nullptr);
                    ::LineTo(dc, box.right, box.bottom - 1);
                }
                if (focused && row == selection_.row && column == selection_.column) ::DrawFocusRect(dc, &box);
                bottom += height;
            }
            right += width;
        }
        int bottom = top, shown_rows = 0;
        for (int row = top_row_; row < rows && bottom < bounds.bottom; ++row, ++shown_rows) {
            const int height = row_height(row);
            if (left) draw_caption(dc, {0, bottom, left, bottom + height}, std::to_wstring(row + 1), DT_RIGHT);
            bottom += height;
        }
        if (show_ruler_) {
            ::SelectObject(dc, solid);
            ::MoveToEx(dc, 0, top - 1, nullptr);
            ::LineTo(dc, bounds.right, top - 1);
            ::MoveToEx(dc, left - 1, 0, nullptr);
            ::LineTo(dc, left - 1, bounds.bottom);
        }
        if (old_pen) ::SelectObject(dc, old_pen);
        ::SelectObject(dc, old_font);
        ::DeleteObject(solid);
        ::DeleteObject(dashed);
        if (scaled_font) ::DeleteObject(scaled_font);
        update_scroll(SB_VERT, rows, top_row_, shown_rows);
        update_scroll(SB_HORZ, columns, left_column_, shown_columns);
    }

    void update_scroll(int axis, int total, int first, int shown) const {
        // 末个可见条目可能只绘制了一部分，允许逐项滚动到末尾。
        const UINT page = total <= shown && !first ? static_cast<UINT>((std::max)(total, 1)) : 1;
        SCROLLINFO info{sizeof(info), SIF_RANGE | SIF_PAGE | SIF_POS | SIF_DISABLENOSCROLL,
            0, (std::max)(total - 1, 0), page, first, 0};
        ::SetScrollInfo(child(), axis, &info, TRUE);
    }

    void scroll(int axis, int command) {
        int& first = axis == SB_VERT ? top_row_ : left_column_;
        const int total = axis == SB_VERT ? row_count() : column_count();
        switch (command) {
        case SB_LINEUP: --first; break;
        case SB_LINEDOWN: ++first; break;
        case SB_PAGEUP: first -= 5; break;
        case SB_PAGEDOWN: first += 5; break;
        case SB_TOP: first = 0; break;
        case SB_BOTTOM: first = total - 1; break;
        case SB_THUMBTRACK:
        case SB_THUMBPOSITION: {
            SCROLLINFO info{sizeof(info), SIF_TRACKPOS};
            if (::GetScrollInfo(child(), axis, &info)) first = info.nTrackPos;
            break;
        }
        default: return;
        }
        first = std::clamp(first, 0, (std::max)(0, total - 1));
        redraw();
    }

    template<class Size>
    static int axis_hit(int point, int origin, int first, int total, Size size) {
        if (point < origin) return -1;
        for (int i = first; i < total; ++i) {
            origin += size(i);
            if (point < origin) return i;
        }
        return -1;
    }

    int row_at(int y) const {
        return axis_hit(y, ruler_top(), top_row_, row_count(), [this](int i) { return row_height(i); });
    }
    int column_at(int x) const {
        return axis_hit(x, ruler_left(), left_column_, column_count(), [this](int i) { return column_width(i); });
    }

    RECT cell_box(int row, int column) const {
        RECT box{ruler_left(), ruler_top(), 0, 0};
        for (int i = left_column_; i < column; ++i) box.left += column_width(i);
        for (int i = top_row_; i < row; ++i) box.top += row_height(i);
        box.right = box.left + column_width(column);
        box.bottom = box.top + row_height(row);
        return box;
    }

    void drag_region(int row, int column) {
        if (row < 0 || column < 0) return;
        const auto r = std::minmax(anchor_.row, row), c = std::minmax(anchor_.column, column);
        set_selection({r.first, c.first, r.second - r.first + 1, c.second - c.first + 1}, true, false);
    }

    void mouse_down(int x, int y) {
        ::SetFocus(child());
        const int row = row_at(y), column = column_at(x);
        if (show_ruler_ && x >= 0 && x < ruler_left() && row >= 0 && !disable_resize_row_
            && cell_box(row, left_column_).bottom - y <= 4) {
            resize_axis_ = SB_VERT;
            resize_index_ = row;
            drag_origin_ = y;
            drag_size_ = row_height(row);
        } else if (show_ruler_ && y >= 0 && y < ruler_top() && column >= 0 && !disable_resize_column_
            && cell_box(top_row_, column).right - x <= 4) {
            resize_axis_ = SB_HORZ;
            resize_index_ = column;
            drag_origin_ = x;
            drag_size_ = column_width(column);
        } else if (row >= 0 && column >= 0) {
            anchor_ = {row, column, 1, 1};
            selecting_ = enable_selection_;
            set_selection(anchor_, true, false);
        }
        if (selecting_ || resize_index_ >= 0) ::SetCapture(child());
    }

    void mouse_move(int x, int y) {
        if (resize_index_ >= 0) {
            const bool row = resize_axis_ == SB_VERT;
            const int pixels = drag_size_ + (row ? y : x) - drag_origin_;
            (row ? row_heights_ : column_widths_)[resize_index_] = std::clamp(::MulDiv(pixels, 100, scale_), 12, 1000);
            redraw();
        } else if (selecting_) {
            drag_region(row_at(y), column_at(x));
        }
    }

    void finish_drag() {
        const int index = resize_index_;
        resize_index_ = -1;
        selecting_ = false;
        if (::GetCapture() == child()) ::ReleaseCapture();
        if (index < 0) return;
        const bool row = resize_axis_ == SB_VERT;
        if ((row ? row_height(index) : column_width(index)) != drag_size_) {
            notify_component(*this, row ? L"gridrowheight" : L"gridcolumnwidth", index + 1);
        }
    }

    void notify_content(Region changed) {
        if (auto* manager = GetManager()) {
            const RECT args{changed.row + 1, changed.column + 1, changed.rows, changed.columns};
            manager->SendNotify(this, L"gridcontent", 0, reinterpret_cast<LPARAM>(&args));
        }
    }

    void begin_edit(wchar_t first = 0) {
        if (editor_ || selection_.row < 0 || selection_.column < 0) return;
        editing_ = selection_;
        const RECT box = cell_box(editing_.row, editing_.column);
        const std::wstring text = first ? std::wstring(1, first) : std::wstring(cell_text(editing_.row, editing_.column));
        editor_ = ::CreateWindowExW(0, L"EDIT", text.c_str(), WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
            box.left, box.top, box.right - box.left, box.bottom - box.top, child(), nullptr,
            ::GetModuleHandleW(nullptr), nullptr);
        if (!editor_) return;
        apply_editor_font();
        ::SetWindowSubclass(editor_, edit_proc, 1, reinterpret_cast<DWORD_PTR>(this));
        ::SetFocus(editor_);
        if (first) ::SendMessageW(editor_, EM_SETSEL, 1, 1);
        else ::SendMessageW(editor_, EM_SETSEL, 0, -1);
    }

    void finish_edit(bool commit, bool refocus) {
        HWND editor = std::exchange(editor_, nullptr);
        if (!editor) return;
        Region changed = editing_;
        changed.rows = changed.columns = 1;
        bool different = false;
        if (commit && bounded(changed).row >= 0) {
            std::wstring text(static_cast<size_t>(::GetWindowTextLengthW(editor)) + 1, L'\0');
            text.resize(::GetWindowTextW(editor, text.data(), static_cast<int>(text.size())));
            different = text != cell_text(changed.row, changed.column);
            if (different) {
                auto& row = data().rows[changed.row];
                if (row.size() <= static_cast<size_t>(changed.column)) row.resize(changed.column + 1);
                row[changed.column] = std::move(text);
            }
        }
        ::RemoveWindowSubclass(editor, edit_proc, 1);
        ::DestroyWindow(editor);
        if (const auto font = std::exchange(editor_font_, nullptr)) ::DeleteObject(font);
        if (refocus && child()) ::SetFocus(child());
        redraw_tables();
        if (different) notify_content(changed);
    }

    static LRESULT CALLBACK edit_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp, UINT_PTR id, DWORD_PTR data) {
        auto& grid = *reinterpret_cast<GridControl*>(data);
        if (msg == WM_SETCURSOR && LOWORD(lp) == HTCLIENT && grid.apply_custom_cursor()) return TRUE;
        if (grid.IsEnabled()) {
            if (const auto* event = native_interaction_event(msg)) {
                grid.emit_named_event(event);
                if (!::IsWindow(hwnd)) return 0;
            }
        }
        if (msg == WM_KEYDOWN && (wp == VK_RETURN || wp == VK_ESCAPE)) {
            grid.finish_edit(wp == VK_RETURN, true);
            return 0;
        }
        if (msg == WM_KILLFOCUS) {
            if (auto* manager = grid.GetManager(); manager && manager->GetFocus() == &grid
                && reinterpret_cast<HWND>(wp) != grid.child()) {
                manager->SetFocus(nullptr, false);
            }
            grid.finish_edit(true, false);
            return 0;
        }
        if (msg == WM_NCDESTROY) {
            grid.editor_ = nullptr;
            if (const auto font = std::exchange(grid.editor_font_, nullptr)) ::DeleteObject(font);
            ::RemoveWindowSubclass(hwnd, edit_proc, id);
        }
        return ::DefSubclassProc(hwnd, msg, wp, lp);
    }

    void key_down(WPARAM key) {
        if (::GetKeyState(VK_CONTROL) < 0) {
            if (key == 'A' && enable_selection_) set_selection({0, 0, row_count(), column_count()}, true);
            else if (key == 'C') copy(selection_);
            else if (key == 'V') paste(selection_.row < 0 ? 0 : selection_.row, selection_.column < 0 ? 0 : selection_.column);
            return;
        }
        if (key == VK_F2 || key == VK_RETURN) {
            begin_edit();
            return;
        }
        int row = (std::max)(selection_.row, 0), column = (std::max)(selection_.column, 0);
        if (key == VK_UP) --row;
        else if (key == VK_DOWN) ++row;
        else if (key == VK_LEFT) --column;
        else if (key == VK_RIGHT) ++column;
        else return;
        if (!row_count() || !column_count()) return;
        row = std::clamp(row, 0, row_count() - 1);
        column = std::clamp(column, 0, column_count() - 1);
        if (enable_selection_ && ::GetKeyState(VK_SHIFT) < 0 && anchor_.row >= 0) {
            drag_region(row, column);
        } else {
            anchor_ = {row, column, 1, 1};
            set_selection(anchor_, true);
        }
    }

    static LRESULT CALLBACK grid_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
        auto* grid = reinterpret_cast<GridControl*>(::GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (!grid) return ::DefWindowProcW(hwnd, msg, wp, lp);
        switch (msg) {
        case WM_PAINT: {
            PAINTSTRUCT ps{};
            RECT bounds{};
            ::BeginPaint(hwnd, &ps);
            ::GetClientRect(hwnd, &bounds);
            grid->paint(ps.hdc, bounds);
            ::EndPaint(hwnd, &ps);
            return 0;
        }
        case WM_ERASEBKGND: return 1;
        case WM_SIZE: grid->redraw(); break;
        case WM_SETFOCUS:
        case WM_KILLFOCUS: grid->redraw(); break;
        case WM_LBUTTONDOWN: grid->mouse_down(GET_X_LPARAM(lp), GET_Y_LPARAM(lp)); return 0;
        case WM_MOUSEMOVE: grid->mouse_move(GET_X_LPARAM(lp), GET_Y_LPARAM(lp)); return 0;
        case WM_CAPTURECHANGED: grid->finish_drag(); return 0;
        case WM_LBUTTONUP: grid->finish_drag(); return 0;
        case WM_LBUTTONDBLCLK:
            if (grid->row_at(GET_Y_LPARAM(lp)) >= 0 && grid->column_at(GET_X_LPARAM(lp)) >= 0) grid->begin_edit();
            return 0;
        case WM_HSCROLL: grid->scroll(SB_HORZ, LOWORD(wp)); return 0;
        case WM_VSCROLL: grid->scroll(SB_VERT, LOWORD(wp)); return 0;
        case WM_MOUSEWHEEL:
            grid->scroll(SB_VERT, GET_WHEEL_DELTA_WPARAM(wp) > 0 ? SB_LINEUP : SB_LINEDOWN);
            return 0;
        case WM_GETDLGCODE: return DLGC_WANTARROWS | DLGC_WANTCHARS;
        case WM_KEYDOWN: grid->key_down(wp); return 0;
        case WM_CHAR: if (wp >= 32 && ::GetKeyState(VK_CONTROL) >= 0) grid->begin_edit(static_cast<wchar_t>(wp)); return 0;
        default: break;
        }
        return ::DefWindowProcW(hwnd, msg, wp, lp);
    }

    void copy(Region region) const {
        region = bounded(region);
        if (region.row < 0 || !child()) return;
        std::wstring text;
        for (int y = 0; y < region.rows; ++y) {
            if (y) text += L"\r\n";
            for (int x = 0; x < region.columns; ++x) {
                if (x) text += L'\t';
                auto cell = cell_text(region.row + y, region.column + x);
                if (cell.find_first_of(L"\t\r\n\"") == std::wstring_view::npos) text += cell;
                else {
                    text += L'"';
                    for (const auto value : cell) {
                        if (value == L'"') text += L'"';
                        text += value;
                    }
                    text += L'"';
                }
            }
        }
        const size_t bytes = (text.size() + 1) * sizeof(wchar_t);
        if (!::OpenClipboard(child())) return;
        if (const auto buffer = ::GlobalAlloc(GMEM_MOVEABLE, bytes)) {
            if (auto* address = ::GlobalLock(buffer)) {
                std::memcpy(address, text.c_str(), bytes);
                ::GlobalUnlock(buffer);
                if (::EmptyClipboard() && ::SetClipboardData(CF_UNICODETEXT, buffer)) {
                    ::CloseClipboard();
                    return;
                }
            }
            ::GlobalFree(buffer);
        }
        ::CloseClipboard();
    }

    void paste(int row, int column) {
        if (row < 0 || column < 0 || row >= max_rows || column >= max_columns
            || !child() || !::OpenClipboard(child())) return;
        std::wstring text;
        if (const auto buffer = ::GetClipboardData(CF_UNICODETEXT)) {
            const size_t capacity = ::GlobalSize(buffer) / sizeof(wchar_t);
            if (const auto* address = static_cast<const wchar_t*>(::GlobalLock(buffer))) {
                if (capacity && capacity <= 8u * 1024 * 1024) {
                    const size_t length = wcsnlen_s(address, capacity);
                    if (length < capacity) text.assign(address, length);
                }
                ::GlobalUnlock(buffer);
            }
        }
        ::CloseClipboard();
        if (text.empty()) return;
        auto incoming = parse_rows(std::move(text), L'\t');
        int rows = (std::min)(max_rows - row, static_cast<int>(incoming.size())), columns = 0;
        for (int y = 0; y < rows; ++y) {
            columns = (std::max)(columns, (std::min)(max_columns - column, static_cast<int>(incoming[y].size())));
        }
        if (!rows || !columns) return;
        auto& table = data();
        const int old_rows = row_count(), old_columns = column_count();
        const bool extend = auto_extend_ && (row + rows > old_rows || column + columns > old_columns);
        if (extend) {
            if (static_cast<size_t>((std::max)(old_rows, row + rows)) *
                (std::max)(old_columns, column + columns) > max_cells) return;
            table.rows.resize((std::max)(old_rows, row + rows));
            table.columns.resize((std::max)(old_columns, column + columns));
            for (int i = old_columns; i < column_count(); ++i) table.columns[i] = std::to_wstring(i + 1);
        }
        const Region target = bounded({row, column, rows, columns});
        if (target.row < 0) return;
        Region changed{row + target.rows, column + target.columns, 0, 0};
        int end_row = row, end_column = column;
        for (int y = 0; y < target.rows; ++y) {
            auto& destination = table.rows[row + y];
            const int width = (std::min)(target.columns, static_cast<int>(incoming[y].size()));
            for (int x = 0; x < width; ++x) {
                auto& value = incoming[y][x];
                if (value == cell_text(row + y, column + x)) continue;
                if (destination.size() <= static_cast<size_t>(column + x)) destination.resize(column + x + 1);
                destination[column + x] = std::move(value);
                changed.row = (std::min)(changed.row, row + y);
                changed.column = (std::min)(changed.column, column + x);
                end_row = (std::max)(end_row, row + y + 1);
                end_column = (std::max)(end_column, column + x + 1);
            }
        }
        redraw_tables();
        if (extend) notify_component(*this, L"gridsizeextended");
        if (end_row > changed.row && end_column > changed.column) {
            changed.rows = end_row - changed.row;
            changed.columns = end_column - changed.column;
            notify_content(changed);
        }
    }

    std::wstring print_grid(const std::wstring& title, bool show_progress);
    void preview_grid();
    HDC printer_dc() const;
    void draw_print_page(HDC dc, const RECT& page, int first, int count) const;
    static LRESULT CALLBACK print_window_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp);
    static BOOL CALLBACK continue_printing(HDC dc, int error);
    HWND create_print_window(const wchar_t* title, bool preview, void* state) const;

    GridData local_;
    std::wstring source_name_;
    std::unordered_map<int, int> row_heights_, column_widths_;
    HWND editor_ = nullptr;
    HFONT editor_font_ = nullptr;
    Region selection_, anchor_, editing_;
    int scale_ = 100, line_color_ = 0xc0c0c0, background_color_ = 0xffffff;
    int top_row_ = 0, left_column_ = 0;
    int resize_axis_ = SB_VERT, resize_index_ = -1, drag_origin_ = 0, drag_size_ = 0;
    bool enable_selection_ = true, show_ruler_ = true, show_empty_lines_ = true;
    bool disable_resize_row_ = false, disable_resize_column_ = false, auto_extend_ = false, selecting_ = false;
};

struct GridPrintWindow {
    const GridControl* grid;
    bool preview;
    bool closed = false;
    int aspect_x = 210, aspect_y = 297, page = 0, pages = 1, rows_per_page = 40;
    std::wstring status;
};

inline thread_local HWND grid_print_progress_window = nullptr;

inline HDC GridControl::printer_dc() const {
    if (auto* source = data_source()) {
        if (auto dc = source->create_grid_printer_dc()) return dc;
    }
    PRINTDLGW dialog{};
    dialog.lStructSize = sizeof(dialog);
    dialog.Flags = PD_RETURNDEFAULT | PD_RETURNDC;
    const BOOL available = ::PrintDlgW(&dialog);
    if (dialog.hDevMode) ::GlobalFree(dialog.hDevMode);
    if (dialog.hDevNames) ::GlobalFree(dialog.hDevNames);
    return available ? dialog.hDC : nullptr;
}

inline void GridControl::draw_print_page(HDC dc, const RECT& page, int first, int count) const {
    const int width = page.right - page.left, height = page.bottom - page.top;
    const int columns = column_count();
    if (width < 20 || height < 20 || columns <= 0) return;
    const auto& values = data();
    const int margin = width / 22, left = page.left + margin, top = page.top + margin;
    const int line = (std::max)(1, (height - margin * 2) / (count + 1));
    const int inner = width - margin * 2;
    const auto font = ::CreateFontW(-(std::max)(1, (std::min)(line * 2 / 3, width / 52)), 0, 0, 0,
        FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, DEFAULT_QUALITY,
        DEFAULT_PITCH, L"Microsoft YaHei UI");
    const auto old_font = font ? ::SelectObject(dc, font) : nullptr;
    const auto old_pen = ::SelectObject(dc, ::GetStockObject(BLACK_PEN));
    const auto old_brush = ::SelectObject(dc, ::GetStockObject(NULL_BRUSH));
    ::SetBkMode(dc, TRANSPARENT);
    ::SetTextColor(dc, RGB(0, 0, 0));
    for (int column = 0; column < columns; ++column) {
        const int x = left + static_cast<int>(static_cast<long long>(inner) * column / columns);
        const int right = left + static_cast<int>(static_cast<long long>(inner) * (column + 1) / columns);
        RECT box{x, top, right, top + line};
        ::Rectangle(dc, box.left, box.top, box.right, box.bottom);
        draw_caption(dc, box, values.columns[column]);
        for (int row = first; row < (std::min)(first + count, row_count()); ++row) {
            box.top += line;
            box.bottom += line;
            ::Rectangle(dc, box.left, box.top, box.right, box.bottom);
            draw_caption(dc, box, cell_text(row, column));
        }
    }
    ::SelectObject(dc, old_pen);
    ::SelectObject(dc, old_brush);
    if (font) {
        ::SelectObject(dc, old_font);
        ::DeleteObject(font);
    }
}

inline LRESULT CALLBACK GridControl::print_window_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == WM_NCCREATE) {
        const auto* creation = reinterpret_cast<const CREATESTRUCTW*>(lp);
        ::SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(creation->lpCreateParams));
    }
    auto* state = reinterpret_cast<GridPrintWindow*>(::GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    if (!state) return ::DefWindowProcW(hwnd, msg, wp, lp);
    switch (msg) {
    case WM_CLOSE:
        state->closed = true;
        ::ShowWindow(hwnd, SW_HIDE);
        return 0;
    case WM_DESTROY:
        state->closed = true;
        return 0;
    case WM_COMMAND:
        if (LOWORD(wp) == IDCANCEL) return ::SendMessageW(hwnd, WM_CLOSE, 0, 0);
        if (state->preview && (LOWORD(wp) == 100 || LOWORD(wp) == 101)) {
            state->page = std::clamp(state->page + (LOWORD(wp) == 100 ? -1 : 1), 0, state->pages - 1);
            ::InvalidateRect(hwnd, nullptr, TRUE);
        }
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps{};
        RECT bounds{};
        const auto dc = ::BeginPaint(hwnd, &ps);
        ::GetClientRect(hwnd, &bounds);
        ::FillRect(dc, &bounds, ::GetSysColorBrush(COLOR_BTNFACE));
        ::SelectObject(dc, ::GetStockObject(DEFAULT_GUI_FONT));
        ::SetBkMode(dc, TRANSPARENT);
        if (state->preview) {
            const int height = (std::max)(0L, bounds.bottom - 62);
            const int width = (std::min)(static_cast<int>((std::max)(0L, bounds.right - 20)), ::MulDiv(height, state->aspect_x, state->aspect_y));
            const int fitted_height = ::MulDiv(width, state->aspect_y, state->aspect_x);
            const int left = (bounds.right - width) / 2;
            RECT page{left, 26, left + width, 26 + fitted_height};
            ::FillRect(dc, &page, ::GetSysColorBrush(COLOR_WINDOW));
            state->grid->draw_print_page(dc, page, state->page * state->rows_per_page, state->rows_per_page);
            const auto label = std::to_wstring(state->page + 1) + L" / " + std::to_wstring(state->pages);
            draw_caption(dc, {180, 0, bounds.right, 26}, label);
        } else {
            draw_caption(dc, {18, 18, bounds.right - 18, 45}, state->status);
        }
        ::EndPaint(hwnd, &ps);
        return 0;
    }
    default: break;
    }
    return ::DefWindowProcW(hwnd, msg, wp, lp);
}

inline HWND GridControl::create_print_window(const wchar_t* title, bool preview, void* state) const {
    const auto instance = ::GetModuleHandleW(nullptr);
    WNDCLASSW cls{};
    cls.lpfnWndProc = print_window_proc;
    cls.hInstance = instance;
    cls.hCursor = ::LoadCursorW(nullptr, IDC_ARROW);
    cls.lpszClassName = L"SuLangGridPrintWindow";
    if (!::RegisterClassW(&cls) && ::GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return nullptr;
    HWND owner = child() ? ::GetAncestor(child(), GA_ROOT) : nullptr;
    const HWND window = ::CreateWindowExW(WS_EX_DLGMODALFRAME, cls.lpszClassName, title,
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | (preview ? WS_THICKFRAME : 0),
        CW_USEDEFAULT, CW_USEDEFAULT, preview ? 680 : 365, preview ? 860 : 155,
        owner, nullptr, instance, state);
    if (!window) return nullptr;
    if (preview) {
        ::CreateWindowExW(0, L"BUTTON", L"上一页", WS_CHILD | WS_VISIBLE, 8, 3, 76, 23,
            window, reinterpret_cast<HMENU>(100), instance, nullptr);
        ::CreateWindowExW(0, L"BUTTON", L"下一页", WS_CHILD | WS_VISIBLE, 91, 3, 76, 23,
            window, reinterpret_cast<HMENU>(101), instance, nullptr);
    } else {
        ::CreateWindowExW(0, L"BUTTON", L"取消打印", WS_CHILD | WS_VISIBLE, 18, 56, 104, 26,
            window, reinterpret_cast<HMENU>(IDCANCEL), instance, nullptr);
    }
    ::ShowWindow(window, SW_SHOW);
    return window;
}

inline BOOL CALLBACK GridControl::continue_printing(HDC, int) {
    const HWND window = grid_print_progress_window;
    if (!window) return TRUE;
    auto* state = reinterpret_cast<GridPrintWindow*>(::GetWindowLongPtrW(window, GWLP_USERDATA));
    if (!state) return FALSE;
    MSG message{};
    while (!state->closed && ::PeekMessageW(&message, window, 0, 0, PM_REMOVE)) {
        if (message.message == WM_QUIT) {
            ::PostQuitMessage(static_cast<int>(message.wParam));
            state->closed = true;
        } else {
            ::TranslateMessage(&message);
            ::DispatchMessageW(&message);
        }
    }
    return !state->closed;
}

inline std::wstring GridControl::print_grid(const std::wstring& title, bool show_progress) {
    const HDC dc = printer_dc();
    if (!dc) return L"无法打开默认打印机。";
    GridPrintWindow state{this, false};
    state.status = L"正在准备打印";
    const HWND window = show_progress ? create_print_window(title.c_str(), false, &state) : nullptr;
    const HWND previous_window = grid_print_progress_window;
    if (window) {
        grid_print_progress_window = window;
        ::SetAbortProc(dc, continue_printing);
    }
    DOCINFOW document{};
    document.cbSize = sizeof(document);
    document.lpszDocName = title.c_str();
    if (const auto* source = data_source()) document.lpszOutput = source->grid_print_output();
    const RECT page{0, 0, ::GetDeviceCaps(dc, HORZRES), ::GetDeviceCaps(dc, VERTRES)};
    const int rows = row_count();
    constexpr int rows_per_page = 40;
    const int pages = (std::max)(1, (rows + rows_per_page - 1) / rows_per_page);
    std::wstring error;
    if (::StartDocW(dc, &document) <= 0) {
        const DWORD code = ::GetLastError();
        if (!state.closed && code != ERROR_CANCELLED)
            error = L"无法开始打印作业。系统错误码：" + std::to_wstring(code);
    } else {
        for (int index = 0; index < pages && !state.closed; ++index) {
            if (window) {
                state.status = L"正在打印第 " + std::to_wstring(index + 1) + L" 页，共 " + std::to_wstring(pages) + L" 页";
                ::InvalidateRect(window, nullptr, TRUE);
                ::UpdateWindow(window);
                continue_printing(dc, 0);
            }
            if (state.closed) break;
            if (::StartPage(dc) <= 0) {
                if (!state.closed && ::GetLastError() != ERROR_CANCELLED) error = L"无法开始打印页面。";
                else state.closed = true;
                break;
            }
            draw_print_page(dc, page, index * rows_per_page, rows_per_page);
            if (::EndPage(dc) <= 0) {
                if (!state.closed && ::GetLastError() != ERROR_CANCELLED) error = L"无法完成打印页面。";
                else state.closed = true;
                break;
            }
        }
        if (state.closed || !error.empty()) ::AbortDoc(dc);
        else if (::EndDoc(dc) <= 0 && !state.closed && ::GetLastError() != ERROR_CANCELLED) error = L"无法完成打印作业。";
    }
    grid_print_progress_window = previous_window;
    if (window) ::DestroyWindow(window);
    ::DeleteDC(dc);
    return error;
}

inline void GridControl::preview_grid() {
    GridPrintWindow state{this, true};
    if (const HDC dc = printer_dc()) {
        state.aspect_x = (std::max)(1, ::GetDeviceCaps(dc, HORZRES));
        state.aspect_y = (std::max)(1, ::GetDeviceCaps(dc, VERTRES));
        ::DeleteDC(dc);
    }
    state.pages = (std::max)(1, (row_count() + state.rows_per_page - 1) / state.rows_per_page);
    const HWND window = create_print_window(L"打印预览", true, &state);
    if (!window) return;
    const HWND owner = ::GetWindow(window, GW_OWNER);
    const bool restore_owner = owner && ::IsWindowEnabled(owner);
    if (restore_owner) ::EnableWindow(owner, FALSE);
    MSG msg{};
    while (!state.closed) {
        const BOOL received = ::GetMessageW(&msg, nullptr, 0, 0);
        if (received <= 0) {
            if (received == 0) ::PostQuitMessage(static_cast<int>(msg.wParam));
            break;
        }
        if (msg.message == WM_KEYDOWN && msg.wParam == VK_ESCAPE && (msg.hwnd == window || ::IsChild(window, msg.hwnd))) {
            state.closed = true;
            continue;
        }
        ::TranslateMessage(&msg);
        ::DispatchMessageW(&msg);
    }
    if (restore_owner && ::IsWindow(owner)) ::EnableWindow(owner, TRUE);
    if (::IsWindow(window)) ::DestroyWindow(window);
    if (restore_owner && ::IsWindow(owner)) ::SetActiveWindow(owner);
}

}  // namespace sulang::dui
