#pragma once

#include "component_interfaces.h"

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
class CSuCheckedList final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod {
public:
    // @name 设计期项目
    // @description 使用逐行文本初始化列表。
    // @type 文本数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 现行选中项
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

    // @name 选中项目
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(checked_indices);

    // @name 清空
    // @group 方法
    SULANG_DUI_METHOD(clear);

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
