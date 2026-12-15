#pragma once
#include "ext_support_1_types.h"

// @class 类_系统服务
// @class_source 支持库/扩展支持库1/类_系统服务.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1ServiceHandle
// 类_系统服务：本头文件是易语言类模块「类_系统服务」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1ServiceHandle = ExtSupport1Handle;

// @name 类_系统服务.创建
// @description 创建 类_系统服务 实例并返回其句柄；不再使用时用“类_系统服务.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1ServiceHandle ExtSupport1ServiceCreate();

// @name 类_系统服务.释放
// @description 释放由“类_系统服务.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
bool ExtSupport1ServiceRelease(ExtSupport1ServiceHandle self);

// 类模块方法: 类_系统服务.安装服务
// @class 类_系统服务
// @method 安装服务
// @name 类_系统服务.安装服务
// @description 类_系统服务 的“安装服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 系统服务数据库中ID名称，不能为中文！
// @param_name p2 显示名称
// @param_type p2 文本型
// @param p2 参数“显示名称”
// @param_name p3 执行文件
// @param_type p3 文本型
// @param p3 文件绝对路径
// @param_name p4 服务描述
// @param_type p4 文本型
// @param_nullable p4 true
// @param p4 参数“服务描述”
// @param_name p5 允许桌面交互
// @param_type p5 逻辑型
// @param_nullable p5 true
// @param p5 可为空,默认不允许与桌面进行交互.
// @param_name p6 服务类型
// @param_type p6 整数型
// @param_nullable p6 true
// @param p6 可为空,默认即进程.1=内核驱动;2=文件系统驱动;16=进程;32=其它服务.
// @param_name p7 启动类型
// @param_type p7 整数型
// @param_nullable p7 true
// @param p7 可为空,默认即手动,参数;2=自动;3=手动;4=禁用.
// @param_name p8 依存关系
// @param_type p8 文本型
// @param_nullable p8 true
// @param p8 某些服务依赖于其它服务,系统驱动程序或加载顺序组.
// @param_name p9 登录用户
// @param_type p9 文本型
// @param_nullable p9 true
// @param p9 非本地系统,登陆用户名.
// @param_name p10 登录密码
// @param_type p10 文本型
// @param_nullable p10 true
// @param p10 参数“登录密码”
bool ExtSupport1ServiceM01(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2, const std::string & p3, const std::string & p4 = "", bool p5 = false, std::int32_t p6 = 0, std::int32_t p7 = 0, const std::string & p8 = "", const std::string & p9 = "", const std::string & p10 = "");

