#pragma once

#include <dui_component_sdk.h>

// 这些类只声明组件接口，由支持库加载器展开；运行行为由 DUI SDK 提供。

// @component_base component
class SuComponent {
public:
    // @name 名称
    // @description 当前组件的名称。
    // @type 文本型
    // @group 基本
    SULANG_DUI_PROPERTY(name);

    // @name 备注
    // @description 记录有关当前组件的备注信息。
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(remark);

    // @name 左边
    // @description 在窗口或父组件中的左边位置，单位为像素。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(left);

    // @name 顶边
    // @description 在窗口或父组件中的顶边位置，单位为像素。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(top);

    // @name 宽度
    // @description 组件的宽度，单位为像素。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(width);

    // @name 高度
    // @description 组件的高度，单位为像素。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(height);

    // @name 标记
    // @description 供运行时使用的附加文本。
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(tag);

    // @name 鼠标指针
    // @description 设置光标形状，例如到字节集 (4) 设置为沙漏型。
    // @type 字节集
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(mouse_pointer);
};

// @component_base visual_component
// @dui_event mouse_left_down buttondown none
// @dui_event mouse_left_up buttonup none
// @dui_event double_click dblclick none
// @dui_event mouse_right_down rbuttondown none
// @dui_event mouse_right_up contextmenu none
// @dui_event mouse_move mousemove none
// @dui_event focus_in setfocus none
// @dui_event focus_out killfocus none
// @dui_event key_down keydown none
// @dui_event key_up keyup none
class SuVisualComponent : public SuComponent {
public:
    // @name 可视
    // @description 设置组件是否可见。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(visible);

    // @name 禁止
    // @description 设置是否禁止用户操作。
    // @type 逻辑型
    // @group 基本
    SULANG_DUI_PROPERTY(disabled);

    // @name 显示
    // @description 显示组件。
    // @group 方法
    SULANG_DUI_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    // @group 方法
    SULANG_DUI_METHOD(hide);

    // @name 鼠标左键被按下
    // @description 鼠标左键在组件上按下时触发。
    // @group 事件
    SULANG_DUI_EVENT(mouse_left_down);

    // @name 鼠标左键被放开
    // @description 鼠标左键在组件上放开时触发。
    // @group 事件
    SULANG_DUI_EVENT(mouse_left_up);

    // @name 被双击
    // @description 鼠标左键在组件上双击时触发。
    // @group 事件
    SULANG_DUI_EVENT(double_click);

    // @name 鼠标右键被按下
    // @description 鼠标右键在组件上按下时触发。
    // @group 事件
    SULANG_DUI_EVENT(mouse_right_down);

    // @name 鼠标右键被放开
    // @description 鼠标右键在组件上放开时触发（duilib 以 WM_CONTEXTMENU 承载右键抬起）。
    // @group 事件
    SULANG_DUI_EVENT(mouse_right_up);

    // @name 鼠标位置被移动
    // @description 鼠标在组件上移动时触发。
    // @group 事件
    SULANG_DUI_EVENT(mouse_move);

    // @name 获得焦点
    // @description 组件获得输入焦点时触发。
    // @group 事件
    SULANG_DUI_EVENT(focus_in);

    // @name 失去焦点
    // @description 组件失去输入焦点时触发。
    // @group 事件
    SULANG_DUI_EVENT(focus_out);

    // @name 按下某键
    // @description 组件拥有焦点时按下键盘按键触发。
    // @group 事件
    SULANG_DUI_EVENT(key_down);

    // @name 放开某键
    // @description 组件拥有焦点时放开键盘按键触发。
    // @group 事件
    SULANG_DUI_EVENT(key_up);
};

// @component_base tab_focus
class SuTabFocus {
public:
    // @name 可停留焦点
    // @description 设置键盘在组件间导航时是否允许停留在当前组件。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(tab_stop);

    // @name 停留顺序
    // @description 键盘导航时按数值从小到大排列。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(tab_order);
};

// @component_base focus_method
class SuFocusMethod {
public:
    // @name 获取焦点
    // @description 使组件获得输入焦点。
    // @group 方法
    SULANG_DUI_METHOD(set_focus);
};

// @component_base font_properties
class SuFontProperties {
public:
    // @name 字体
    // @description 设置字体名称、大小、角度及文字样式。
    // @type 字体
    // @group 字体
    SULANG_DUI_PROPERTY(font);

    // @name 字体名称
    // @description 设置组件文字使用的字体名称。
    // @type 字体型
    // @default "Microsoft YaHei UI"
    // @group 字体
    SULANG_DUI_PROPERTY(font_family);

