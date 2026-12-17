#pragma once

#include "component_interfaces.h"

// @component tabs
// @name 选择夹
// @name_prefix 选择夹
// @default_text ""
// @default_size 256 156
// @preview QTabWidget
// @dui_create xml
// @dui_control SuTabs
// @dui_event tab_changed tabchanged none
// @dui_event tab_changing tabchanging none
// @dui_event tab_click tabclick none
class CSuTabs final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 子夹标题
    // @description SuLang 设计期页标题列表。
    // @type 文本数组
    // @default ["页面 1", "页面 2"]
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 现行子夹
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(current_index);

    // @name 取子夹数目
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(tab_count);

    // @name 取子夹名称
    // @return_type 文本型
    // @param_name index 子夹索引
    // @param_type index 整数型
    // @param index 从 1 开始。
    // @group 方法
    SULANG_DUI_METHOD(tab_name, index);

    // @name 置子夹名称
    // @return_type 逻辑型
    // @param_name index 子夹索引
    // @param_type index 整数型
    // @param index 从 1 开始。
    // @param_name title 欲置入的子夹名称
    // @param_type title 文本型
    // @group 方法
    SULANG_DUI_METHOD(set_tab_name, index, title);

    // @name 将改变子夹
    // @return_type 逻辑型
    // @group 事件
    SULANG_DUI_EVENT(tab_changing);

    // @name 被单击
    // @group 事件
    SULANG_DUI_EVENT(tab_click);

    // @name 子夹被改变
    // @group 事件
    SULANG_DUI_EVENT(tab_changed);

};
