#pragma once

#include "component_interfaces.h"

// @component hyperlink
// @name 超级链接框
// @name_prefix 超级链接框
// @default_text "超级链接"
// @default_size 152 24
// @preview SuHyperlink
// @dui_create xml
// @dui_control SuHyperlink
// @dui_event link_clicked linkclicked none
class CSuHyperlink final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 标题
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name Internet地址
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(url);

    // @name 跳转
    // @group 方法
    SULANG_DUI_METHOD(open);

    // @name 链接被单击
    // @group 事件
    SULANG_DUI_EVENT(link_clicked);

};
