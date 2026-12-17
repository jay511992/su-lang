#pragma once

#include "component_interfaces.h"

// 参考界面组件支持库的滑块条声明，运行期由 DUI SDK 实现。
// @component slider
// @name 滑块条
// @name_prefix 滑块条
// @default_text ""
// @default_size 168 28
// @preview QSlider
// @dui_create xml
// @dui_control Slider
// @dui_event position_changed valuechanged none
class CSuSlider final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuRangeProperties, public SuPositionInterfaces {
public:
    // @name 方向
    // @description 0 表示横向，1 表示纵向。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(orientation);

    // @name 页改变值
    // @description 使用上一页或下一页键改变位置的数值。
    // @type 整数型
    // @default 10
    // @group 位置
    SULANG_DUI_PROPERTY(page_step);

    // @name 边框
    // @description 0 无边框，1 凹入式，2 凸出式，3 浅凹入式，4 镜框式，5 单线边框式。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(border_style);

    // @name 刻度类型
    // @description 0 无，1 上或左，2 下或右，3 双向。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(tick_style);

    // @name 单位刻度值
    // @description 刻度之间的位置间隔。
    // @type 整数型
    // @default 1
    // @group 外观
    SULANG_DUI_PROPERTY(tick_frequency);

    // @name 允许选择
    // @description 显示首选择位置和选择长度指定的范围。
    // @type 逻辑型
    // @default false
    // @group 外观
    SULANG_DUI_PROPERTY(allow_selection);

    // @name 首选择位置
    // @description 选择范围的起点。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(selection_start);

    // @name 选择长度
    // @description 选择范围的位置长度。
    // @type 整数型
    // @default 0
    // @group 外观
    SULANG_DUI_PROPERTY(selection_length);

    // @name 位置被改变
    // @description 用户操作改变当前位置时触发，可读取组件的位置属性。
    // @group 事件
    SULANG_DUI_EVENT(position_changed);

};
