#pragma once

#include <dui_component_sdk.h>

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component radio
// @name 单选框
// @description 用于在一组选项中进行单选的单选框组件。
// @name_prefix 单选框
// @default_text "单选框"
// @default_size 112 26
// @dui_create xml
// @dui_control Option
// @dui_event click click sender
// @dui_event mouse_left_down buttondown sender
// @dui_event mouse_left_up buttonup sender
// @dui_event double_click dblclick sender
// @dui_event mouse_right_down rbuttondown sender
// @dui_event mouse_right_up contextmenu sender
// @dui_event mouse_move mousemove sender
// @dui_event focus_in setfocus sender
// @dui_event focus_out killfocus sender
// @dui_event key_down keydown sender
// @dui_event key_up keyup sender
class CSuRadioButton final {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "单选框"
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 可见
    // @description 控制组件是否可见。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(visible);

    // @name 启用
    // @description 控制组件是否允许交互。
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(enabled);

    // @name 字体
    // @description 设置组件文字使用的字体名称。
    // @type 字体型
    // @default "Microsoft YaHei UI"
    // @group 字体
    SULANG_DUI_PROPERTY(font_family);

    // @name 字号
    // @description 设置组件文字的磅值大小，范围为 6 到 72。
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

    // @name 文字颜色
    // @description 设置组件文字颜色。
    // @type 颜色型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 颜色型
    // @default "#FFFFFF"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 选项组
    // @description 同一选项组内的单选框互斥，组内只能有一个处于选中状态；不同组名互不影响。
    // @type 文本型
    // @default "选项组1"
    // @group 基本
    SULANG_DUI_PROPERTY(group);

    // @name 选中
    // @description 设置组件是否处于选中状态。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(checked);

    // @name 获取焦点
    // @description 使组件获得输入焦点。
    // @group 方法
    SULANG_DUI_METHOD(set_focus);

    // @name 显示
    // @description 显示组件。
    // @group 方法
    SULANG_DUI_METHOD(show);

    // @name 隐藏
    // @description 隐藏组件。
    // @group 方法
    SULANG_DUI_METHOD(hide);

    // @name 切换选中
    // @description 切换组件的选中状态。
    // @group 方法
    SULANG_DUI_METHOD(toggle);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(click, sender);

    // @name 鼠标左键被按下
    // @description 鼠标左键在组件上按下时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(mouse_left_down, sender);

    // @name 鼠标左键被放开
    // @description 鼠标左键在组件上放开时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(mouse_left_up, sender);

    // @name 被双击
    // @description 鼠标左键在组件上双击时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(double_click, sender);

    // @name 鼠标右键被按下
    // @description 鼠标右键在组件上按下时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(mouse_right_down, sender);

    // @name 鼠标右键被放开
    // @description 鼠标右键在组件上放开时触发（duilib 以 WM_CONTEXTMENU 承载右键抬起）。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(mouse_right_up, sender);

    // @name 鼠标位置被移动
    // @description 鼠标在组件上移动时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(mouse_move, sender);

    // @name 获得焦点
    // @description 组件获得输入焦点时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(focus_in, sender);

    // @name 失去焦点
    // @description 组件失去输入焦点时触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(focus_out, sender);

    // @name 按下某键
    // @description 组件拥有焦点时按下键盘按键触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(key_down, sender);

    // @name 放开某键
    // @description 组件拥有焦点时放开键盘按键触发。
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件名称
    // @group 事件
    SULANG_DUI_EVENT(key_up, sender);


};
