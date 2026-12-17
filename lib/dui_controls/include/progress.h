#pragma once

#include "component_interfaces.h"

// 参考界面组件支持库的进度条声明，运行期由 DUI SDK 实现。
// @component progress
// @name 进度条
// @name_prefix 进度条
// @default_text ""
// @default_size 176 22
// @preview QProgressBar
// @dui_create xml
// @dui_control Progress
class CSuProgress final : public SuVisualComponent, public SuRangeProperties {
public:
    // @name 方向
    // @description 0 表示横向，1 表示纵向。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(orientation);

    // @name 显示方式
    // @description 0 表示分块显示，1 表示连续显示。
    // @type 整数型
    // @default 1
    // @group 外观
    SULANG_DUI_PROPERTY(draw_mode);

    // @name 填充颜色
    // @description 设置进度填充颜色。
    // @type 颜色型
    // @default "#2D7DD2"
    // @group 外观
    SULANG_DUI_PROPERTY(fill_color);

    // @name 边框
    // @description 0 无边框，1 凹入式，2 凸出式，3 浅凹入式，4 镜框式，5 单线边框式。
    // @type 整数型
    // @default 5
    // @group 外观
    SULANG_DUI_PROPERTY(border_style);

};
