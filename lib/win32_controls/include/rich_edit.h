#pragma once
#include "component_interfaces.h"

// @component rich_edit
// @name 富文本框
// @description 系统原生富文本框。
// @name_prefix 富文本框
// @default_size 220 120
// @preview QPlainTextEdit
// @win32_factory rich_edit
class SuWin32RichEdit : public SuWin32Base, public SuNativeTabFocus, public SuNativeEdit {
public:
    // @name 内容
    // @description 内容。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 只读
    // @description 只读。
    // @type 逻辑型
    // @default false
    // @group 基本
    SU_WIN32_PROPERTY(read_only);

    // @name 最大长度
    // @description 最大长度。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(max_length);

    // @name 被改变
    // @description 编辑框内容改变时触发（EN_CHANGE）。
    // @group 事件
    SU_WIN32_EVENT(text_changed);
};
