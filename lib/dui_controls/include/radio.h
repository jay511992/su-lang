#pragma once

#include "component_interfaces.h"

// 内置组件直接映射到 duilib 原生控件；本头文件只声明组件元数据，
// 属性、方法与事件适配由 dui_component_sdk.h 统一实现。
// @component radio
// @name 单选框
// @description 用于在一组选项中进行单选的单选框组件。
// @name_prefix 单选框
// @default_text "单选框"
// @default_size 112 26
// @dui_create xml
// @dui_control Option
class CSuRadioButton final : public SuVisualComponent, public SuTabFocus, public SuFocusMethod, public SuFontProperties, public SuOptionInterfaces {
public:
    // @name 标题
    // @description 组件显示或编辑的文本内容。
    // @type 文本型
    // @default "单选框"
    // @group 基本
    SULANG_DUI_PROPERTY(text);

    // @name 选项组
    // @description 同一选项组内的单选框互斥，组内只能有一个处于选中状态；不同组名互不影响。
    // @type 文本型
    // @default "选项组1"
    // @group 基本
    SULANG_DUI_PROPERTY(group);

};
