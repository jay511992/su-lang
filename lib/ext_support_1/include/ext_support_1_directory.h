#pragma once
#include "ext_support_1_types.h"

// @name 目录_创建
// @description 递归创建目录；目录已存在也返回真。
// @return_type 逻辑型
// @param_name path 目录路径
// @param_type path 文本型
// @param path 目录路径
bool ExtSupport1DirectoryCreate(const std::string &path);

// @name 目录_删除目录
// @description 递归删除目录及全部内容；成功返回真。
// @return_type 逻辑型
// @param_name path 欲删除的目录
// @param_type path 文本型
// @param path 欲删除的目录
bool ExtSupport1DirectoryDelete(const std::string &path);

// @name 目录_是否存在
// @description 判断目录是否存在。
// @return_type 逻辑型
// @param_name path 欲判断的目录名称
// @param_type path 文本型
// @param path 欲判断的目录名称
bool ExtSupport1DirectoryExists(const std::string &path);

// @name 目录_取父路径
// @description 返回文件或目录的上一级目录，末尾带反斜杠。
// @return_type 文本型
// @param_name path 文件或目录名
// @param_type path 文本型
// @param path 文件或目录名
std::string ExtSupport1DirectoryParent(const std::string &path);

// @name 目录_取运行目录
// @description 返回当前可执行文件所在目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectoryRuntime();

// @name 目录_取临时目录
// @description 返回系统临时目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectoryTemp();

// @name 目录_取当前目录
// @description 返回当前进程工作目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectoryCurrent();

// @name 目录_取桌面目录
// @description 返回当前用户桌面目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectoryDesktop();

// @name 目录_取特定目录
// @description 返回 Windows 特定目录；type 使用精易编号，csidl 非 0 时优先使用 CSIDL。
// @return_type 文本型
// @param_name type 目录类型
// @param_type type 整数型
// @param type 欲获取目录类型，默认为 3（桌面）
// @param_name csidl CSIDL 值
// @param_type csidl 整数型
// @param csidl CSIDL 值，默认为 0
std::string ExtSupport1DirectorySpecial(std::int32_t type = 3, std::int32_t csidl = 0);

// @name 目录_枚举子目录
// @description 枚举下一级子目录，返回数量；可带完整路径并排序。
// @return_type 整数型
// @param_name path 父文件夹路径
// @param_type path 文本型
// @param path 父文件夹路径
// @param_name directories 子目录数组
// @param_type directories 文本型数组
// @param directories 子目录数组
// @param_name with_path 是否带路径
// @param_type with_path 逻辑型
// @param with_path 是否带路径，默认为假
// @param_name sort 是否按字母排序
// @param_type sort 逻辑型
// @param sort 是否按字母排序，默认为假
std::int32_t ExtSupport1DirectoryEnum(const std::string &path,
                                 std::vector<std::string> &directories,
                                 bool with_path = false, bool sort = false);

// @name 目录_是否为空
// @description 目录不存在或包含条目时返回假；空目录返回真。
// @return_type 逻辑型
// @param_name path 欲判断的目录路径
// @param_type path 文本型
// @param path 欲判断的目录路径
bool ExtSupport1DirectoryIsEmpty(const std::string &path);

// @name 目录_获取完整路径名称
// @description 将相对路径解析为完整绝对路径；失败返回原文。
// @return_type 文本型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
std::string ExtSupport1DirectoryFullPath(const std::string &path);

// @name 目录_取尾部目录名或文件名
// @description 返回路径末尾的目录名或文件名，自动去掉尾部反斜杠。
// @return_type 文本型
// @param_name path 文件或目录名
// @param_type path 文本型
// @param path 文件或目录名
std::string ExtSupport1DirectoryTailName(const std::string &path);

// @name 目录_取文件数
// @description 统计目录下一级文件数量；失败返回 -1。
// @return_type 整数型
// @param_name path 目录名
// @param_type path 文本型
// @param path 目录名
std::int32_t ExtSupport1DirectoryFileCount(const std::string &path);

