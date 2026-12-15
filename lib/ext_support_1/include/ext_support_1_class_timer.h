#pragma once
#include "ext_support_1_types.h"

// @class 类_时钟
// @class_source 支持库/扩展支持库1/类_时钟.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1TimerHandle
// 类_时钟：本头文件是易语言类模块「类_时钟」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1TimerHandle = ExtSupport1Handle;

// @name 类_时钟.创建实例
// @description 创建 类_时钟 实例并返回其句柄；不再使用时用“类_时钟.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1TimerHandle ExtSupport1TimerCreate();

// @name 类_时钟.释放
// @description 释放由“类_时钟.创建实例”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_时钟 实例句柄，由“类_时钟.创建实例”返回
bool ExtSupport1TimerRelease(ExtSupport1TimerHandle self);

// 类模块方法: 类_时钟.创建
// @class 类_时钟
// @method 创建
// @name 类_时钟.创建
// @description 类_时钟 的“创建”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_时钟 实例句柄，由“类_时钟.创建实例”返回
// @param_name p1 子程序
// @param_type p1 长整数型
// @param p1 周期执行事件。周期事件格式：无返回值，参数1：整数型(参数)，参数2逻辑型；本支持库以整数地址/句柄传递（长整数型）
// @param_name p2 时钟周期
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 默认为1000毫秒，即1秒。
// @param_name p3 时钟参数
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 传递给时钟周期事件的参数，该参数是周期事件的第一个参数
bool ExtSupport1TimerM01(ExtSupport1TimerHandle self, std::intptr_t p1, std::int32_t p2 = 0, std::int32_t p3 = 0);

// 类模块方法: 类_时钟.取周期
// @class 类_时钟
// @method 取周期
// @name 类_时钟.取周期
// @description 类_时钟 的“取周期”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_时钟 实例句柄，由“类_时钟.创建实例”返回
std::int32_t ExtSupport1TimerM02(ExtSupport1TimerHandle self);

// 类模块方法: 类_时钟.销毁
// @class 类_时钟
// @method 销毁
// @name 类_时钟.销毁
// @description 类_时钟 的“销毁”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_时钟 实例句柄，由“类_时钟.创建实例”返回
bool ExtSupport1TimerM03(ExtSupport1TimerHandle self);

// 类模块方法: 类_时钟.置周期
// @class 类_时钟
// @method 置周期
// @name 类_时钟.置周期
// @description 类_时钟 的“置周期”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_时钟 实例句柄，由“类_时钟.创建实例”返回
// @param_name p1 时钟周期
// @param_type p1 整数型
// @param p1 参数“时钟周期”
bool ExtSupport1TimerM04(ExtSupport1TimerHandle self, std::int32_t p1);
