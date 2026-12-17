#pragma once
#include "ext_support_1_types.h"

// @name 进程_结束
// @description 结束指定进程；pid 为 0 时结束自身。
// @return_type 逻辑型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0
bool ExtSupport1ProcessTerminate(std::int32_t pid = 0);

// @name 进程_是否存在
// @description 判断指定进程名是否存在。
// @return_type 逻辑型
// @param_name name 待检测进程名
// @param_type name 文本型
// @param name 欲检测的进程名
// @param_name case_sensitive 是否区分大小写
// @param_type case_sensitive 逻辑型
// @param case_sensitive 是否区分大小写，默认为假
bool ExtSupport1ProcessExists(const std::string &name, bool case_sensitive = false);

// @name 进程_名取ID
// @description 通过进程名取进程 ID；失败返回 0。
// @return_type 整数型
// @param_name name 进程名
// @param_type name 文本型
// @param name 进程名
// @param_name case_sensitive 是否区分大小写
// @param_type case_sensitive 逻辑型
// @param case_sensitive 是否区分大小写，默认为假
std::int32_t ExtSupport1ProcessIdByName(const std::string &name, bool case_sensitive = false);

// @name 进程_ID取进程名
// @description 通过进程 ID 取可执行文件名；失败返回空文本。
// @return_type 文本型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
std::string ExtSupport1ProcessNameById(std::int32_t pid);

// @name 进程_取路径
// @description 通过进程 ID 取完整可执行文件路径；失败返回空文本。
// @return_type 文本型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
std::string ExtSupport1ProcessPath(std::int32_t pid = 0);

// @name 进程_取自进程ID
// @description 返回当前进程 ID。
// @return_type 整数型
std::int32_t ExtSupport1ProcessCurrentId();

// @name 进程_取父ID
// @description 根据进程 ID 或名称取父进程 ID；失败返回 -1。
// @return_type 整数型
// @param_name id_or_name 进程 ID 或名称
// @param_type id_or_name 文本型
// @param id_or_name 进程 PID 或进程名称
std::int32_t ExtSupport1ProcessParentId(const std::string &id_or_name);

// @name 进程_枚举
// @description 枚举当前系统进程名和进程 ID，返回进程数量。
// @return_type 整数型
// @param_name names 进程名数组
// @param_type names 文本型数组
// @param names 进程名数组
// @param_name ids 进程 ID 数组
// @param_type ids 整数型数组
// @param ids 进程 ID 数组
std::int32_t ExtSupport1ProcessEnum(std::vector<std::string> &names,
                               std::vector<std::int32_t> &ids);

// @name 进程_取优先级
// @description 返回 0 最高、1 高于标准、2 实时、3 标准、4 低于标准、5 低、-1 无权限。
// @return_type 整数型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
std::int32_t ExtSupport1ProcessPriority(std::int32_t pid = 0);

// @name 进程_取线程数
// @description 通过进程 ID 或进程名取线程数；失败返回 -1。
// @return_type 整数型
// @param_name id_or_name 进程 ID 或名称
// @param_type id_or_name 文本型
// @param id_or_name 进程 ID 或名称
std::int32_t ExtSupport1ProcessThreadCount(const std::string &id_or_name);

// @name 进程_取内存占用
// @description 返回进程工作集大小（字节）；失败返回 0。
// @return_type 长整数型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
std::int64_t ExtSupport1ProcessMemoryUsage(std::int32_t pid);

// @name 进程_打开
// @description 通过窗口句柄或进程 ID 打开进程，成功返回进程句柄。
// @return_type 长整数型
// @param_name handle_or_pid 窗口句柄或进程 ID
// @param_type handle_or_pid 长整数型
// @param handle_or_pid 窗口句柄或进程 ID
std::intptr_t ExtSupport1ProcessOpen(std::intptr_t handle_or_pid);

// @name 进程_关闭
// @description 关闭进程或线程句柄。
// @return_type 逻辑型
// @param_name handle 进程句柄或线程句柄
// @param_type handle 长整数型
// @param handle 进程句柄或线程句柄
bool ExtSupport1ProcessClose(std::intptr_t handle);

// @name 进程_取进程启动时间
// @description 返回进程启动时间，格式为 YYYYMMDDHHMMSS。
// @return_type 文本型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
std::string ExtSupport1ProcessStartTime(std::int32_t pid = 0);

// @name 进程_提升权限到Debug
// @description 将指定进程提升到调试级权限。
// @return_type 逻辑型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
bool ExtSupport1ProcessElevateDebug(std::int32_t pid = 0);

// @name 进程_是否为64位
// @description 判断指定进程是否为 64 位进程。
// @return_type 逻辑型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
bool ExtSupport1ProcessIs64Bit(std::int32_t pid);

// @name 进程_取句柄数
// @description 返回进程打开的句柄数量；失败返回 -1。
// @return_type 整数型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
std::int32_t ExtSupport1ProcessHandleCount(std::int32_t pid = 0);

// @name 进程_取远程会话ID
// @description 返回进程关联的远程桌面服务会话 ID；失败返回 -1。
// @return_type 整数型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
std::int32_t ExtSupport1ProcessSessionId(std::int32_t pid);

// @name 进程_取用户名
// @description 返回进程所属账户名，格式为 域\用户名。
// @return_type 文本型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
std::string ExtSupport1ProcessUserName(std::int32_t pid);

// @name 进程_暂停
// @description 暂停或恢复指定进程的所有线程。
// @return_type
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 欲暂停进程的进程 ID
// @param_name state 是否暂停
// @param_type state 逻辑型
// @param state 真为暂停，假为恢复，默认为假
void ExtSupport1ProcessPause(std::int32_t pid, bool state = false);

// @name 进程_取路径W
// @description 返回进程可执行文件路径的 UTF-16LE 字节集。
// @return_type 字节集
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID，默认为 0（自身）
std::vector<std::uint8_t> ExtSupport1ProcessPathWide(std::int32_t pid = 0);

// @name 进程_取命令行
// @description 返回指定进程的完整命令行；失败返回空文本。
// @return_type 文本型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
std::string ExtSupport1ProcessCommandLine(std::int32_t pid);

// @name 进程_取子进程ID
// @description 取指定父进程下同名子进程的 ID；失败返回 0。
// @return_type 整数型
// @param_name pid 父进程 ID
// @param_type pid 整数型
// @param pid 父进程 ID
// @param_name name 子进程名
// @param_type name 文本型
// @param name 子进程名
std::int32_t ExtSupport1ProcessChildId(std::int32_t pid, const std::string &name);

// @name 进程_ID是否有效
// @description 判断进程 ID 是否对应一个正在运行的进程。
// @return_type 逻辑型
// @param_name pid 进程 ID
// @param_type pid 整数型
// @param pid 进程 ID
bool ExtSupport1ProcessIdValid(std::int32_t pid);
