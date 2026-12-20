#pragma once
#include "component_interfaces.h"

// @component hyperlink
// @name 超级链接框
// @description 系统原生超级链接框。
// @name_prefix 超级链接框
// @default_size 152 24
// @preview QLabel
// @win32_factory hyperlink
// @default_text "超级链接"
class SuWin32Hyperlink : public SuWin32Base, public SuNativeTabFocus {
public:
    // @name 标题
    // @description 标题。
    // @type 文本型
    // @default "超级链接"
    // @group 基本
    SU_WIN32_PROPERTY(text);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SU_WIN32_EVENT(click);

    // @name Internet地址
    // @description 跳转方法使用的 HTTP 或 HTTPS 网址。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(url);

    // @name 跳转
    // @group 方法
    SU_WIN32_METHOD(navigate);
};
