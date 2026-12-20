#pragma once

#include "component_interfaces.h"

// 选择列表框由 Win32 ListView 承载（见 dui_native_controls.h 的 ChoiceControl），
// 项目数值存放在 LVITEM 的 lParam 中，勾选状态使用 ListView 自带复选框。
// @component checked_list
// @name 选择列表框
// @name_prefix 选择列表框
// @default_text ""
// @default_size 180 112
// @preview QListWidget
// @dui_create xml
// @dui_control SuCheckedList
// @dui_event checked_list_selected checklistselection none
// @dui_event check_state_changed checkstatechanged none
// @dui_event checked_list_double_click checklistdoubleclick none
class CSuCheckedList final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuListCommands {
public:
    // @name 设计期项目
    // @description 使用逐行文本初始化列表。
    // @type 文本数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 选中项目
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(checked_indices);

    // @name 单选
    // @description 只允许勾选一个项目，勾选新项目时自动取消其他项目的勾选状态。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(single_check);

    // @name 取顶端可见项目
    // @description 返回顶端可见项目的零基索引，失败返回 -1。
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(top_index);

    // @name 置顶端可见项目
    // @description 滚动列表以显示指定项目，项目索引从 0 开始。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(set_top_index, index);

    // @name 是否被选中
    // @description 返回指定项目是否处于勾选状态。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(is_item_checked, index);

    // @name 选中项目
    // @description 设置指定项目的勾选状态，返回设置是否成功。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 欲选择或取消选择的项目索引
    // @param_type index 整数型
    // @param_name checked 欲置入的项目选择状态
    // @param_type checked 逻辑型
    // @param_optional checked true
    SULANG_DUI_METHOD(set_item_checked, index, checked);

    // @name 是否被允许
    // @description 返回指定项目是否允许用户改变勾选状态。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(is_item_allowed, index);

    // @name 允许
    // @description 设置指定项目是否允许用户改变勾选状态，返回设置是否成功。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 欲允许或禁止操作的项目索引
    // @param_type index 整数型
    // @param_name allowed 允许或禁止
    // @param_type allowed 逻辑型
    // @param_optional allowed true
    SULANG_DUI_METHOD(set_item_allowed, index, allowed);

    // @name 列表项被选择
    // @group 事件
    SULANG_DUI_EVENT(checked_list_selected);

    // @name 选中状态被改变
    // @group 事件
    SULANG_DUI_EVENT(check_state_changed);

    // @name 双击选择
    // @group 事件
    SULANG_DUI_EVENT(checked_list_double_click);

};
