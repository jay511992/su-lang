#pragma once

#include "component_interfaces.h"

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
// @default_event selection_changed
// @dui_event combo_opening dropdown none
// @dui_event combo_closed dropclosed none
class CSuComboBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuListItems {
public:
    // @name 选项
    // @description 设置组件显示的项目集合。
    // @type 文本型数组
    // @default []
    // @group 基本
    SULANG_DUI_PROPERTY(items);

    // @name 取顶端可见项目
    // @description 返回下拉列表顶端可见项目的零基索引。
    // @return_type 整数型
    // @group 方法
    SULANG_DUI_METHOD(top_index);

    // @name 置顶端可见项目
    // @description 滚动下拉列表到指定项目。
    // @return_type 逻辑型
    // @group 方法
    // @param_name index 项目索引
    // @param_type index 整数型
    SULANG_DUI_METHOD(set_top_index, index);

    // @name 将弹出列表
    // @description 展开下拉列表前触发，可在处理器中即时填充列表。
    // @group 事件
    SULANG_DUI_EVENT(combo_opening);

    // @name 列表被关闭
    // @description 下拉列表关闭后触发。
    // @group 事件
    SULANG_DUI_EVENT(combo_closed);

};
