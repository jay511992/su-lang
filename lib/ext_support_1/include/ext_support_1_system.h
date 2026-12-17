#pragma once
#include "ext_support_1_types.h"

// @name 系统_取本机名
// @description 返回本机计算机名，失败返回空文本。
// @return_type 文本型
std::string ExtSupport1SystemComputerName();

// @name 系统_取用户名
// @description 返回当前登录用户名，失败返回空文本。
// @return_type 文本型
std::string ExtSupport1SystemUserName();

// @name 系统_取本机IP
// @description 枚举已启用网卡绑定的 IPv4 地址，成功返回真。
// @return_type 逻辑型
// @param_name addresses 本地 IP 数组
// @param_type addresses 文本型数组
// @param addresses 本地 IP 数组
bool ExtSupport1SystemLocalIPs(std::vector<std::string> &addresses);

// @name 系统_取MAC地址
// @description 返回第一块已启用网卡的 MAC 地址（AA:BB:CC:DD:EE:FF）；失败返回空文本。
// @return_type 文本型
// @param_name target_ip 目标 IP
// @param_type target_ip 文本型
// @param target_ip 目标 IP，默认为本机
std::string ExtSupport1SystemMacAddress(const std::string &target_ip = "");

// @name 系统_取操作系统类别
// @description 返回 0 未知、4 NT、5 2000、6 XP、7 2003、8 Vista、9 Win7、10 Win8、11 Win8.1、12 Win10 及以上。
// @return_type 整数型
std::int32_t ExtSupport1SystemOsKind();

// @name 系统_取DOS执行结果
// @description 同步执行命令行并返回标准输出与标准错误合并文本。
// @return_type 文本型
// @param_name command 命令行文本
// @param_type command 文本型
// @param command 命令行文本
std::string ExtSupport1SystemRunDos(const std::string &command);

// @name 系统_读环境变量
// @description 展开 %NAME% 形式的环境变量；变量不存在时保留原文。
// @return_type 文本型
// @param_name name 环境变量名称
// @param_type name 文本型
// @param name 环境变量名称
std::string ExtSupport1SystemExpandEnvironment(const std::string &name);

// @name 系统_取磁盘大小信息
// @description 返回磁盘已用、剩余、总大小（MB）到输出变量。
// @return_type 逻辑型
// @param_name drive 盘符
// @param_type drive 文本型
// @param drive 盘符，如 C: 或 C: 加反斜杠
// @param_name used_mb 已用空间输出变量
// @param_type used_mb 长整数型
// @param used_mb 已用空间输出变量
// @param_name free_mb 剩余空间输出变量
// @param_type free_mb 长整数型
// @param free_mb 剩余空间输出变量
// @param_name total_mb 总大小输出变量
// @param_type total_mb 长整数型
// @param total_mb 总大小输出变量
bool ExtSupport1SystemDiskSpace(const std::string &drive, std::int64_t &used_mb,
                           std::int64_t &free_mb, std::int64_t &total_mb);

// @name 系统_取CPU名称
// @description 返回 CPU 品牌字符串；无法获取时返回空文本。
// @return_type 文本型
std::string ExtSupport1SystemCpuName();

// @name 系统_取CPU时钟频率
// @description 返回注册表中的 CPU 标称频率（MHz），失败返回 0。
// @return_type 整数型
std::int32_t ExtSupport1SystemCpuClock();

// @name 系统_取启动时间
// @description 返回系统启动至今经过的毫秒数。
// @return_type 长整数型
std::int64_t ExtSupport1SystemUptime();

// @name 系统_取磁盘类型
// @description 返回 0 未知、1 可移动、2 固定、3 网络、4 光驱、5 RAM 磁盘。
// @return_type 整数型
// @param_name drive 磁盘盘符
// @param_type drive 文本型
// @param drive 磁盘盘符，如 C:
std::int32_t ExtSupport1SystemDiskType(const std::string &drive);

// @name 系统_取磁盘驱动器卷标名称
// @description 返回磁盘卷标；失败返回空文本。
// @return_type 文本型
// @param_name drive 盘符
// @param_type drive 文本型
// @param drive 盘符，如 C: 加反斜杠
std::string ExtSupport1SystemVolumeLabel(const std::string &drive);

// @name 系统_是否64位操作系统
// @description 判断当前 Windows 是否为 64 位系统。
// @return_type 逻辑型
bool ExtSupport1SystemIs64Bit();

// @name 系统_取CPU数据宽度
// @description 返回 CPU 数据宽度（位）。
// @return_type 整数型
std::int32_t ExtSupport1SystemCpuDataWidth();

// @name 系统_取屏幕数量
// @description 返回已连接的显示器数量。
// @return_type 整数型
std::int32_t ExtSupport1SystemScreenCount();

// @name 系统_取系统DPI
// @description 返回系统 DPI 缩放比；失败返回 0。
// @return_type 整数型
std::int32_t ExtSupport1SystemDpi();

// @name 系统_取屏幕分辨率
// @description 取指定显示器的色深、宽、高和刷新率。
// @return_type
// @param_name display_index 显示器索引
// @param_type display_index 整数型
// @param display_index 显示器索引，从 0 开始
// @param_name color_depth 色深
// @param_type color_depth 整数型
// @param color_depth 存放色深的变量
// @param_name width 屏幕宽度
// @param_type width 整数型
// @param width 存放屏幕宽度的变量
// @param_name height 屏幕高度
// @param_type height 整数型
// @param height 存放屏幕高度的变量
// @param_name refresh_rate 屏幕刷新率
// @param_type refresh_rate 整数型
// @param refresh_rate 存放屏幕刷新率的变量
void ExtSupport1SystemScreenResolution(std::int32_t display_index, std::int32_t &color_depth,
                                  std::int32_t &width, std::int32_t &height,
                                  std::int32_t &refresh_rate);

// @name 系统_取系统版本
// @description 返回系统版本文本，并可输出主版本、次版本和位数等信息。
// @return_type 文本型
// @param_name major 主版本输出变量
// @param_type major 整数型
// @param major 主版本输出变量
// @param_name minor 次版本输出变量
// @param_type minor 整数型
// @param minor 次版本输出变量
// @param_name with_name 是否带版本名称
// @param_type with_name 逻辑型
// @param with_name 是否带版本名称，默认为假
// @param_name with_bits 是否带位数
// @param_type with_bits 逻辑型
// @param with_bits 是否带位数，默认为假
// @param_name with_sp 是否带 SP 版本号
// @param_type with_sp 逻辑型
// @param with_sp 是否带 SP 版本号，默认为假
// @param_name with_build 是否带内部版本号
// @param_type with_build 逻辑型
// @param with_build 是否带内部版本号，默认为假
std::string ExtSupport1SystemVersion(std::int32_t &major, std::int32_t &minor,
                                bool with_name = false, bool with_bits = false,
                                bool with_sp = false, bool with_build = false);

// @name 系统_取计算机语言
// @description 返回系统 UI 语言名称。
// @return_type 文本型
std::string ExtSupport1SystemLanguageName();

// @name 系统_取空闲时间
// @description 返回系统空闲时间（毫秒）。
// @return_type 整数型
std::int32_t ExtSupport1SystemIdleTime();

// @name 系统_取系统信息
// @description 返回系统版本、内存和处理器概要文本。
// @return_type 文本型
std::string ExtSupport1SystemInfo();
