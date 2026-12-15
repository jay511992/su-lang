#pragma once
#include "ext_support_1_types.h"

// @class 类_POST数据类
// @class_source 支持库/扩展支持库1/类_POST数据类.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1PostDataHandle
// 类_POST数据类：本头文件是易语言类模块「类_POST数据类」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1PostDataHandle = ExtSupport1Handle;

// @name 类_POST数据类.创建
// @description 创建 类_POST数据类 实例并返回其句柄；不再使用时用“类_POST数据类.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1PostDataHandle ExtSupport1PostDataCreate();

// @name 类_POST数据类.释放
// @description 释放由“类_POST数据类.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
bool ExtSupport1PostDataRelease(ExtSupport1PostDataHandle self);

// 类模块方法: 类_POST数据类.获取JSON文本
// @class 类_POST数据类
// @method 获取JSON文本
// @name 类_POST数据类.获取JSON文本
// @description 类_POST数据类 的“获取JSON文本”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
std::string ExtSupport1PostDataM01(ExtSupport1PostDataHandle self);

// 类模块方法: 类_POST数据类.获取Key数组
// @class 类_POST数据类
// @method 获取Key数组
// @name 类_POST数据类.获取Key数组
// @description 类_POST数据类 的“获取Key数组”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 arr
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 参数“arr”
void ExtSupport1PostDataM02(ExtSupport1PostDataHandle self, std::vector<std::string> & p1);

// 类模块方法: 类_POST数据类.获取Post数据
// @class 类_POST数据类
// @method 获取Post数据
// @name 类_POST数据类.获取Post数据
// @description 类_POST数据类 的“获取Post数据”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 是否URL编码
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 默认为假=不编码，真=URL编码
std::string ExtSupport1PostDataM03(ExtSupport1PostDataHandle self, bool p1 = false);

// 类模块方法: 类_POST数据类.获取Value数组
// @class 类_POST数据类
// @method 获取Value数组
// @name 类_POST数据类.获取Value数组
// @description 类_POST数据类 的“获取Value数组”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 arr
// @param_type p1 文本型数组
// @param_array p1 true
// @param_by_ref p1 true
// @param p1 参数“arr”
void ExtSupport1PostDataM04(ExtSupport1PostDataHandle self, std::vector<std::string> & p1);

// 类模块方法: 类_POST数据类.获取协议头数据
// @class 类_POST数据类
// @method 获取协议头数据
// @name 类_POST数据类.获取协议头数据
// @description 类_POST数据类 的“获取协议头数据”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 是否URL编码
// @param_type p1 逻辑型
// @param_nullable p1 true
// @param p1 默认为假=不编码，真=URL编码
std::string ExtSupport1PostDataM05(ExtSupport1PostDataHandle self, bool p1 = false);

// 类模块方法: 类_POST数据类.清空
// @class 类_POST数据类
// @method 清空
// @name 类_POST数据类.清空
// @description 类_POST数据类 的“清空”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
void ExtSupport1PostDataM06(ExtSupport1PostDataHandle self);

// 类模块方法: 类_POST数据类.取值
// @class 类_POST数据类
// @method 取值
// @name 类_POST数据类.取值
// @description 类_POST数据类 的“取值”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 key
// @param_type p1 文本型
// @param p1 参数“key”
std::string ExtSupport1PostDataM07(ExtSupport1PostDataHandle self, const std::string & p1);

// 类模块方法: 类_POST数据类.删除
// @class 类_POST数据类
// @method 删除
// @name 类_POST数据类.删除
// @description 类_POST数据类 的“删除”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 key
// @param_type p1 文本型
// @param p1 参数“key”
void ExtSupport1PostDataM08(ExtSupport1PostDataHandle self, const std::string & p1);

// 类模块方法: 类_POST数据类.添加
// @class 类_POST数据类
// @method 添加
// @name 类_POST数据类.添加
// @description 类_POST数据类 的“添加”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 key
// @param_type p1 文本型
// @param p1 参数“key”
// @param_name p2 value
// @param_type p2 文本型
// @param p2 当前值会进行utf-8的编码
// @param_name p3 转码
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 可空，是否对[值]进行进行utf-8编码，默认为 假=不转码，真=转码
void ExtSupport1PostDataM09(ExtSupport1PostDataHandle self, const std::string & p1, const std::string & p2, bool p3 = false);

// 类模块方法: 类_POST数据类.添加_批量
// @class 类_POST数据类
// @method 添加_批量
// @name 类_POST数据类.添加_批量
// @description 类_POST数据类 的“添加_批量”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 文本
// @param_type p1 文本型
// @param p1 如：a=123&b=456
// @param_name p2 转码
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 可空，是否对[值]进行进行utf-8编码，默认为 假=不转码，真=转码
void ExtSupport1PostDataM10(ExtSupport1PostDataHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_POST数据类.置值
// @class 类_POST数据类
// @method 置值
// @name 类_POST数据类.置值
// @description 类_POST数据类 的“置值”方法。
// @return_type 无返回值
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_POST数据类 实例句柄，由“类_POST数据类.创建”返回
// @param_name p1 key
// @param_type p1 文本型
// @param p1 参数“key”
// @param_name p2 value
// @param_type p2 文本型
// @param p2 参数“value”
void ExtSupport1PostDataM11(ExtSupport1PostDataHandle self, const std::string & p1, const std::string & p2);
