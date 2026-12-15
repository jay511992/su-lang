#pragma once
#include "ext_support_1_types.h"

// @class 类_FTP
// @class_source 支持库/扩展支持库1/类_FTP.txt（文件头 .类 声明，易语言类模块）
// @class_handle ExtSupport1FtpHandle
// 类_FTP：本头文件是易语言类模块「类_FTP」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using ExtSupport1FtpHandle = ExtSupport1Handle;

// @name 类_FTP.创建
// @description 创建 类_FTP 实例并返回其句柄；不再使用时用“类_FTP.释放”回收。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 长整数型
// @return_name 对象
ExtSupport1FtpHandle ExtSupport1FtpCreate();

// @name 类_FTP.释放
// @description 释放由“类_FTP.创建”返回的实例句柄。
// @remark 声明文件以易语言类变量承载实例，句柄是本支持库显式化实例所需的补充命令。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
bool ExtSupport1FtpRelease(ExtSupport1FtpHandle self);

// 类模块方法: 类_FTP.断开FTP服务器
// @class 类_FTP
// @method 断开FTP服务器
// @name 类_FTP.断开FTP服务器
// @description 类_FTP 的“断开FTP服务器”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
bool ExtSupport1FtpM01(ExtSupport1FtpHandle self);

// 类模块方法: 类_FTP.进度下载
// @class 类_FTP
// @method 进度下载
// @name 类_FTP.进度下载
// @description 类_FTP 的“进度下载”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 网络文件
// @param_type p1 文本型
// @param p1 参数“网络文件”
// @param_name p2 本地文件
// @param_type p2 文本型
// @param p2 参数“本地文件”
// @param_name p3 下载回调
// @param_type p3 长整数型
// @param_nullable p3 true
// @param p3 3个参数；1＝已下载，长整数型指针。2=速度，整数型。3＝百分比，整数型。；本支持库以整数地址/句柄传递（长整数型）
bool ExtSupport1FtpM02(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, std::intptr_t p3 = 0);

// 类模块方法: 类_FTP.连接FTP服务器
// @class 类_FTP
// @method 连接FTP服务器
// @name 类_FTP.连接FTP服务器
// @description 类_FTP 的“连接FTP服务器”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP服务器地址
// @param_type p1 文本型
// @param p1 参数“FTP服务器地址”
// @param_name p2 用户名
// @param_type p2 文本型
// @param_nullable p2 true
// @param p2 参数“用户名”
// @param_name p3 密码
// @param_type p3 文本型
// @param_nullable p3 true
// @param p3 参数“密码”
// @param_name p4 端口号
// @param_type p4 整数型
// @param_nullable p4 true
// @param p4 参数“端口号”
// @param_name p5 是否被动模式
// @param_type p5 逻辑型
// @param_nullable p5 true
// @param p5 参数“是否被动模式”
bool ExtSupport1FtpM03(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2 = "", const std::string & p3 = "", std::int32_t p4 = 0, bool p5 = false);

// 类模块方法: 类_FTP.目录创建
// @class 类_FTP
// @method 目录创建
// @name 类_FTP.目录创建
// @description 类_FTP 的“目录创建”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲创建的目录名
// @param_type p1 文本型
// @param p1 欲创建的目录名；
bool ExtSupport1FtpM04(ExtSupport1FtpHandle self, const std::string & p1);

// 类模块方法: 类_FTP.目录列表
// @class 类_FTP
// @method 目录列表
// @name 类_FTP.目录列表
// @description 类_FTP 的“目录列表”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲列出的文件类型
// @param_type p1 文本型
// @param_nullable p1 true
// @param p1 可空；留空取所有文件；或是指定文件类型，如："*.txt"；
// @param_name p2 欲列出的文件属性
// @param_type p2 整数型
// @param_nullable p2 true
// @param p2 欲列出的文件属性:1、#只读文件； 2、#隐藏文件； 4、#系统文件； 16、#子目录； 32、#存档文件。通过将这些常量值加起来可以一次设置多个文件属性。如果省略本参数，默认为搜寻所有文件。
// @param_name p3 存放文件名的数组
// @param_type p3 文本型数组
// @param_array p3 true
// @param_by_ref p3 true
// @param_nullable p3 true
// @param p3 用于存放文件名的数组；
// @param_name p4 存放文件属性数组
// @param_type p4 整数型数组
// @param_array p4 true
// @param_by_ref p4 true
// @param_nullable p4 true
// @param p4 用于存放文件属性数组；
// @param_name p5 存放文件尺寸数组
// @param_type p5 长整数型数组
// @param_array p5 true
// @param_by_ref p5 true
// @param_nullable p5 true
// @param p5 用于存放文件尺寸数组；
// @param_name p6 存放文件时间数组
// @param_type p6 日期时间型数组
// @param_array p6 true
// @param_by_ref p6 true
// @param_nullable p6 true
// @param p6 用于存放文件时间数组；
std::int32_t ExtSupport1FtpM05(ExtSupport1FtpHandle self, const std::string & p1, std::int32_t p2, std::vector<std::string> & p3, std::vector<std::int32_t> & p4, std::vector<std::int64_t> & p5, std::vector<ExtSupport1DateTime> & p6);

