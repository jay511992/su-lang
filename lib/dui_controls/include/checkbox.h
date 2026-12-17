#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component checkbox
// @name 复选框
// @description 用于切换独立逻辑状态的复选框组件。
// @name_prefix 复选框
// @default_text "复选框"
// @default_size 112 26
// @dui_create xml
// @dui_control CheckBox
class CSuCheckBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuFontProperties, public SuOptionInterfaces {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "复选框"
    // @group 基本
    SULANG_DUI_PROPERTY(text);

};
