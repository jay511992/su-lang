#pragma once

#include "component_interfaces.h"

// @component file_box
// @name 文件框
// @name_prefix 文件框
// @default_text ""
// @default_size 200 116
// @preview QListWidget
// @dui_create xml
// @dui_control SuFileBox
// @dui_event file_changed filechanged none
// @dui_event file_double_click filedoubleclick none
class CSuFileBox final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuPathListInterfaces {
public:
    // @name 目录
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(directory);

    // @name 通配符
    // @type 文本型
    // @default "*"
    // @group 基本
    SULANG_DUI_PROPERTY(pattern);

    // @name 被选择文件
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(selected_path);

    // @name 选择文件被改变
    // @group 事件
    SULANG_DUI_EVENT(file_changed);

    // @name 双击选择
    // @group 事件
    SULANG_DUI_EVENT(file_double_click);

};
