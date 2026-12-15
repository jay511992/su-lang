#pragma once
#include "ext_support_1_types.h"

// @class 类_线程池
// @class_source 支持库/扩展支持库1/类_线程池.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1ThreadPoolHandle
// 类_线程池：本头文件是易语言类模块「类_线程池」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1ThreadPoolHandle = ExtSupport1Handle;

// @name 类_线程池.创建
// @description 创建 类_线程池 实例并返回其句柄；不再使用时用“类_线程池.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1ThreadPoolHandle ExtSupport1ThreadPoolCreate();

// @name 类_线程池.释放
// @description 释放由“类_线程池.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_线程池 实例句柄，由“类_线程池.创建”返回
bool ExtSupport1ThreadPoolRelease(ExtSupport1ThreadPoolHandle self);

// 类模块方法: 类_线程池.关闭
// @class 类_线程池
// @method 关闭
// @name 类_线程池.关闭
// @description 类_线程池 的“关闭”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_线程池 实例句柄，由“类_线程池.创建”返回
// @param_name p1 等待时间
// @param_type p1 整数型
// @param_nullable p1 true
// @param p1 可空。默认为“5000”毫秒。等待线程池销毁的时间，单位毫秒。如果为-1则无限等待。
// @param_name p2 执行函数
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 可空。成功关闭后，执行此函数。
// @param_name p3 传入参数
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 可空。第2个参数为空时，此参数无效。
bool ExtSupport1ThreadPoolM01(ExtSupport1ThreadPoolHandle self, std::int32_t p1 = 0, std::int32_t p2 = 0, std::int32_t p3 = 0);

// 类模块方法: 类_线程池.加入工作
// @class 类_线程池
// @method 加入工作
// @name 类_线程池.加入工作
// @description 类_线程池 的“加入工作”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_线程池 实例句柄，由“类_线程池.创建”返回
// @param_name p1 任务参数
// @param_type p1 整数型
// @param p1 参数“任务参数”
bool ExtSupport1ThreadPoolM02(ExtSupport1ThreadPoolHandle self, std::int32_t p1);

// 类模块方法: 类_线程池.启动
// @class 类_线程池
// @method 启动
// @name 类_线程池.启动
// @description 类_线程池 的“启动”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_线程池 实例句柄，由“类_线程池.创建”返回
// @param_name p1 线程数
// @param_type p1 整数型
// @param p1 处理客户请求的最大线程池的数目，最小为1。
// @param_name p2 处理函数
// @param_type p2 长整数型
// @param p2 处理函数，该函数必须有一个整数形的参数。；本支持库以整数地址/句柄传递（长整数型）
// @param_name p3 超时返回
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 单位为：毫秒。默认为0一直等待。
bool ExtSupport1ThreadPoolM03(ExtSupport1ThreadPoolHandle self, std::int32_t p1, std::intptr_t p2, std::int32_t p3 = 0);

// 类模块方法: 类_线程池.取状态
// @class 类_线程池
// @method 取状态
// @name 类_线程池.取状态
// @description 类_线程池 的“取状态”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_线程池 实例句柄，由“类_线程池.创建”返回
bool ExtSupport1ThreadPoolM04(ExtSupport1ThreadPoolHandle self);
