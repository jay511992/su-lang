#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component listbox
// @name 列表框
// @description 用于显示和选择列表项目的列表框组件。
// @name_prefix 列表框
// @default_text ""
// @default_size 180 104
// @dui_create xml
// @dui_control List
// @default_event selection_changed
// @dui_event list_item_double_click listitemdoubleclick none
class CSuListBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuListItems {
public:
    // @name 项目
    // @description 设置组件显示的项目集合。
    // @type 文本型数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 允许选择多项
    // @description 允许同时选择多个项目。多选时现行选中项恒为 -1。
    // @type 逻辑型
    // @default false
    // @group 基本
    SULANG_DUI_PROPERTY(multi_select);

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

    // @name 取已选择项目数
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(selected_count);

    // @name 取所有被选择项目
    // @return_type 整数型数组
    // @group 方法
    SULANG_DUI_METHOD(selected_indices);

    // @name 是否被选择
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(is_item_selected, index);

    // @name 选择项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 欲选择或取消选择的项目索引
    // @param_type index 整数型
    // @param_name selected 欲置入的项目选择状态
    // @param_type selected 逻辑型
    // @param_optional selected true
    SULANG_DUI_METHOD(set_item_selected, index, selected);

    // @name 取焦点项目
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(caret_index);

    // @name 置焦点项目
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(set_caret_index, index);

    // @name 双击选择
    // @group 事件
    SULANG_DUI_EVENT(list_item_double_click);

};
