#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component button
// @name 按钮
// @description 用于触发操作的标准按钮组件。
// @name_prefix 按钮
// @default_text "按钮"
// @default_size 96 32
// @dui_create xml
// @dui_control Button
// @dui_event click click none
class CSuButton final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuFontProperties {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "按钮"
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 文字颜色
    // @description 设置组件文字颜色。
    // @type 颜色型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 背景颜色
    // @description 设置组件背景颜色。
    // @type 颜色型
    // @default "#f5f5f5"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

    // @name 横向对齐方式
    // @description 设置组件内容的对齐方式。
    // @type 整数型
    // @default 1
    // @group 字体
    SULANG_DUI_PROPERTY(alignment);

    // @name 纵向对齐方式
    // @description 0 顶边，1 居中，2 底边。
    // @type 整数型
    // @default 1
    // @group 字体
    SULANG_DUI_PROPERTY(vertical_alignment);

    // @name 单击
    // @description 以编程方式触发按钮单击。
    // @group 方法
    SULANG_DUI_METHOD(click);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SULANG_DUI_EVENT(click);

};