    // @name 字号
    // @description 设置组件文字的磅值大小。
    // @type 整数型
    // @default 9
    // @group 字体
    SULANG_DUI_PROPERTY(font_size);

    // @name 字体加粗
    // @description 控制组件文字是否使用粗体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_bold);

    // @name 字体斜体
    // @description 控制组件文字是否使用斜体。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_italic);

    // @name 字体下划线
    // @description 控制组件文字是否显示下划线。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_underline);

    // @name 删除线
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(font_strike_out);

    // @name 角度
    // @description 字体旋转角度，单位为十分之一度。
    // @type 整数型
    // @default 0
    // @group 字体
    SULANG_DUI_PROPERTY(font_angle);
};

// @component_base edit_interfaces
// @dui_event text_changed textchanged none
class SuEditInterfaces {
public:
    // @name 内容
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 文本颜色
    // @description 设置组件文字颜色。
    // @type 整数型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 整数型
    // @default "#ffffff"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 边框
    // @description 参考样式 0 到 5。
    // @type 整数型
    // @default 5
    // @group 基本
    SULANG_DUI_PROPERTY(border_style);

    // @name 隐藏选择
    // @description 失去焦点时隐藏高亮，保留选区。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(hide_selection);

    // @name 滚动条
    // @description 0 无，1 横向，2 纵向，3 双向，仅在多行方式下生效。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(scrollbars);

    // @name 输入方式
    // @description 参考输入方式 0 到 11。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(input_mode);

    // @name 转换方式
    // @description 0 不转换，1 转小写，2 转大写。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(convert_mode);

    // @name 数据源
    // @description 提供数据的组件名称。
    // @type 文本型
    // @default ""
    // @group 数据
    SULANG_DUI_PROPERTY(data_source);

    // @name 数据列
    // @description 指定列名或从 1 开始的列序号文本。
    // @type 文本型
    // @default ""
    // @group 数据
    SULANG_DUI_PROPERTY(data_column);

    // @name 只读
    // @description 控制编辑内容是否只读。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(read_only);

    // @name 最大允许长度
    // @description 限制可输入的字符数，0 表示不限制。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(max_length);

    // @name 起始选择位置
    // @description 零基选区起点，无选区时为光标位置。-1 将光标移到文本尾部。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(selection_start);

    // @name 被选择字符数
    // @description 设置为 -1 时选择全部文本。
    // @type 整数型
    // @group 基本
    SULANG_DUI_PROPERTY(selection_length);

    // @name 被选择文本
    // @description 运行时返回或替换当前选区。
    // @type 文本型
    // @runtime_only true
    // @group 基本
    SULANG_DUI_PROPERTY(selected_text);

    // @name 加入文本
    // @description 将传入的各段文本依次加入内容尾部。
    // @return_type 无返回值
    // @group 方法
    // @param_name text 欲加入文本
    // @param_type text 文本型
    // @repeat_last_parameter true
    SULANG_DUI_METHOD(append_text, text);

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 全选
    // @description 选中编辑框中的全部文本。
    // @group 方法
    SULANG_DUI_METHOD(select_all);

    // @name 内容被改变
    // @description 组件文本内容发生变化时触发。
    // @group 事件
    SULANG_DUI_EVENT(text_changed);
};

// @component_base list_commands
// 列表类组件共用的属性与命令；不含事件，事件路由由各组件按后端自行声明。
class SuListCommands {
public:
    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 整数型
    // @default "#ffffff"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 现行选中项
    // @description 设置当前选中项目的索引。
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

    // @name 行间距
    // @description 指定列表项目行之间的间距。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(row_spacing);

    // @name 文本颜色
    // @description 指定列表项目的文本颜色。
    // @type 整数型
    // @default 0
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 取项目数
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(item_count);

    // @name 取项目数值
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SULANG_DUI_METHOD(item_value, arg1);

    // @name 置项目数值
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的项目数值
    // @param_type arg2 整数型
    SULANG_DUI_METHOD(set_item_value, arg1, arg2);

    // @name 取项目文本
    // @return_type 文本型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SULANG_DUI_METHOD(item_text, arg1);

    // @name 置项目文本
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    // @param_name arg2 欲置入的项目文本
    // @param_type arg2 文本型
    SULANG_DUI_METHOD(set_item_text, arg1, arg2);

