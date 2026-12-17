#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component label
// @name 标签
// @description 用于显示静态文本的标签组件。
// @name_prefix 标签
// @default_text "标签"
// @default_size 88 24
// @dui_create xml
// @dui_control Label
class CSuLabel final : public SuVisualComponent, public SuFocusMethod, public SuFontProperties {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "标签"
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

    // @name 横向对齐方式
    // @description 设置组件内容的对齐方式。
    // @type 整数型
    // @default 0
    // @group 字体
    SULANG_DUI_PROPERTY(alignment);

    // @name 纵向对齐方式
    // @description 0 顶对齐，1 居中，2 底对齐，自动折行时无效。
    // @type 整数型
    // @default 1
    // @group 字体
    SULANG_DUI_PROPERTY(vertical_alignment);

    // @name 是否自动折行
    // @description 文本超过右边界后自动换行。
    // @type 逻辑型
    // @default false
    // @group 字体
    SULANG_DUI_PROPERTY(word_wrap);

};