// 类模块方法: 类_系统服务.恢复服务
// @class 类_系统服务
// @method 恢复服务
// @name 类_系统服务.恢复服务
// @description 类_系统服务 的“恢复服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 需提供服务名称非显示名称。
bool ExtSupport1ServiceM02(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.开始服务
// @class 类_系统服务
// @method 开始服务
// @name 类_系统服务.开始服务
// @description 类_系统服务 的“开始服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 需提供系统服务数据库名非显示名称
bool ExtSupport1ServiceM03(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.枚举服务
// @class 类_系统服务
// @method 枚举服务
// @name 类_系统服务.枚举服务
// @description 类_系统服务 的“枚举服务”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务类型
// @param_type p1 整数型
// @param p1 1、正在运行服务 2、未运行的服务 3、所有的服务
// @param_name p2 服务列表
// @param_type p2 文本型数组
// @param_array p2 true
// @param_by_ref p2 true
// @param p2 储存返回值。
std::int32_t ExtSupport1ServiceM04(ExtSupport1ServiceHandle self, std::int32_t p1, std::vector<std::string> & p2);

// 类模块方法: 类_系统服务.枚举服务Ex
// @class 类_系统服务
// @method 枚举服务Ex
// @name 类_系统服务.枚举服务Ex
// @description 类_系统服务 的“枚举服务Ex”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务状态
// @param_type p1 整数型
// @param p1 1、正在运行服务 2、未运行的服务 3、所有的服务
// @param_name p2 服务列表
// @param_type p2 文本型数组
// @param_array p2 true
// @param_by_ref p2 true
// @param p2 储存返回值。
std::int32_t ExtSupport1ServiceM05(ExtSupport1ServiceHandle self, std::int32_t p1, std::vector<std::string> & p2);

// 类模块方法: 类_系统服务.取登录类型
// @class 类_系统服务
// @method 取登录类型
// @name 类_系统服务.取登录类型
// @description 如,本地系统,本地服务或网络服务.
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 参数“服务名称”
std::string ExtSupport1ServiceM06(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取服务类型
// @class 类_系统服务
// @method 取服务类型
// @name 类_系统服务.取服务类型
// @description 类_系统服务 的“取服务类型”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 参数“服务名”
std::int32_t ExtSupport1ServiceM07(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取服务描述
// @class 类_系统服务
// @method 取服务描述
// @name 类_系统服务.取服务描述
// @description 类_系统服务 的“取服务描述”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 参数“服务名”
std::string ExtSupport1ServiceM08(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取服务名称
// @class 类_系统服务
// @method 取服务名称
// @name 类_系统服务.取服务名称
// @description 类_系统服务 的“取服务名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 显示名称
// @param_type p1 文本型
// @param p1 参数“显示名称”
std::string ExtSupport1ServiceM09(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取服务数
// @class 类_系统服务
// @method 取服务数
// @name 类_系统服务.取服务数
// @description 类_系统服务 的“取服务数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务状态
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 1、正在运行服务 2、未运行的服务 3、所有的服务
std::int32_t ExtSupport1ServiceM10(ExtSupport1ServiceHandle self, std::int32_t p1 = 0);

// 类模块方法: 类_系统服务.取服务状态
// @class 类_系统服务
// @method 取服务状态
// @name 类_系统服务.取服务状态
// @description 类_系统服务 的“取服务状态”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 参数“服务名”
std::int32_t ExtSupport1ServiceM11(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取启动类型
// @class 类_系统服务
// @method 取启动类型
// @name 类_系统服务.取启动类型
// @description 类_系统服务 的“取启动类型”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 参数“服务名称”
std::int32_t ExtSupport1ServiceM12(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取文件路径
// @class 类_系统服务
// @method 取文件路径
// @name 类_系统服务.取文件路径
// @description 类_系统服务 的“取文件路径”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 参数“服务名称”
std::string ExtSupport1ServiceM13(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取显示名称
// @class 类_系统服务
// @method 取显示名称
// @name 类_系统服务.取显示名称
// @description 类_系统服务 的“取显示名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 参数“服务名”
std::string ExtSupport1ServiceM14(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.取指定服务信息
// @class 类_系统服务
// @method 取指定服务信息
// @name 类_系统服务.取指定服务信息
// @description 类_系统服务 的“取指定服务信息”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 参_服务名称
// @param_type p1 文本型
// @param p1 参数“参_服务名称”
// @param_name p2 参_服务状态
// @param_type p2 整数型
// @param p2 1、正在运行服务 2、未运行的服务 3、所有的服务
// @param_name p3 参_服务信息
// @param_type p3 文本型数组
// @param_array p3 true
// @param_by_ref p3 true
// @param p3 参数“参_服务信息”
void ExtSupport1ServiceM15(ExtSupport1ServiceHandle self, const std::string & p1, std::int32_t p2, std::vector<std::string> & p3);

// 类模块方法: 类_系统服务.是否存在
// @class 类_系统服务
// @method 是否存在
// @name 类_系统服务.是否存在
// @description 存在返回真,否则返回假.
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 需提供服务名称非显示名称。
bool ExtSupport1ServiceM16(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.停止服务
// @class 类_系统服务
// @method 停止服务
// @name 类_系统服务.停止服务
// @description 类_系统服务 的“停止服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 需提供服务名称非显示名称。
bool ExtSupport1ServiceM17(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.卸载服务
// @class 类_系统服务
// @method 卸载服务
// @name 类_系统服务.卸载服务
// @description 类_系统服务 的“卸载服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 参数“服务名称”
bool ExtSupport1ServiceM18(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.暂停服务
// @class 类_系统服务
// @method 暂停服务
// @name 类_系统服务.暂停服务
// @description 类_系统服务 的“暂停服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 需提供服务名称非显示名称。
bool ExtSupport1ServiceM19(ExtSupport1ServiceHandle self, const std::string & p1);

// 类模块方法: 类_系统服务.置服务描述
// @class 类_系统服务
// @method 置服务描述
// @name 类_系统服务.置服务描述
// @description 类_系统服务 的“置服务描述”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名
// @param_type p1 文本型
// @param p1 非显示名称。
// @param_name p2 新描述
// @param_type p2 文本型
// @param p2 参数“新描述”
bool ExtSupport1ServiceM20(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_系统服务.置启动类型
// @class 类_系统服务
// @method 置启动类型
// @name 类_系统服务.置启动类型
// @description 类_系统服务 的“置启动类型”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 提供服务名称非服务显示名称
// @param_name p2 启动类型
// @param_type p2 整数型
// @param p2 启动类型以下选项：2=自动(延迟启动);3=手动;4=禁用
bool ExtSupport1ServiceM21(ExtSupport1ServiceHandle self, const std::string & p1, std::int32_t p2);

// 类模块方法: 类_系统服务.置文件路径
// @class 类_系统服务
// @method 置文件路径
// @name 类_系统服务.置文件路径
// @description 类_系统服务 的“置文件路径”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 服务名称
// @param_type p1 文本型
// @param p1 提供服务名称非服务显示名称
// @param_name p2 文件路径
// @param_type p2 文本型
// @param p2 参数“文件路径”
bool ExtSupport1ServiceM22(ExtSupport1ServiceHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_系统服务.重启服务
// @class 类_系统服务
// @method 重启服务
// @name 类_系统服务.重启服务
// @description 类_系统服务 的“重启服务”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_系统服务 实例句柄，由“类_系统服务.创建”返回
// @param_name p1 参_服务名
// @param_type p1 文本型
// @param p1 参数“参_服务名”
bool ExtSupport1ServiceM23(ExtSupport1ServiceHandle self, const std::string & p1);