    // @name 加入项目
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲加入项目的文本
    // @param_type arg1 文本型
    // @param_name arg2 与欲加入项目相关的数值
    // @param_type arg2 整数型
    // @param_optional arg2 true
    SULANG_DUI_METHOD(add_item, arg1, arg2);

    // @name 插入项目
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲插入的位置
    // @param_type arg1 整数型
    // @param_name arg2 欲插入项目的文本
    // @param_type arg2 文本型
    // @param_name arg3 与欲插入项目相关的数值
    // @param_type arg3 整数型
    // @param_optional arg3 true
    SULANG_DUI_METHOD(insert_item, arg1, arg2, arg3);

    // @name 删除项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name arg1 项目索引
    // @param_type arg1 整数型
    SULANG_DUI_METHOD(delete_item, arg1);

    // @name 选择
    // @return_type 整数型
    // @group 方法
    // @param_name arg1 欲选择的项目文本
    // @param_type arg1 文本型
    SULANG_DUI_METHOD(select_item_text, arg1);
};

// @component_base list_items
// @dui_event selection_changed itemselect none
// duilib 列表控件（组合框、列表框）在列表公共命令之上提供选择变化事件。
class SuListItems : public SuListCommands {
public:
    // @name 列表项被选择
    // @description 组件当前选择发生变化时触发。
    // @group 事件
    SULANG_DUI_EVENT(selection_changed);
};

// @component_base option_interfaces
// @dui_event click click none
class SuOptionInterfaces {
public:
    // @name 文本颜色
    // @description 设置组件文字颜色。
    // @type 整数型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 横向对齐方式
    // @description 0 左边，1 居中，2 右边。
    // @type 整数型
    // @default 0
    // @group 字体
    SULANG_DUI_PROPERTY(alignment);

    // @name 纵向对齐方式
    // @description 0 顶边，1 居中，2 底边。
    // @type 整数型
    // @default 1
    // @group 字体
    SULANG_DUI_PROPERTY(vertical_alignment);

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 整数型
    // @default "#FFFFFF"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 选中
    // @description 设置组件是否处于选中状态。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(checked);

    // @name 切换选中
    // @description 切换组件的选中状态。
    // @group 方法
    SULANG_DUI_METHOD(toggle);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SULANG_DUI_EVENT(click);
};

// @component_base range_properties
class SuRangeProperties {
public:
    // @name 最小位置
    // @description 位置范围的下限。
    // @type 整数型
    // @default 0
    // @group 位置
    SULANG_DUI_PROPERTY(minimum);

    // @name 最大位置
    // @description 位置范围的上限。
    // @type 整数型
    // @default 100
    // @group 位置
    SULANG_DUI_PROPERTY(maximum);

    // @name 位置
    // @description 设置或读取当前值，超出范围时自动钳制。
    // @type 整数型
    // @default 0
    // @group 位置
    SULANG_DUI_PROPERTY(value);

    // @name 背景颜色
    // @description 设置控件背景颜色。
    // @type 颜色型
    // @default "#e9edf2"
    // @group 外观
    SULANG_DUI_PROPERTY(background_color);
};

// @component_base position_interfaces
class SuPositionInterfaces {
public:
    // @name 行改变值
    // @description 使用方向键或增减按钮时改变的数值。
    // @type 整数型
    // @default 1
    // @group 位置
    SULANG_DUI_PROPERTY(line_step);
};

// @component_base scrollbar_properties
// @dui_event position_changed scroll none
class SuScrollbarProperties {
public:
    // @name 页改变值
    // @description 单击滑块两侧空白区域时改变的数值。
    // @type 整数型
    // @default 10
    // @group 位置
    SULANG_DUI_PROPERTY(page_step);

    // @name 允许拖动跟踪
    // @description 开启时拖动中通知，关闭时在松手时通知。
    // @type 逻辑型
    // @default true
    // @group 位置
    SULANG_DUI_PROPERTY(track_drag);

    // @name 位置被改变
    // @description 用户操作改变当前位置时触发，可读取组件的位置属性。
    // @group 事件
    SULANG_DUI_EVENT(position_changed);
};

// @component_base path_list_interfaces
class SuPathListInterfaces {
public:
    // @name 刷新
    // @group 方法
    SULANG_DUI_METHOD(refresh);
};

// @component_base date_interfaces
// @dui_event date_changed datechanged none
class SuDateInterfaces {
public:
    // @name 最小日期
    // @type 日期时间型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(minimum_date);

    // @name 最大日期
    // @type 日期时间型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(maximum_date);

    // @name 选择日期被改变
    // @group 事件
    SULANG_DUI_EVENT(date_changed);
};
