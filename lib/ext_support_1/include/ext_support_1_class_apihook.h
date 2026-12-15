#pragma once
#include "ext_support_1_types.h"

// @class 类_APIHOOK
// @class_source 支持库/扩展支持库1/类_APIHOOK.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1ApiHookHandle
// 类_APIHOOK：本头文件是易语言类模块「类_APIHOOK」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1ApiHookHandle = ExtSupport1Handle;

// @name 类_APIHOOK.创建
// @description 创建 类_APIHOOK 实例并返回其句柄；不再使用时用“类_APIHOOK.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1ApiHookHandle ExtSupport1ApiHookCreate();

// @name 类_APIHOOK.释放
// @description 释放由“类_APIHOOK.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
bool ExtSupport1ApiHookRelease(ExtSupport1ApiHookHandle self);

// 类模块方法: 类_APIHOOK.安装
// @class 类_APIHOOK
// @method 安装
// @name 类_APIHOOK.安装
// @description 类_APIHOOK 的“安装”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库名
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 API命令名
// @param_type p2 文本型
// @param p2 要拦截的函数名，如：FindWindowA
// @param_name p3 现子程序指针
// @param_type p3 长整数型
// @param p3 回调子程序；本支持库以整数地址/句柄传递（长整数型）
bool ExtSupport1ApiHookM01(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2, std::intptr_t p3);

// 类模块方法: 类_APIHOOK.继续
// @class 类_APIHOOK
// @method 继续
// @name 类_APIHOOK.继续
// @description 类_APIHOOK 的“继续”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 函数名
// @param_type p2 文本型
// @param p2 要继续HOOK的函数名 如：FindWindowA
bool ExtSupport1ApiHookM02(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_APIHOOK.取地址
// @class 类_APIHOOK
// @method 取地址
// @name 类_APIHOOK.取地址
// @description 类_APIHOOK 的“取地址”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 函数名
// @param_type p2 文本型
// @param p2 要取出地址的函数名 如：FindWindowA
std::int32_t ExtSupport1ApiHookM03(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_APIHOOK.是否已安装
// @class 类_APIHOOK
// @method 是否已安装
// @name 类_APIHOOK.是否已安装
// @description 类_APIHOOK 的“是否已安装”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 函数名
// @param_type p2 文本型
// @param p2 要暂停HOOK的函数名 如：FindWindowA
bool ExtSupport1ApiHookM04(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_APIHOOK.卸载
// @class 类_APIHOOK
// @method 卸载
// @name 类_APIHOOK.卸载
// @description 类_APIHOOK 的“卸载”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 函数名
// @param_type p2 文本型
// @param p2 要卸载HOOK的函数名 如：FindWindowA
bool ExtSupport1ApiHookM05(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_APIHOOK.卸载全部
// @class 类_APIHOOK
// @method 卸载全部
// @name 类_APIHOOK.卸载全部
// @description 类_APIHOOK 的“卸载全部”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
void ExtSupport1ApiHookM06(ExtSupport1ApiHookHandle self);

// 类模块方法: 类_APIHOOK.暂停
// @class 类_APIHOOK
// @method 暂停
// @name 类_APIHOOK.暂停
// @description 类_APIHOOK 的“暂停”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_APIHOOK 实例句柄，由“类_APIHOOK.创建”返回
// @param_name p1 动态链接库
// @param_type p1 文本型
// @param p1 要拦截的【函数名】所在【动态链接库】的路径，如：user32.dll
// @param_name p2 函数名
// @param_type p2 文本型
// @param p2 要暂停HOOK的函数名 如：FindWindowA
bool ExtSupport1ApiHookM07(ExtSupport1ApiHookHandle self, const std::string & p1, const std::string & p2);
