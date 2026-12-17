#pragma once

#include "component_interfaces.h"

// 参考界面组件支持库的分组框声明，运行期由 DUI SDK 实现。
// @component groupbox
// @name 分组框
// @name_prefix 分组框
// @default_text "分组框"
// @default_size 200 124
// @preview QGroupBox
// @dui_create xml
// @dui_control SuGroupBox
class CSuGroupBox final : public SuVisualComponent, public SuFontProperties {
public:
    // @name 标题
    // @description 设置分组框标题。
    // @type 文本型
    // @default "分组框"
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 对齐方式
    // @description 设置标题的横向对齐方式。
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(alignment);

    // @name 文本颜色
    // @description 设置标题文字颜色。
    // @type 整数型
    // @default "#202124"
    // @group 字体
    SULANG_DUI_PROPERTY(text_color);

    // @name 背景颜色
    // @description 设置分组框背景颜色。
    // @type 整数型
    // @default "transparent"
    // @group 字体
    SULANG_DUI_PROPERTY(background_color);

};
