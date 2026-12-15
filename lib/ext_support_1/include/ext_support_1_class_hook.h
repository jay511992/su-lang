#pragma once
#include "ext_support_1_types.h"

// @class 类_钩子
// @class_source 支持库/扩展支持库1/类_钩子.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1HookHandle
// 类_钩子：本头文件是易语言类模块「类_钩子」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1HookHandle = ExtSupport1Handle;

// @name 类_钩子.创建
// @description 创建 类_钩子 实例并返回其句柄；不再使用时用“类_钩子.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1HookHandle ExtSupport1HookCreate();

// @name 类_钩子.释放
// @description 释放由“类_钩子.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_钩子 实例句柄，由“类_钩子.创建”返回
bool ExtSupport1HookRelease(ExtSupport1HookHandle self);

// 类模块方法: 类_钩子.安装钩子_键盘
// @class 类_钩子
// @method 安装钩子_键盘
// @name 类_钩子.安装钩子_键盘
// @description 类_钩子 的“安装钩子_键盘”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_钩子 实例句柄，由“类_钩子.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
// @param_name p2 钩子回调函数
// @param_type p2 长整数型
// @param_nullable p2 true
// @param p2 参数一[按键类型],256=按下，257=放开,258=单击,参数二[键代码]；本支持库以整数地址/句柄传递（长整数型）
// @param_name p3 是否全局
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 可空，默认为全局。注意，为假 局部时 无单击消息
std::int32_t ExtSupport1HookM01(ExtSupport1HookHandle self, std::int32_t p1, std::intptr_t p2 = 0, bool p3 = false);

// 类模块方法: 类_钩子.安装钩子_鼠标
// @class 类_钩子
// @method 安装钩子_鼠标
// @name 类_钩子.安装钩子_鼠标
// @description 类_钩子 的“安装钩子_鼠标”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_钩子 实例句柄，由“类_钩子.创建”返回
// @param_name p1 窗口句柄
// @param_type p1 整数型
// @param p1 参数“窗口句柄”
// @param_name p2 钩子回调函数
// @param_type p2 长整数型
// @param_nullable p2 true
// @param p2 参数一[键代码],1=左键 2=右键 3=中键 4=滚轮 5=侧键上 6=侧键下,参数二[按键类型] 1=按下 2=弹起 3=双击 4=滚轮往上 5=滚轮往下；本支持库以整数地址/句柄传递（长整数型）
// @param_name p3 是否全局
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 可空，默认为全局。为 假 局部时无滚轮上下消息及侧键消息
std::int32_t ExtSupport1HookM02(ExtSupport1HookHandle self, std::int32_t p1, std::intptr_t p2 = 0, bool p3 = false);

// 类模块方法: 类_钩子.卸载
// @class 类_钩子
// @method 卸载
// @name 类_钩子.卸载
// @description 类_钩子 的“卸载”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_钩子 实例句柄，由“类_钩子.创建”返回
// @param_name p1 钩子句柄
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 通过“钩子_安装xx”返回的钩子句柄
bool ExtSupport1HookM03(ExtSupport1HookHandle self, std::int32_t p1 = 0);
