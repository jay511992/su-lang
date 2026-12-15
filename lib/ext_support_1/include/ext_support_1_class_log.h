#pragma once
#include "ext_support_1_types.h"

// @class 类_日志输出
// @class_source 支持库/扩展支持库1/类_日志输出.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1LogHandle
// 类_日志输出：本头文件是易语言类模块「类_日志输出」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1LogHandle = ExtSupport1Handle;

// @name 类_日志输出.创建
// @description 创建 类_日志输出 实例并返回其句柄；不再使用时用“类_日志输出.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1LogHandle ExtSupport1LogCreate();

// @name 类_日志输出.释放
// @description 释放由“类_日志输出.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
bool ExtSupport1LogRelease(ExtSupport1LogHandle self);

// 类模块方法: 类_日志输出.输出编辑框
// @class 类_日志输出
// @method 输出编辑框
// @name 类_日志输出.输出编辑框
// @description 类_日志输出 的“输出编辑框”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_编辑框句柄
// @param_type p1 整数型
// @param p1 参数“参_编辑框句柄”
// @param_name p2 参_内容
// @param_type p2 文本型
// @param p2 参数“参_内容”
// @param_name p3 参_级别
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 默认为【信息】，或如下级别值：0=信息，1=警告，2=错误，3=调试
// @param_name p4 参_写到文件
// @param_type p4 逻辑型
// @param_nullable p4 true
// @param p4 默认不出日志文件
void ExtSupport1LogM01(ExtSupport1LogHandle self, std::int32_t p1, const std::string & p2, std::int32_t p3 = 0, bool p4 = false);

// 类模块方法: 类_日志输出.输出调试器
// @class 类_日志输出
// @method 输出调试器
// @name 类_日志输出.输出调试器
// @description 类_日志输出 的“输出调试器”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_内容
// @param_type p1 文本型
// @param p1 参数“参_内容”
// @param_name p2 参_级别
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 默认为【信息】，或如下级别值：0=信息，1=警告，2=错误，3=调试
// @param_name p3 参_写到文件
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 默认不出日志文件
void ExtSupport1LogM02(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2 = 0, bool p3 = false);

// 类模块方法: 类_日志输出.输出控制台
// @class 类_日志输出
// @method 输出控制台
// @name 类_日志输出.输出控制台
// @description 类_日志输出 的“输出控制台”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_内容
// @param_type p1 文本型
// @param p1 参数“参_内容”
// @param_name p2 参_级别
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 默认为【信息】，或如下级别值：0=信息，1=警告，2=错误，3=调试
// @param_name p3 参_标题
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 控制台标题，默认 程序日志
// @param_name p4 参_写到文件
// @param_type p4 逻辑型
// @param_nullable p4 true
// @param p4 默认不出日志文件
bool ExtSupport1LogM03(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2 = 0, const std::string & p3 = "", bool p4 = false);

// 类模块方法: 类_日志输出.输出文件
// @class 类_日志输出
// @method 输出文件
// @name 类_日志输出.输出文件
// @description 类_日志输出 的“输出文件”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_内容
// @param_type p1 文本型
// @param p1 参数“参_内容”
// @param_name p2 参_级别
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 默认为【信息】，或如下级别值：0=信息，1=警告，2=错误，3=调试
// @param_name p3 参_信息框
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 默认不提示
bool ExtSupport1LogM04(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2 = 0, bool p3 = false);

// 类模块方法: 类_日志输出.输出易调试
// @class 类_日志输出
// @method 输出易调试
// @name 类_日志输出.输出易调试
// @description 类_日志输出 的“输出易调试”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_内容
// @param_type p1 文本型
// @param p1 参数“参_内容”
// @param_name p2 参_级别
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 默认为【信息】，或如下级别值：0=信息，1=警告，2=错误，3=调试
// @param_name p3 参_写到文件
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 默认不出日志文件
void ExtSupport1LogM05(ExtSupport1LogHandle self, const std::string & p1, std::int32_t p2 = 0, bool p3 = false);

// 类模块方法: 类_日志输出.文件路径
// @class 类_日志输出
// @method 文件路径
// @name 类_日志输出.文件路径
// @description 类_日志输出 的“文件路径”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_日志输出 实例句柄，由“类_日志输出.创建”返回
// @param_name p1 参_目录
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 默认会在程序运行目录下生成(Log+年月)格式的目录
// @param_name p2 参_文件名
// @param_type p2 文本型
// @param_nullable p2 true
// @param p2 参数“参_文件名”
std::string ExtSupport1LogM06(ExtSupport1LogHandle self, const std::string & p1 = "", const std::string & p2 = "");
