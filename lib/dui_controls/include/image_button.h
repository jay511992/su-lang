#pragma once

#include "component_interfaces.h"

// @component image_button
// @name 图形按钮
// @name_prefix 图形按钮
// @default_text "图形按钮"
// @default_size 112 34
// @preview QPushButton
// @dui_create xml
// @dui_control SuImageButton
// @dui_event image_click click none
class CSuImageButton final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 标题
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 正常图片文件
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(image);

    // @name 点燃图片文件
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(hot_image);

    // @name 按下图片文件
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(pushed_image);

    // @name 禁止图片文件
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(disabled_image);

    // @name 被单击
    // @group 事件
    SULANG_DUI_EVENT(image_click);

};
