#pragma once
#include "ext_support_1_types.h"

// @class 类_内存
// @class_source 支持库/扩展支持库1/类_内存.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1MemoryHandle
// 类_内存：本头文件是易语言类模块「类_内存」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1MemoryHandle = ExtSupport1Handle;

// @name 类_内存.创建
// @description 创建 类_内存 实例并返回其句柄；不再使用时用“类_内存.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1MemoryHandle ExtSupport1MemoryCreate();

// @name 类_内存.释放
// @description 释放由“类_内存.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
bool ExtSupport1MemoryRelease(ExtSupport1MemoryHandle self);

// 类模块方法: 类_内存.读代码_整数
// @class 类_内存
// @method 读代码_整数
// @name 类_内存.读代码_整数
// @description 类_内存 的“读代码_整数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 要操作的进程ID
// @param_name p2 地址表达式
// @param_type p2 文本型
// @param p2 比如“0A1574D+1D45+547”
std::int32_t ExtSupport1MemoryM01(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2);

// 类模块方法: 类_内存.读代码_字节集
// @class 类_内存
// @method 读代码_字节集
// @name 类_内存.读代码_字节集
// @description 类_内存 的“读代码_字节集”方法。
// @return_type 字节集
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 要操作的进程ID
// @param_name p2 地址表达式
// @param_type p2 文本型
// @param p2 比如“0A1574D+1D45+547”
std::vector<std::uint8_t> ExtSupport1MemoryM02(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2);

