#pragma once

#include "component_interfaces.h"

// @component animation
// @name 影像框
// @name_prefix 影像框
// @default_text ""
// @default_size 160 112
// @preview SuAnimation
// @dui_create xml
// @dui_control SuAnimation
class CSuAnimation final : public SuVisualComponent, public SuFocusMethod {
public:
    // @name 文件名
    // @type 文本型
    // @default ""
    // @group 基本
    SULANG_DUI_PROPERTY(file_path);

    // @name 播放次数
    // @type 整数型
    // @default -1
    // @group 基本
    SULANG_DUI_PROPERTY(repeat_count);

    // @name 播放
    // @type 逻辑型
    // @default true
    // @group 基本
    SULANG_DUI_PROPERTY(playing);

    // @name 居中播放
    // @description 控制影像帧在客户区中的摆放位置。
    // @type 逻辑型
    // @default true
    // @group 外观
    SULANG_DUI_PROPERTY(center_playback);

    // @name 透明背景
    // @description 使用影像首帧的背景色作为透明色。
    // @type 逻辑型
    // @default true
    // @group 外观
    SULANG_DUI_PROPERTY(transparent_background);

    // @name 播放
    // @group 方法
    SULANG_DUI_METHOD(play);

    // @name 停止
    // @group 方法
    SULANG_DUI_METHOD(stop);

};