// 类模块方法: 类_FTP.目录取大小
// @class 类_FTP
// @method 目录取大小
// @name 类_FTP.目录取大小
// @description 类_FTP 的“目录取大小”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP目录路径
// @param_type p1 文本型
// @param p1 参数“FTP目录路径”
std::int64_t ExtSupport1FtpM06(ExtSupport1FtpHandle self, const std::string & p1);

// 类模块方法: 类_FTP.目录取时间
// @class 类_FTP
// @method 目录取时间
// @name 类_FTP.目录取时间
// @description 类_FTP 的“目录取时间”方法。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP目录路径
// @param_type p1 文本型
// @param p1 参数“FTP目录路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
ExtSupport1DateTime ExtSupport1FtpM07(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.目录取属性
// @class 类_FTP
// @method 目录取属性
// @name 类_FTP.目录取属性
// @description 类_FTP 的“目录取属性”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP目录路径
// @param_type p1 文本型
// @param p1 参数“FTP目录路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
std::int32_t ExtSupport1FtpM08(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.目录删除
// @class 类_FTP
// @method 目录删除
// @name 类_FTP.目录删除
// @description 类_FTP 的“目录删除”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲删除的目录名
// @param_type p1 文本型
// @param p1 欲删除的目录名；
bool ExtSupport1FtpM09(ExtSupport1FtpHandle self, const std::string & p1);

// 类模块方法: 类_FTP.目录上传
// @class 类_FTP
// @method 目录上传
// @name 类_FTP.目录上传
// @description 类_FTP 的“目录上传”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲上传的本地目录
// @param_type p1 文本型
// @param p1 参数“欲上传的本地目录”
// @param_name p2 FTP目录路径
// @param_type p2 文本型
// @param p2 目录要存在。
// @param_name p3 是否使用ASCII码方式
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 参数“是否使用ASCII码方式”
bool ExtSupport1FtpM10(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3 = false);

// 类模块方法: 类_FTP.目录是否存在
// @class 类_FTP
// @method 目录是否存在
// @name 类_FTP.目录是否存在
// @description 类_FTP 的“目录是否存在”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP目录路径
// @param_type p1 文本型
// @param p1 参数“FTP目录路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
bool ExtSupport1FtpM11(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.目录下载
// @class 类_FTP
// @method 目录下载
// @name 类_FTP.目录下载
// @description 类_FTP 的“目录下载”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲下载的FTP目录
// @param_type p1 文本型
// @param p1 欲下载的FTP目录名；
// @param_name p2 本地目录
// @param_type p2 文本型
// @param p2 注意，本地目录必须存在；
// @param_name p3 是否使用ASCII码方式
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 参数“是否使用ASCII码方式”
// @param_name p4 错误信息
// @param_type p4 文本型数组
// @param_array p4 true
// @param_by_ref p4 true
// @param p4 返回下载
bool ExtSupport1FtpM12(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3, std::vector<std::string> & p4);

// 类模块方法: 类_FTP.取现行目录
// @class 类_FTP
// @method 取现行目录
// @name 类_FTP.取现行目录
// @description 类_FTP 的“取现行目录”方法。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
std::string ExtSupport1FtpM13(ExtSupport1FtpHandle self);

// 类模块方法: 类_FTP.是否已连接
// @class 类_FTP
// @method 是否已连接
// @name 类_FTP.是否已连接
// @description 类_FTP 的“是否已连接”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
bool ExtSupport1FtpM14(ExtSupport1FtpHandle self);

// 类模块方法: 类_FTP.文件更名
// @class 类_FTP
// @method 文件更名
// @name 类_FTP.文件更名
// @description 类_FTP 的“文件更名”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲改名的FTP文件名
// @param_type p1 文本型
// @param p1 欲改名的FTP文件；
// @param_name p2 新文件名称
// @param_type p2 文本型
// @param p2 新文件名称；
bool ExtSupport1FtpM15(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2);

// 类模块方法: 类_FTP.文件取大小
// @class 类_FTP
// @method 文件取大小
// @name 类_FTP.文件取大小
// @description 类_FTP 的“文件取大小”方法。
// @return_type 长整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP文件路径
// @param_type p1 文本型
// @param p1 参数“FTP文件路径”
std::int64_t ExtSupport1FtpM16(ExtSupport1FtpHandle self, const std::string & p1);

// 类模块方法: 类_FTP.文件取时间
// @class 类_FTP
// @method 文件取时间
// @name 类_FTP.文件取时间
// @description 类_FTP 的“文件取时间”方法。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP文件路径
// @param_type p1 文本型
// @param p1 参数“FTP文件路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
ExtSupport1DateTime ExtSupport1FtpM17(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.文件取属性
// @class 类_FTP
// @method 文件取属性
// @name 类_FTP.文件取属性
// @description 类_FTP 的“文件取属性”方法。
// @return_type 整数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP文件路径
// @param_type p1 文本型
// @param p1 参数“FTP文件路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
std::int32_t ExtSupport1FtpM18(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.文件删除
// @class 类_FTP
// @method 文件删除
// @name 类_FTP.文件删除
// @description 类_FTP 的“文件删除”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲删除的FTP文件名
// @param_type p1 文本型
// @param p1 欲删除的FTP文件名；
bool ExtSupport1FtpM19(ExtSupport1FtpHandle self, const std::string & p1);

// 类模块方法: 类_FTP.文件上传
// @class 类_FTP
// @method 文件上传
// @name 类_FTP.文件上传
// @description 类_FTP 的“文件上传”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲上传的本地文件
// @param_type p1 文本型
// @param p1 如：C:\012.txt
// @param_name p2 FTP文件路径
// @param_type p2 文本型
// @param p2 如：/www/012.txt 请注意/，别用成\了。
// @param_name p3 文件上传方式
// @param_type p3 整数型
// @param_nullable p3 true
// @param p3 可空。默认为2 1=ASCII方式 2=二进制方式
bool ExtSupport1FtpM20(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, std::int32_t p3 = 0);

// 类模块方法: 类_FTP.文件是否存在
// @class 类_FTP
// @method 文件是否存在
// @name 类_FTP.文件是否存在
// @description 类_FTP 的“文件是否存在”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP文件路径
// @param_type p1 文本型
// @param p1 参数“FTP文件路径”
// @param_name p2 区分大小写
// @param_type p2 逻辑型
// @param_nullable p2 true
// @param p2 默认为假！不区分大小写。
bool ExtSupport1FtpM21(ExtSupport1FtpHandle self, const std::string & p1, bool p2 = false);

// 类模块方法: 类_FTP.文件下载
// @class 类_FTP
// @method 文件下载
// @name 类_FTP.文件下载
// @description 类_FTP 的“文件下载”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 欲下载的FTP文件
// @param_type p1 文本型
// @param p1 ‘/1.txt 注意这里需要使用/
// @param_name p2 本地文件名_绝对路径
// @param_type p2 文本型
// @param p2 要保存到本地的路径，带文件名
// @param_name p3 是否使用ASCII码方式
// @param_type p3 逻辑型
// @param_nullable p3 true
// @param p3 参数“是否使用ASCII码方式”
bool ExtSupport1FtpM22(ExtSupport1FtpHandle self, const std::string & p1, const std::string & p2, bool p3 = false);

// 类模块方法: 类_FTP.置现行目录
// @class 类_FTP
// @method 置现行目录
// @name 类_FTP.置现行目录
// @description 类_FTP 的“置现行目录”方法。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 类_FTP 实例句柄，由“类_FTP.创建”返回
// @param_name p1 FTP目录路径
// @param_type p1 文本型
// @param p1 FTP目录路径；
bool ExtSupport1FtpM23(ExtSupport1FtpHandle self, const std::string & p1);
