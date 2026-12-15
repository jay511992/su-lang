#pragma once
#include "ext_support_1_types.h"

// @class ADSL拨号类
// @class_source 支持库/扩展支持库1/ADSL拨号类.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1AdslHandle
// ADSL拨号类：本头文件是易语言类模块「ADSL拨号类」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1AdslHandle = ExtSupport1Handle;

// @name ADSL拨号类.创建
// @description 创建 ADSL拨号类 实例并返回其句柄；不再使用时用“ADSL拨号类.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1AdslHandle ExtSupport1AdslCreate();

// @name ADSL拨号类.释放
// @description 释放由“ADSL拨号类.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
bool ExtSupport1AdslRelease(ExtSupport1AdslHandle self);

// 类模块方法: ADSL拨号类._取本机IP
// @class ADSL拨号类
// @method _取本机IP
// @name ADSL拨号类._取本机IP
// @description ADSL拨号类 的“_取本机IP”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 IP数组
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 用于装载IP的文本数组
std::int32_t ExtSupport1AdslM01(ExtSupport1AdslHandle self, std::vector<std::string> & p1);

// 类模块方法: ADSL拨号类.拨号
// @class ADSL拨号类
// @method 拨号
// @name ADSL拨号类.拨号
// @description ADSL拨号类 的“拨号”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 已建立的拨号连接的名称,一般为 宽带连接
// @param_name p2 用户名
// @param_type p2 文本型
// @param p2 用于拨号的用户名
// @param_name p3 密码
// @param_type p3 文本型
// @param p3 用于拨号的密码
std::int32_t ExtSupport1AdslM02(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3);

// 类模块方法: ADSL拨号类.拨号_cmd
// @class ADSL拨号类
// @method 拨号_cmd
// @name ADSL拨号类.拨号_cmd
// @description ADSL拨号类 的“拨号_cmd”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 宽带名称
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 可空。默认为“宽带连接”
// @param_name p2 用户名称
// @param_type p2 文本型
// @param p2 参数“用户名称”
// @param_name p3 用户密码
// @param_type p3 文本型
// @param p3 参数“用户密码”
void ExtSupport1AdslM03(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3);

// 类模块方法: ADSL拨号类.创建新拨号连接
// @class ADSL拨号类
// @method 创建新拨号连接
// @name ADSL拨号类.创建新拨号连接
// @description ADSL拨号类 的“创建新拨号连接”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 拨号连接的名称,可自定义,如"我的ADSL连接"
// @param_name p2 用户名
// @param_type p2 文本型
// @param_nullable p2 true
// @param p2 用于拨号的用户名
// @param_name p3 密码
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 用于拨号的密码
// @param_name p4 拨号类型
// @param_type p4 整数型
// @param_nullable p4 true
// @param p4 可空,默认为1 1=PPPoE虚拟拨号 2=电话拨号
bool ExtSupport1AdslM04(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2 = "", const std::string & p3 = "", std::int32_t p4 = 0);

// 类模块方法: ADSL拨号类.断开
// @class ADSL拨号类
// @method 断开
// @name ADSL拨号类.断开
// @description ADSL拨号类 的“断开”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
bool ExtSupport1AdslM05(ExtSupport1AdslHandle self);

// 类模块方法: ADSL拨号类.断开_cmd
// @class ADSL拨号类
// @method 断开_cmd
// @name ADSL拨号类.断开_cmd
// @description ADSL拨号类 的“断开_cmd”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 可空,默认为“宽带连接”。已建立的拨号连接的名称
bool ExtSupport1AdslM06(ExtSupport1AdslHandle self, const std::string & p1 = "");

// 类模块方法: ADSL拨号类.断开所有连接
// @class ADSL拨号类
// @method 断开所有连接
// @name ADSL拨号类.断开所有连接
// @description ADSL拨号类 的“断开所有连接”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
void ExtSupport1AdslM07(ExtSupport1AdslHandle self);

// 类模块方法: ADSL拨号类.连接是否存在
// @class ADSL拨号类
// @method 连接是否存在
// @name ADSL拨号类.连接是否存在
// @description ADSL拨号类 的“连接是否存在”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 欲判断的连接名称
bool ExtSupport1AdslM08(ExtSupport1AdslHandle self, const std::string & p1);

