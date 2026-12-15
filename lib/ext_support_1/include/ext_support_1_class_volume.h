#pragma once
#include "ext_support_1_types.h"

// @class 类_系统音量
// @class_source 支持库/扩展支持库1/类_系统音量.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1VolumeHandle
// 类_系统音量：本头文件是易语言类模块「类_系统音量」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1VolumeHandle = ExtSupport1Handle;

// @name 类_系统音量.创建
// @description 创建 类_系统音量 实例并返回其句柄；不再使用时用“类_系统音量.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1VolumeHandle ExtSupport1VolumeCreate();

// @name 类_系统音量.释放
// @description 释放由“类_系统音量.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统音量 实例句柄，由“类_系统音量.创建”返回
bool ExtSupport1VolumeRelease(ExtSupport1VolumeHandle self);

// 类模块方法: 类_系统音量.获取音量
// @class 类_系统音量
// @method 获取音量
// @name 类_系统音量.获取音量
// @description 类_系统音量 的“获取音量”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统音量 实例句柄，由“类_系统音量.创建”返回
std::int32_t ExtSupport1VolumeM01(ExtSupport1VolumeHandle self);

// 类模块方法: 类_系统音量.静音
// @class 类_系统音量
// @method 静音
// @name 类_系统音量.静音
// @description 类_系统音量 的“静音”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统音量 实例句柄，由“类_系统音量.创建”返回
// @param_name p1 是否静音
// @param_type p1 逻辑型
// @param p1 真为静音，假为关闭静音。
std::int32_t ExtSupport1VolumeM02(ExtSupport1VolumeHandle self, bool p1);

// 类模块方法: 类_系统音量.设置音量
// @class 类_系统音量
// @method 设置音量
// @name 类_系统音量.设置音量
// @description 类_系统音量 的“设置音量”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统音量 实例句柄，由“类_系统音量.创建”返回
// @param_name p1 音量大小
// @param_type p1 整数型
// @param p1 0-100
// @param_name p2 声道
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 1为左声道，2为右声道
std::int32_t ExtSupport1VolumeM03(ExtSupport1VolumeHandle self, std::int32_t p1, std::int32_t p2 = 0);

// 类模块方法: 类_系统音量.是否静音
// @class 类_系统音量
// @method 是否静音
// @name 类_系统音量.是否静音
// @description 类_系统音量 的“是否静音”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统音量 实例句柄，由“类_系统音量.创建”返回
bool ExtSupport1VolumeM04(ExtSupport1VolumeHandle self);