// 类模块方法: 类_内存.读短整数
// @class 类_内存
// @method 读短整数
// @name 类_内存.读短整数
// @description 类_内存 的“读短整数”方法。
// @return_type 短整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int16_t ExtSupport1MemoryM03(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读短整数1
// @class 类_内存
// @method 读短整数1
// @name 类_内存.读短整数1
// @description 类_内存 的“读短整数1”方法。
// @return_type 短整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 进程句柄
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int16_t ExtSupport1MemoryM04(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读日期时间
// @class 类_内存
// @method 读日期时间
// @name 类_内存.读日期时间
// @description 失败将返回100年1月1日
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 地址
// @param_type p2 整数型
// @param p2 内存地址
ExtSupport1DateTime ExtSupport1MemoryM05(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读双精度小数
// @class 类_内存
// @method 读双精度小数
// @name 类_内存.读双精度小数
// @description 失败返回0
// @return_type 双精度小数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 地址
// @param_type p2 整数型
// @param p2 内存地址
double ExtSupport1MemoryM06(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读文本
// @class 类_内存
// @method 读文本
// @name 类_内存.读文本
// @description 类_内存 的“读文本”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
// @param_name p3 长度
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 默认为20 欲读取的长度字节
std::string ExtSupport1MemoryM07(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3 = 0);

// 类模块方法: 类_内存.读文本1
// @class 类_内存
// @method 读文本1
// @name 类_内存.读文本1
// @description 类_内存 的“读文本1”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 进程句柄
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
// @param_name p3 长度
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 默认为20 欲读取的长度字节
std::string ExtSupport1MemoryM08(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3 = 0);

// 类模块方法: 类_内存.读小数
// @class 类_内存
// @method 读小数
// @name 类_内存.读小数
// @description 类_内存 的“读小数”方法。
// @return_type 小数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
float ExtSupport1MemoryM09(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读长整数
// @class 类_内存
// @method 读长整数
// @name 类_内存.读长整数
// @description 类_内存 的“读长整数”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int64_t ExtSupport1MemoryM10(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读长整数1
// @class 类_内存
// @method 读长整数1
// @name 类_内存.读长整数1
// @description 类_内存 的“读长整数1”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 进程句柄
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int64_t ExtSupport1MemoryM11(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读整数
// @class 类_内存
// @method 读整数
// @name 类_内存.读整数
// @description 类_内存 的“读整数”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int32_t ExtSupport1MemoryM12(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读整数1
// @class 类_内存
// @method 读整数1
// @name 类_内存.读整数1
// @description 类_内存 的“读整数1”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 进程句柄
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::int32_t ExtSupport1MemoryM13(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读子程序指针
// @class 类_内存
// @method 读子程序指针
// @name 类_内存.读子程序指针
// @description 失败返回空指针
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 地址
// @param_type p2 整数型
// @param p2 内存地址
std::intptr_t ExtSupport1MemoryM14(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读字节
// @class 类_内存
// @method 读字节
// @name 类_内存.读字节
// @description 类_内存 的“读字节”方法。
// @return_type 字节型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 参数“进程ID”
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
std::uint8_t ExtSupport1MemoryM15(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2);

// 类模块方法: 类_内存.读字节集
// @class 类_内存
// @method 读字节集
// @name 类_内存.读字节集
// @description 类_内存 的“读字节集”方法。
// @return_type 字节集
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 长度
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 可空。留空将智能读取长度
std::vector<std::uint8_t> ExtSupport1MemoryM16(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3 = 0);

// 类模块方法: 类_内存.读字节集_64
// @class 类_内存
// @method 读字节集_64
// @name 类_内存.读字节集_64
// @description 类_内存 的“读字节集_64”方法。
// @return_type 字节集
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程 ID
// @param_type p1 整数型
// @param p1 进程PID
// @param_name p2 表达式地址
// @param_type p2 文本型
// @param p2 如：141FF33E8+170+7EC
// @param_name p3 读入长度
// @param_type p3 长整数型
// @param p3 4，一般内存地址都是4个字节为一个地址{xxx,xxx,xxx,xxx}
std::vector<std::uint8_t> ExtSupport1MemoryM17(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2, std::int64_t p3);

// 类模块方法: 类_内存.取属性
// @class 类_内存
// @method 取属性
// @name 类_内存.取属性
// @description 失败返回假;
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 目标进程句柄,用 进程_打开() 命令取得
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 要取内存属性的内存地址;
// @param_name p3 内存属性
// @param_type p3 文本型数组
// @param_array p3 true
// @param_by_ref p3 true
// @param p3 内存属性.当前属性 0=未分配,不可访问=1,2=可读,读写=4,可写与拷贝=8,可运行=16,可运行与可读=32,可运行可读写=64,可运行读写拷贝=128,guard=256,非物理内存=512
bool ExtSupport1MemoryM18(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::vector<std::string> &p3);

// 类模块方法: 类_内存.搜索
// @class 类_内存
// @method 搜索
// @name 类_内存.搜索
// @description 失败返回0)
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 搜索内容
// @param_type p2 字节集
// @param p2 欲搜索的内容 其他类型-需自行转换为字节集类型
// @param_name p3 结果数组
// @param_type p3 整数型数组
// @param_array p3 true
// @param_by_ref p3 true
// @param p3 用来保存搜索的结果
std::int32_t ExtSupport1MemoryM19(ExtSupport1MemoryHandle self, std::int32_t p1, const std::vector<std::uint8_t> & p2, std::vector<std::int32_t> & p3);

// 类模块方法: 类_内存.写代码
// @class 类_内存
// @method 写代码
// @name 类_内存.写代码
// @description 写内存字节集。[坛友：“啄啄”提供]
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 要操作的进程ID
// @param_name p2 地址表达式
// @param_type p2 文本型
// @param p2 比如“0A1574D+1D45+547=999”
bool ExtSupport1MemoryM20(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2);

// 类模块方法: 类_内存.写文本
// @class 类_内存
// @method 写文本
// @name 类_内存.写文本
// @description 失败返回假)
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 要写入的数据
// @param_type p3 文本型
// @param p3 写入数据
bool ExtSupport1MemoryM21(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, const std::string & p3);

// 类模块方法: 类_内存.写小数
// @class 类_内存
// @method 写小数
// @name 类_内存.写小数
// @description 类_内存 的“写小数”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 要写入的值
// @param_type p3 小数型
// @param p3 写入数据
bool ExtSupport1MemoryM22(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, float p3);

// 类模块方法: 类_内存.写整数
// @class 类_内存
// @method 写整数
// @name 类_内存.写整数
// @description 失败返回假)
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 要写入的值
// @param_type p3 整数型
// @param p3 写入数据
// @param_name p4 写入类型
// @param_type p4 整数型
// @param_nullable p4 true
// @param p4 默认为1 0=短整数型 1=整数型 2=长整数型
bool ExtSupport1MemoryM23(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3, std::int32_t p4 = 0);

// 类模块方法: 类_内存.写字节
// @class 类_内存
// @method 写字节
// @name 类_内存.写字节
// @description 失败返回假)
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 要写入的数据
// @param_type p3 字节型
// @param p3 写入数据
bool ExtSupport1MemoryM24(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::uint8_t p3);

// 类模块方法: 类_内存.写字节集
// @class 类_内存
// @method 写字节集
// @name 类_内存.写字节集
// @description 失败返回假)
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程ID
// @param_type p1 整数型
// @param p1 进程ID
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 内存地址
// @param_name p3 要写入的数据
// @param_type p3 字节集
// @param p3 写入数据
bool ExtSupport1MemoryM25(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, const std::vector<std::uint8_t> & p3);

// 类模块方法: 类_内存.写字节集_64
// @class 类_内存
// @method 写字节集_64
// @name 类_内存.写字节集_64
// @description 类_内存 的“写字节集_64”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程 ID
// @param_type p1 整数型
// @param p1 进程PID
// @param_name p2 表达式地址
// @param_type p2 文本型
// @param p2 如：141FF33E8+170+7EC
// @param_name p3 写入长度
// @param_type p3 长整数型
// @param p3 4，一般内存地址都是4个字节为一个地址{xxx,xxx,xxx,xxx}
// @param_name p4 写入数据
// @param_type p4 字节集
// @param p4 用法：如果写入整数型数据→到字节集(123) 文本型数据→到字节集（“123”）。
std::int32_t ExtSupport1MemoryM26(ExtSupport1MemoryHandle self, std::int32_t p1, const std::string & p2, std::int64_t p3, const std::vector<std::uint8_t> & p4);

// 类模块方法: 类_内存.置属性
// @class 类_内存
// @method 置属性
// @name 类_内存.置属性
// @description 类_内存 的“置属性”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_内存 实例句柄，由“类_内存.创建”返回
// @param_name p1 进程句柄
// @param_type p1 整数型
// @param p1 目标进程句柄,用 进程_打开() 命令取得
// @param_name p2 内存地址
// @param_type p2 整数型
// @param p2 参数“内存地址”
// @param_name p3 内存属性
// @param_type p3 整数型
// @param p3 2 = 只读; 4 = 可读写
std::int32_t ExtSupport1MemoryM27(ExtSupport1MemoryHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3);
