#pragma once
#include "ext_support_1_types.h"

// @class 类_环境存取
// @class_source 支持库/扩展支持库1/类_环境存取.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1EnvHandle
// 类_环境存取：本头文件是易语言类模块「类_环境存取」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1EnvHandle = ExtSupport1Handle;

// @name 类_环境存取.创建
// @description 创建 类_环境存取 实例并返回其句柄；不再使用时用“类_环境存取.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1EnvHandle ExtSupport1EnvCreate();

// @name 类_环境存取.释放
// @description 释放由“类_环境存取.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
bool ExtSupport1EnvRelease(ExtSupport1EnvHandle self);

// 类模块方法: 类_环境存取.读环境变量
// @class 类_环境存取
// @method 读环境变量
// @name 类_环境存取.读环境变量
// @description 类_环境存取 的“读环境变量”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 用户环境变量
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 真为当前用户环境变量，假为系统环境变量。
// @param_name p2 环境变量名称
// @param_type p2 文本型
// @param p2 参数“环境变量名称”
std::string ExtSupport1EnvM01(ExtSupport1EnvHandle self, bool p1, const std::string & p2);

// 类模块方法: 类_环境存取.枚举环境变量
// @class 类_环境存取
// @method 枚举环境变量
// @name 类_环境存取.枚举环境变量
// @description 类_环境存取 的“枚举环境变量”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 用户环境变量
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 真为当前用户环境变量，假为系统环境变量。
// @param_name p2 环境变量列表
// @param_type p2 文本型数组
// @param_array p2 true
// @param_by_ref p2 true
// @param p2 变量储存返回值。
std::int32_t ExtSupport1EnvM02(ExtSupport1EnvHandle self, bool p1, std::vector<std::string> & p2);

// 类模块方法: 类_环境存取.取CMD路径
// @class 类_环境存取
// @method 取CMD路径
// @name 类_环境存取.取CMD路径
// @description 类_环境存取 的“取CMD路径”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
std::string ExtSupport1EnvM03(ExtSupport1EnvHandle self);

// 类模块方法: 类_环境存取.取环境变量数
// @class 类_环境存取
// @method 取环境变量数
// @name 类_环境存取.取环境变量数
// @description 类_环境存取 的“取环境变量数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 用户环境变量
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 真为当前用户环境变量，假为系统环境变量。
std::int32_t ExtSupport1EnvM04(ExtSupport1EnvHandle self, bool p1 = false);

// 类模块方法: 类_环境存取.取命令行
// @class 类_环境存取
// @method 取命令行
// @name 类_环境存取.取命令行
// @description 类_环境存取 的“取命令行”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 命令行数组
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 存放被取回命令行文本的数组变量,本变量数组内被顺序填入在启动易程序时附加在其可执行文件名后面的以空格分隔的命令行文本段
std::int32_t ExtSupport1EnvM05(ExtSupport1EnvHandle self, std::vector<std::string> & p1);

// 类模块方法: 类_环境存取.取运行目录
// @class 类_环境存取
// @method 取运行目录
// @name 类_环境存取.取运行目录
// @description 类_环境存取 的“取运行目录”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
std::string ExtSupport1EnvM06(ExtSupport1EnvHandle self);

// 类模块方法: 类_环境存取.取执行文件名
// @class 类_环境存取
// @method 取执行文件名
// @name 类_环境存取.取执行文件名
// @description 类_环境存取 的“取执行文件名”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 是否带路径
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 参数“是否带路径”
std::string ExtSupport1EnvM07(ExtSupport1EnvHandle self, bool p1 = false);

// 类模块方法: 类_环境存取.删除环境变量
// @class 类_环境存取
// @method 删除环境变量
// @name 类_环境存取.删除环境变量
// @description 类_环境存取 的“删除环境变量”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 用户环境变量
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 真为当前用户环境变量，假为系统环境变量。
// @param_name p2 环境变量名称
// @param_type p2 文本型
// @param p2 参数“环境变量名称”
bool ExtSupport1EnvM08(ExtSupport1EnvHandle self, bool p1, const std::string & p2);

// 类模块方法: 类_环境存取.写环境变量
// @class 类_环境存取
// @method 写环境变量
// @name 类_环境存取.写环境变量
// @description 类_环境存取 的“写环境变量”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_环境存取 实例句柄，由“类_环境存取.创建”返回
// @param_name p1 用户环境变量
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 真为当前用户环境变量，假为系统环境变量。
// @param_name p2 环境变量名称
// @param_type p2 文本型
// @param p2 参数“环境变量名称”
// @param_name p3 欲写入内容
// @param_type p3 文本型
// @param p3 参数“欲写入内容”
bool ExtSupport1EnvM09(ExtSupport1EnvHandle self, bool p1, const std::string & p2, const std::string & p3);