// @name 目录_取子目录数
// @description 统计目录下一级子目录数量；失败返回 -1。
// @return_type 整数型
// @param_name path 父文件夹路径
// @param_type path 文本型
// @param path 父文件夹路径
std::int32_t ExtSupport1DirectorySubdirectoryCount(const std::string &path);

// @name 目录_取system32目录
// @description 返回 Windows System32 目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectorySystem32();

// @name 目录_取Windows目录
// @description 返回 Windows 安装目录，末尾带反斜杠。
// @return_type 文本型
std::string ExtSupport1DirectoryWindows();

// @name 目录_取x86系统目录
// @description 返回 32 位系统目录 SysWOW64；不存在时回退 System32。
// @return_type 文本型
std::string ExtSupport1DirectorySysWow64();

// @name 目录_取当前目录W
// @description 返回当前进程工作目录的 UTF-8 字节集。
// @return_type 字节集
std::vector<std::uint8_t> ExtSupport1DirectoryCurrentWide();

// @name 目录_取运行目录W
// @description 返回当前可执行文件所在目录的 UTF-8 字节集。
// @return_type 字节集
std::vector<std::uint8_t> ExtSupport1DirectoryRuntimeWide();

// @name 目录_取特定目录EX
// @description 返回 Windows 特定目录，type 使用精易编号，默认为 3（桌面）。
// @return_type 文本型
// @param_name type 选择类型
// @param_type type 整数型
// @param type 选择类型，默认为 3
std::string ExtSupport1DirectorySpecialEx(std::int32_t type = 3);

// @name 目录_删除目录W
// @description 递归删除 UTF-8 字节集表示的目录。
// @return_type 逻辑型
// @param_name path 欲删除的目录
// @param_type path 字节集
// @param path 欲删除的目录
bool ExtSupport1DirectoryDeleteWide(const std::vector<std::uint8_t> &path);

// @name 目录_是否存在W
// @description 判断 UTF-8 字节集表示的目录是否存在。
// @return_type 逻辑型
// @param_name path 欲判断的目录名称
// @param_type path 字节集
// @param path 欲判断的目录名称
bool ExtSupport1DirectoryExistsWide(const std::vector<std::uint8_t> &path);

// @name 目录_是否为空W
// @description 判断 UTF-8 字节集表示的目录是否为空。
// @return_type 逻辑型
// @param_name path 欲判断的目录路径
// @param_type path 字节集
// @param path 欲判断的目录路径
bool ExtSupport1DirectoryIsEmptyWide(const std::vector<std::uint8_t> &path);

// @name 目录_是否有子目录
// @description 判断目录下是否存在下一级子目录。
// @return_type 逻辑型
// @param_name path 当前目录
// @param_type path 文本型
// @param path 当前目录
bool ExtSupport1DirectoryHasSubdirectory(const std::string &path);

// @name 目录_是否有子目录W
// @description 判断 UTF-8 字节集表示的目录下是否存在下一级子目录。
// @return_type 逻辑型
// @param_name path 当前目录
// @param_type path 字节集
// @param path 当前目录
bool ExtSupport1DirectoryHasSubdirectoryWide(const std::vector<std::uint8_t> &path);

// @name 目录_附加
// @description 将子路径附加到目录后，自动处理分隔符。
// @return_type 文本型
// @param_name directory 欲附加的路径
// @param_type directory 文本型
// @param directory 欲附加的路径
// @param_name child 要附加的路径
// @param_type child 文本型
// @param child 要附加的路径
std::string ExtSupport1DirectoryAppend(const std::string &directory, const std::string &child);

