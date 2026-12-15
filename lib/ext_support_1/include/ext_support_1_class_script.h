#pragma once
#include "ext_support_1_types.h"

// @class 类_脚本组件
// @class_source 支持库/扩展支持库1/类_脚本组件.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1ScriptHandle
// 类_脚本组件：本头文件是易语言类模块「类_脚本组件」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1ScriptHandle = ExtSupport1Handle;

// @name 类_脚本组件.创建
// @description 创建 类_脚本组件 实例并返回其句柄；不再使用时用“类_脚本组件.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1ScriptHandle ExtSupport1ScriptCreate();

// @name 类_脚本组件.释放
// @description 释放由“类_脚本组件.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
bool ExtSupport1ScriptRelease(ExtSupport1ScriptHandle self);

// 类模块方法: 类_脚本组件.计算表达式
// @class 类_脚本组件
// @method 计算表达式
// @name 类_脚本组件.计算表达式
// @description 类_脚本组件 的“计算表达式”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
// @param_name p1 表达式
// @param_type p1 文本型
// @param p1 参数“表达式”
std::string ExtSupport1ScriptM01(ExtSupport1ScriptHandle self, const std::string & p1);

// 类模块方法: 类_脚本组件.清除
// @class 类_脚本组件
// @method 清除
// @name 类_脚本组件.清除
// @description 类_脚本组件 的“清除”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
void ExtSupport1ScriptM02(ExtSupport1ScriptHandle self);

// 类模块方法: 类_脚本组件.取错误
// @class 类_脚本组件
// @method 取错误
// @name 类_脚本组件.取错误
// @description 类_脚本组件 的“取错误”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
std::string ExtSupport1ScriptM03(ExtSupport1ScriptHandle self);

// 类模块方法: 类_脚本组件.取脚本对象
// @class 类_脚本组件
// @method 取脚本对象
// @name 类_脚本组件.取脚本对象
// @description 类_脚本组件 的“取脚本对象”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
std::intptr_t ExtSupport1ScriptM04(ExtSupport1ScriptHandle self);

// 类模块方法: 类_脚本组件.属性_超时
// @class 类_脚本组件
// @method 属性_超时
// @name 类_脚本组件.属性_超时
// @description 类_脚本组件 的“属性_超时”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
// @param_name p1 新超时属性值
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 默认为-1，执行无超时
std::int32_t ExtSupport1ScriptM05(ExtSupport1ScriptHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_脚本组件.属性_语言
// @class 类_脚本组件
// @method 属性_语言
// @name 类_脚本组件.属性_语言
// @description 类_脚本组件 的“属性_语言”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
// @param_name p1 新语言属性
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 默认为为 JScript 0. JScript 1. VBScript
std::string ExtSupport1ScriptM06(ExtSupport1ScriptHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_脚本组件.运行
// @class 类_脚本组件
// @method 运行
// @name 类_脚本组件.运行
// @description 类_脚本组件 的“运行”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
// @param_name p1 过程或函数名
// @param_type p1 文本型
// @param p1 参数“过程或函数名”
// @param_name p2 参数1
// @param_type p2 文本型
// @param_nullable p2 true
// @param p2 参数“参数1”
// @param_name p3 参数2
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 参数“参数2”
// @param_name p4 参数3
// @param_type p4 文本型
// @param_nullable p4 true
// @param p4 参数“参数3”
// @param_name p5 参数4
// @param_type p5 文本型
// @param_nullable p5 true
// @param p5 参数“参数4”
// @param_name p6 参数5
// @param_type p6 文本型
// @param_nullable p6 true
// @param p6 参数“参数5”
// @param_name p7 参数6
// @param_type p7 文本型
// @param_nullable p7 true
// @param p7 参数“参数6”
std::string ExtSupport1ScriptM07(ExtSupport1ScriptHandle self, const std::string & p1, const std::string & p2 = "", const std::string & p3 = "", const std::string & p4 = "", const std::string & p5 = "", const std::string & p6 = "", const std::string & p7 = "");

// 类模块方法: 类_脚本组件.执行
// @class 类_脚本组件
// @method 执行
// @name 类_脚本组件.执行
// @description 类_脚本组件 的“执行”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_脚本组件 实例句柄，由“类_脚本组件.创建”返回
// @param_name p1 脚本代码
// @param_type p1 文本型
// @param p1 参数“脚本代码”
bool ExtSupport1ScriptM08(ExtSupport1ScriptHandle self, const std::string & p1);
