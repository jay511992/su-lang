#pragma once
#include "component_interfaces.h"

// @component picture
// @name 图片框
// @description 系统原生图片框。
// @name_prefix 图片框
// @default_size 180 120
// @preview QLabel
// @win32_factory picture
class SuWin32Picture : public SuWin32Base {
public:
    // @name 图片
    // @description 图片文件路径，支持 PNG、JPEG 和 BMP。
    // @type 文本型
    // @default ""
    // @group 基本
    SU_WIN32_PROPERTY(image);

    // @name 被单击
    // @description 用户单击组件时触发。
    // @group 事件
    SU_WIN32_EVENT(click);

    // @name 清除图片
    // @group 方法
    SU_WIN32_METHOD(clear_image);
};
