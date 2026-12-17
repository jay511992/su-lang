#pragma once

#include "component_interfaces.h"

// @component date_picker
// @name 日期框
// @name_prefix 日期框
// @default_text ""
// @default_size 152 28
// @preview QDateEdit
// @dui_create xml
// @dui_control SuDatePicker
class CSuDatePicker final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuDateInterfaces {
public:
    // @name 今天
    // @type 日期时间型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(date);

};
