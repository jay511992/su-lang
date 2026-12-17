#pragma once

#include "component_interfaces.h"

// 参考界面组件支持库的纵向滚动条声明，运行期由 DUI SDK 实现。
// @component vscrollbar
// @name 纵向滚动条
// @name_prefix 纵向滚动条
// @default_text ""
// @default_size 20 144
// @preview QScrollBar
// @dui_create xml
// @dui_control ScrollBar
// @dui_style hor="false"
class CSuVScrollBar final : public SuVisualComponent, public SuTabFocus, public SuRangeProperties, public SuPositionInterfaces, public SuScrollbarProperties {
public:
};
