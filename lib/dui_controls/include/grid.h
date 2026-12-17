#pragma once

#include "component_interfaces.h"

// @component grid
// @name 表格
// @name_prefix 表格
// @default_text ""
// @default_size 280 146
// @preview QTableWidget
// @dui_create xml
// @dui_control SuGrid
// @dui_event grid_selection_changed gridselection none
// @dui_event grid_selection_size_changed gridselectionsize none
// @dui_event grid_content_changed gridcontent rectangle
// @dui_event grid_row_height_changed gridrowheight integer
// @dui_event grid_column_width_changed gridcolumnwidth integer
// @dui_event grid_size_extended gridsizeextended none
class CSuGrid final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod {
public:
    // @name 列标题
    // @type 文本型
    // @default "列 1|列 2"
    // @group 基本
    SULANG_DUI_PROPERTY(columns);

    // @name 行内容
    // @description 每行一条记录，单元格用 | 分隔。
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(rows);

    // @name 现行选中项
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

    // @name 数据源
    // @description 提供表格数据的组件名。
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(data_source);

    // @name 表格线颜色
    // @type 整数型
    // @default 12632256
    // @group 基本
    SULANG_DUI_PROPERTY(line_color);

    // @name 背景颜色
    // @type 整数型
    // @default 16777215
    // @group 基本
    SULANG_DUI_PROPERTY(background_color);

    // @name 缩放比
    // @description 允许设置 20 到 1000 的缩放百分比。
    // @type 整数型
    // @default 100
    // @group 基本
    SULANG_DUI_PROPERTY(scale);

    // @name 允许选择块
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(enable_selection);

    // @name 显示标尺
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(show_ruler);

    // @name 显示空表格线
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(show_empty_lines);

    // @name 禁止调整行高
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(disable_resize_row);

    // @name 禁止调整列宽
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(disable_resize_column);

    // @name 允许粘贴扩展
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(auto_extend);

    // @name 置光标
    // @group 方法
    // @description 行号与列号从 1 开始。
    // @return_type 无返回值
    // @param_name row 行号
    // @param_type row 整数型
    // @param_name column 列号
    // @param_type column 整数型
    SULANG_DUI_METHOD(set_caret, row, column);

    // @name 选择
    // @group 方法
    // @description 从指定单元格选择一块区域。
    // @return_type 无返回值
    // @param_name row 行号
    // @param_type row 整数型
    // @param_name column 列号
    // @param_type column 整数型
    // @param_name row_count 行数
    // @param_type row_count 整数型
    // @param_optional row_count true
    // @param row_count 默认值为 1。
    // @param_name column_count 列数
    // @param_type column_count 整数型
    // @param_optional column_count true
    // @param column_count 默认值为 1。
    SULANG_DUI_METHOD(select_cells, row, column, row_count, column_count);

    // @name 全部选择
    // @group 方法
    // @return_type 无返回值
    SULANG_DUI_METHOD(select_all);

    // @name 取光标行号
    // @group 方法
    // @return_type 整数型
    SULANG_DUI_METHOD(caret_row);

    // @name 取光标列号
    // @group 方法
    // @return_type 整数型
    SULANG_DUI_METHOD(caret_column);

    // @name 取选择行数
    // @group 方法
    // @return_type 整数型
    SULANG_DUI_METHOD(selected_rows);

    // @name 取选择列数
    // @group 方法
    // @return_type 整数型
    SULANG_DUI_METHOD(selected_columns);

    // @name 等宽缩放
    // @group 方法
    // @description 将表格内容缩放到与表格窗口等宽。
    // @return_type 无返回值
    SULANG_DUI_METHOD(fit_width);

    // @name 全部复制
    // @group 方法
    // @description 将全部表格数据复制到剪贴板。
    // @return_type 无返回值
    SULANG_DUI_METHOD(copy_all);

    // @name 复制
    // @group 方法
    // @description 将指定区域复制到剪贴板。
    // @return_type 无返回值
    // @param_name row 行号
    // @param_type row 整数型
    // @param_name column 列号
    // @param_type column 整数型
    // @param_name row_count 行数
    // @param_type row_count 整数型
    // @param_optional row_count true
    // @param row_count 默认值为 1。
    // @param_name column_count 列数
    // @param_type column_count 整数型
    // @param_optional column_count true
    // @param column_count 默认值为 1。
    SULANG_DUI_METHOD(copy_cells, row, column, row_count, column_count);

    // @name 粘贴到光标处
    // @group 方法
    // @return_type 无返回值
    SULANG_DUI_METHOD(paste_at_caret);

    // @name 粘贴
    // @group 方法
    // @description 将剪贴板中的表格数据粘贴到指定位置。
    // @return_type 无返回值
    // @param_name row 行号
    // @param_type row 整数型
    // @param_name column 列号
    // @param_type column 整数型
    SULANG_DUI_METHOD(paste_cells, row, column);

    // @name 打印
    // @group 方法
    // @description 打印表格数据。成功或操作者中止时返回空文本，失败时返回错误文本。
    // @return_type 文本型
    // @param_name show_progress 是否显示进度框
    // @param_type show_progress 逻辑型
    // @param_optional show_progress true
    // @param show_progress 默认值为 真。
    // @param_name job_title 打印作业标题
    // @param_type job_title 文本型
    // @param_optional job_title true
    // @param job_title 默认值为 报表。
    SULANG_DUI_METHOD(print, show_progress, job_title);

    // @name 打印预览
    // @group 方法
    // @return_type 无返回值
    SULANG_DUI_METHOD(print_preview);

    // @name 选择行列数改变
    // @group 事件
    SULANG_DUI_EVENT(grid_selection_size_changed);

    // @name 内容被改变
    // @group 事件
    // @param_name row 行号
    // @param_type row 整数型
    // @param_name column 列号
    // @param_type column 整数型
    // @param_name row_count 行数
    // @param_type row_count 整数型
    // @param_name column_count 列数
    // @param_type column_count 整数型
    SULANG_DUI_EVENT(grid_content_changed, row, column, row_count, column_count);

    // @name 行高被改变
    // @group 事件
    // @param_name row 行号
    // @param_type row 整数型
    SULANG_DUI_EVENT(grid_row_height_changed, row);

    // @name 列宽被改变
    // @group 事件
    // @param_name column 列号
    // @param_type column 整数型
    SULANG_DUI_EVENT(grid_column_width_changed, column);

    // @name 尺寸被扩展
    // @group 事件
    SULANG_DUI_EVENT(grid_size_extended);

    // @name 清空
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 光标位置改变
    // @group 事件
    SULANG_DUI_EVENT(grid_selection_changed);

};
