#pragma once

#include "component_interfaces.h"

// @component edit
// @name 编辑框
// @description 系统原生编辑框控件，对应 CreateWindowExW "EDIT" 类。 支持单行/多行、密码、只读、掩码等模式。
// @name_prefix 编辑框
// @default_text ""
// @default_size 150 25
// @preview QLineEdit ""
// @win32_factory edit
class SuWin32Edit : public SuWin32Base, public SuNativeTabFocus, public SuNativeEdit {
public:
    // @name 内容
    // @description 编辑框的当前文本内容。
    // @type 文本型
    // @default ""
    // @group 基本
    // @update 即时更新
    SU_WIN32_PROPERTY(text);

    // @name 只读
    // @description 是否只读模式（内容可选中但不可修改）。
    // @type 逻辑型
    // @default false
    // @group 基本
    // @update 即时更新
    SU_WIN32_PROPERTY(read_only);

    // @name 多行
    // @description 是否多行编辑模式。开启后支持回车换行和滚动条。
    // @type 逻辑型
    // @default false
    // @group 基本
    // @update 必须重建（样式变更）
    SU_WIN32_PROPERTY(multiline);

    // @name 密码
    // @description 是否密码模式（显示掩码字符）。密码内容禁止进入日志。
    // @type 逻辑型
    // @default false
    // @group 基本
    // @update 必须重建（样式变更）
    SU_WIN32_PROPERTY(password);

    // @name 数字输入
    // @description 是否只允许输入数字字符。
    // @type 逻辑型
    // @default false
    // @group 基本
    // @update 必须重建（样式变更）
    SU_WIN32_PROPERTY(number_only);

    // @name 最大长度
    // @description 允许输入的最大字符数（0 = 系统默认）。
    // @type 整数型
    // @default 0
    // @group 基本
    // @update 即时更新（EM_SETLIMITTEXT）
    SU_WIN32_PROPERTY(max_length);

    // @name 被改变
    // @description 编辑框内容改变时触发（EN_CHANGE）。
    // @group 事件
    SU_WIN32_EVENT(text_changed);
};
