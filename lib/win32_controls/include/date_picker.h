#pragma once
#include "component_interfaces.h"

// @component date_picker
// @name 日期框
// @description 系统原生日期框。
// @name_prefix 日期框
// @default_size 152 28
// @preview QDateEdit
// @win32_factory date_picker
class SuWin32DatePicker : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 日期
    // @description 格式为 YYYY-MM-DD，留空使用当前日期。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(date);

    // @name 日期改变
    // @description 用户改变日期时触发。
    // @group 事件
    SU_WIN32_EVENT(date_changed);
};
