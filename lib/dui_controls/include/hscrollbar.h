#pragma once

#include "component_interfaces.h"

// 参考界面组件支持库的横向滚动条声明，运行期由 DUI SDK 实现。
// @component hscrollbar
// @name 横向滚动条
// @name_prefix 横向滚动条
// @default_text ""
// @default_size 168 20
// @preview QScrollBar
// @dui_create xml
// @dui_control ScrollBar
// @dui_style hor="true"
class CSuHScrollBar final : public SuVisualComponent, public SuTabFocus, public SuRangeProperties, public SuPositionInterfaces, public SuScrollbarProperties {
public:
};
