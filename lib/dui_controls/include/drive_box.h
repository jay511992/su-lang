#pragma once

#include "component_interfaces.h"

// @component drive_box
// @name 驱动器框
// @name_prefix 驱动器选择框
// @default_text ""
// @default_size 148 28
// @preview QComboBox
// @dui_create xml
// @dui_control SuDriveBox
// @dui_event drive_changed drivechanged none
class CSuDriveBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuPathListInterfaces {
public:
    // @name 驱动器
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(selected_path);

    // @name 驱动器被改变
    // @group 事件
    SULANG_DUI_EVENT(drive_changed);

};
