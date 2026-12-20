#pragma once
#include "component_interfaces.h"

// @component progress
// @name 进度条
// @description 系统原生进度条。
// @name_prefix 进度条
// @default_size 176 22
// @preview QProgressBar
// @win32_factory progress
class SuWin32Progress : public SuWin32Base {
public:
    // @name 最小值
    // @description 最小值。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(minimum);

    // @name 最大值
    // @description 最大值。
    // @type 整数型
    // @default 100
    // @group 基本
    SU_WIN32_PROPERTY(maximum);

    // @name 位置
    // @description 位置。
    // @type 整数型
    // @default 0
    // @group 基本
    SU_WIN32_PROPERTY(value);
};
