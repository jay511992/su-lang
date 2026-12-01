#pragma once

#include <dui_component_sdk.h>

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component combo
// @name 组合框
// @description 用于从下拉选项中选择内容的组合框组件。
// @name_prefix 组合框
// @default_text ""
// @default_size 160 28
// @dui_create xml
// @dui_control Combo
// @dui_event selection_changed itemselect selection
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
class CSuComboBox final {
public:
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

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 颜色型
    // @default "#ffffff"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 选项
    // @description 设置组件显示的项目集合。
    // @type 文本型数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 当前索引
    // @description 设置当前选中项目的索引。
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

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

    // @name 清空
    // @description 清空组件当前内容。
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 选择改变
    // @description 组件当前选择发生变化时触发。
    // @param_name index 索引
    // @param_type index 整数型
    // @param index
    // @param_name text 文本
    // @param_type text 文本型
    // @param text
    // @group 事件
    SULANG_DUI_EVENT(selection_changed, index, text);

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
