#pragma once

#include "component_interfaces.h"

// @component spin
// @name 调节器
// @name_prefix 调节器
// @default_text ""
// @default_size 88 28
// @preview QSpinBox
// @dui_create xml
// @dui_control SuSpin
// @dui_event spin_pressed spinpressed integer
class CSuSpin final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 方向
    // @description 0 为横向，1 为纵向。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(orientation);

    // @name 热点跟踪
    // @type 逻辑型
    // @default true
    // @group 外观
    SULANG_DUI_PROPERTY(hot_track);

    // @name 最小位置
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(minimum);

    // @name 最大位置
    // @type 整数型
    // @default 100
    // @group 基本
    SULANG_DUI_PROPERTY(maximum);

    // @name 位置
    // @type 整数型
    // @default 0
    // @group 基本
    SULANG_DUI_PROPERTY(value);

    // @name 调节钮被按下
    // @group 事件
    // @param_name direction 按钮值
    // @param_type direction 整数型
    // @param direction 按钮值
    SULANG_DUI_EVENT(spin_pressed, direction);

};