// @name 目录_附加W
// @description 将 UTF-8 字节集子路径附加到目录后。
// @return_type 字节集
// @param_name directory 欲附加的路径
// @param_type directory 字节集
// @param directory 欲附加的路径
// @param_name child 要附加的路径
// @param_type child 字节集
// @param child 要附加的路径
std::vector<std::uint8_t> ExtSupport1DirectoryAppendWide(const std::vector<std::uint8_t> &directory,
                                                    const std::vector<std::uint8_t> &child);

// @name 目录_取尾部目录名或文件名W
// @description 返回 UTF-8 字节集路径末尾的目录名或文件名。
// @return_type 字节集
// @param_name path 文件路径
// @param_type path 字节集
// @param path 文件路径
std::vector<std::uint8_t> ExtSupport1DirectoryTailNameWide(const std::vector<std::uint8_t> &path);

// @name 目录_处理
// @description 将路径分隔符统一为反斜杠并补齐末尾反斜杠。
// @return_type 文本型
// @param_name path 要处理的目录
// @param_type path 文本型
// @param path 要处理的目录
std::string ExtSupport1DirectoryProcess(const std::string &path);

// @name 目录_获取完整路径名称W
// @description 将 UTF-8 字节集相对路径解析为完整路径。
// @return_type 字节集
// @param_name path 文件名
// @param_type path 字节集
// @param path 文件名
std::vector<std::uint8_t> ExtSupport1DirectoryFullPathWide(const std::vector<std::uint8_t> &path);

// @name 目录_设置系统属性
// @description 为目录添加系统属性。
// @return_type 逻辑型
// @param_name path 目录名
// @param_type path 文本型
// @param path 目录名
bool ExtSupport1DirectorySetSystem(const std::string &path);

// @name 目录_取消系统属性
// @description 移除目录的系统属性。
// @return_type 逻辑型
// @param_name path 目录名
// @param_type path 文本型
// @param path 目录名
bool ExtSupport1DirectoryClearSystem(const std::string &path);

// @name 目录_检查系统属性
// @description 判断目录是否带系统属性。
// @return_type 逻辑型
// @param_name path 目录名
// @param_type path 文本型
// @param path 目录名
bool ExtSupport1DirectoryHasSystem(const std::string &path);

// @name 目录_是否符合规范
// @description 检查目录路径是否包含非法字符；可选禁止根目录。
// @return_type 逻辑型
// @param_name path 要检查的目录
// @param_type path 文本型
// @param path 要检查的目录
// @param_name forbid_root 是否禁止为根目录
// @param_type forbid_root 逻辑型
// @param forbid_root 是否禁止为根目录，默认为假
bool ExtSupport1DirectoryIsValid(const std::string &path, bool forbid_root = false);

// @name 目录_改名
// @description 重命名目录。
// @return_type 逻辑型
// @param_name path 目录名
// @param_type path 文本型
// @param path 目录名
// @param_name new_path 新目录名
// @param_type new_path 文本型
// @param new_path 新目录名
bool ExtSupport1DirectoryRename(const std::string &path, const std::string &new_path);

// @name 目录_强力清空
// @description 删除目录下全部文件和子目录，但保留目录本身。
// @return_type 无返回值
// @param_name path 要删除文件的目录
// @param_type path 文本型
// @param path 要删除文件的目录
void ExtSupport1DirectoryClearStrong(const std::string &path);

// @name 目录_枚举子目录1
// @description 枚举子目录，可选择递归并返回完整路径。
// @return_type 整数型
// @param_name path 父文件夹路径
// @param_type path 文本型
// @param path 父文件夹路径
// @param_name directories 子目录数组
// @param_type directories 文本型数组
// @param directories 子目录数组
// @param_name with_path 是否带路径
// @param_type with_path 逻辑型
// @param with_path 是否带路径，默认为真
// @param_name recursive 是否递归枚举
// @param_type recursive 逻辑型
// @param recursive 是否继续向下枚举，默认为假
std::int32_t ExtSupport1DirectoryEnumRecursive(const std::string &path,
                                          std::vector<std::string> &directories,
                                          bool with_path = true,
                                          bool recursive = false);