// 类模块方法: ADSL拨号类.取宽带用户名密码
// @class ADSL拨号类
// @method 取宽带用户名密码
// @name ADSL拨号类.取宽带用户名密码
// @description ADSL拨号类 的“取宽带用户名密码”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 请提供一个文本变量,用于存放 连接名称
// @param_name p2 宽带用户名
// @param_type p2 文本型
// @param_nullable p2 true
// @param p2 请提供一个文本变量,用于存放 宽带用户名
// @param_name p3 宽带密码
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 请提供一个文本变量,用于存放 宽带密码
bool ExtSupport1AdslM09(ExtSupport1AdslHandle self, const std::string & p1 = "", const std::string & p2 = "", const std::string & p3 = "");

// 类模块方法: ADSL拨号类.取连接名称
// @class ADSL拨号类
// @method 取连接名称
// @name ADSL拨号类.取连接名称
// @description ADSL拨号类 的“取连接名称”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接索引
// @param_type p1 整数型
// @param p1 欲取名称的连接索引 索引从1开始 最大到10
// @param_name p2 所有名称数组
// @param_type p2 文本型数组
// @param_array p2 true
// @param_by_ref p2 true
// @param_nullable p2 true
// @param p2 存放所有连接名称的文本数组
std::string ExtSupport1AdslM10(ExtSupport1AdslHandle self, std::int32_t p1, std::vector<std::string> & p2);

// 类模块方法: ADSL拨号类.取连接数量
// @class ADSL拨号类
// @method 取连接数量
// @name ADSL拨号类.取连接数量
// @description ADSL拨号类 的“取连接数量”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
std::int32_t ExtSupport1AdslM11(ExtSupport1AdslHandle self);

// 类模块方法: ADSL拨号类.取连接状态
// @class ADSL拨号类
// @method 取连接状态
// @name ADSL拨号类.取连接状态
// @description ADSL拨号类 的“取连接状态”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 欲判断的连接名称
bool ExtSupport1AdslM12(ExtSupport1AdslHandle self, const std::string & p1);

// 类模块方法: ADSL拨号类.取外网IP
// @class ADSL拨号类
// @method 取外网IP
// @name ADSL拨号类.取外网IP
// @description ADSL拨号类 的“取外网IP”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
std::string ExtSupport1AdslM13(ExtSupport1AdslHandle self);

// 类模块方法: ADSL拨号类.删除拨号连接
// @class ADSL拨号类
// @method 删除拨号连接
// @name ADSL拨号类.删除拨号连接
// @description ADSL拨号类 的“删除拨号连接”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 参数“连接名称”
void ExtSupport1AdslM14(ExtSupport1AdslHandle self, const std::string & p1);

// 类模块方法: ADSL拨号类.设置拨号连接
// @class ADSL拨号类
// @method 设置拨号连接
// @name ADSL拨号类.设置拨号连接
// @description ADSL拨号类 的“设置拨号连接”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param p1 已建立的拨号连接的名称
// @param_name p2 用户名
// @param_type p2 文本型
// @param p2 用于拨号的用户名,留空将不写入连接中
// @param_name p3 密码
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 用于拨号的密码
bool ExtSupport1AdslM15(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3 = "");

// 类模块方法: ADSL拨号类.重拨
// @class ADSL拨号类
// @method 重拨
// @name ADSL拨号类.重拨
// @description ADSL拨号类 的“重拨”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 连接名称
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 可空,默认为 宽带连接 已建立的拨号连接的名称
// @param_name p2 用户名
// @param_type p2 文本型
// @param p2 用于拨号的用户名
// @param_name p3 密码
// @param_type p3 文本型
// @param p3 用于拨号的密码
std::string ExtSupport1AdslM16(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3);

// 类模块方法: ADSL拨号类.重拨_cmd
// @class ADSL拨号类
// @method 重拨_cmd
// @name ADSL拨号类.重拨_cmd
// @description ADSL拨号类 的“重拨_cmd”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self ADSL拨号类 实例句柄，由“ADSL拨号类.创建”返回
// @param_name p1 宽带名称
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 可空。默认为“宽带连接”
// @param_name p2 用户名称
// @param_type p2 文本型
// @param p2 参数“用户名称”
// @param_name p3 用户密码
// @param_type p3 文本型
// @param p3 参数“用户密码”
void ExtSupport1AdslM17(ExtSupport1AdslHandle self, const std::string & p1, const std::string & p2, const std::string & p3);
