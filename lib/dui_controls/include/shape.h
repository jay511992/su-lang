#pragma once

#include "component_interfaces.h"

// @component shape
// @name 外形框
// @name_prefix 外形框
// @default_text ""
// @default_size 140 92
// @preview SuShape
// @dui_create xml
// @dui_control SuShape
class CSuShape final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 背景颜色
    // @type 整数型
    // @default "#ffffff"
    // @group 基本
    SULANG_DUI_PROPERTY(background_color);

    // @name 外形
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(shape);

    // @name 线条颜色
    // @type 整数型
    // @default "#64748b"
    // @group 基本
    SULANG_DUI_PROPERTY(line_color);

    // @name 线宽
    // @type 整数型
    // @default 1
    // @group 基本
    SULANG_DUI_PROPERTY(line_width);

    // @name 线条效果
    // @description 0 通常，1 凹入，2 凸出。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(line_effect);

    // @name 线型
    // @description 0 无，1 直线，2 划线，3 点线，4 点划线，5 双点划线。
    // @type 整数型
    // @default 1
    // @group 外观
    SULANG_DUI_PROPERTY(line_style);

    // @name 填充颜色
    // @description 仅在外形不为线条时有效。
    // @type 整数型
    // @group 外观
    SULANG_DUI_PROPERTY(fill_color);

};
