#pragma once

#include "component_interfaces.h"

// @component canvas
// @name 画板
// @name_prefix 画板
// @default_text ""
// @default_size 220 140
// @preview SuCanvas
// @dui_create xml
// @dui_control SuCanvas
// @dui_event draw canvasdraw rectangle
class CSuCanvas final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod {
public:
    // @name 画板背景色
    // @type 整数型
    // @default "#ffffff"
    // @group 基本
    SULANG_DUI_PROPERTY(background_color);

    // @name 画笔颜色
    // @type 整数型
    // @default "#202124"
    // @group 基本
    SULANG_DUI_PROPERTY(line_color);

    // @name 画笔粗细
    // @type 整数型
    // @default 1
    // @group 基本
    SULANG_DUI_PROPERTY(line_width);

    // @name 清空
    // @group 方法
    SULANG_DUI_METHOD(clear);

    // @name 绘画
    // @group 事件
    // @param_name left 重画区左边
    // @param_type left 整数型
    // @param_name top 重画区上边
    // @param_type top 整数型
    // @param_name right 重画区右边
    // @param_type right 整数型
    // @param_name bottom 重画区下边
    // @param_type bottom 整数型
    SULANG_DUI_EVENT(draw, left, top, right, bottom);

};
