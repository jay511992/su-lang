#pragma once

#include "component_interfaces.h"

// @component directory_box
// @name 目录框
// @name_prefix 目录框
// @default_text ""
// @default_size 200 116
// @preview QListWidget
// @dui_create xml
// @dui_control SuDirectoryBox
// @dui_event directory_changed directorychanged none
class CSuDirectoryBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuPathListInterfaces {
public:
    // @name 目录
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(directory);

    // @name 被选择目录
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(selected_path);

    // @name 目录被改变
    // @group 事件
    SULANG_DUI_EVENT(directory_changed);

};
