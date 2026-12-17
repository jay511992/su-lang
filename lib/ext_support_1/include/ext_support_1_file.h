#pragma once
#include "ext_support_1_types.h"

// @name 文件_是否存在
// @description 判断指定路径的文件是否存在且不是目录。
// @return_type 逻辑型
// @param_name path 文件全路径
// @param_type path 文本型
// @param path 文件全路径
bool ExtSupport1FileExists(const std::string &path);

// @name 文件_是否为目录
// @description 判断路径是否为已存在的目录。
// @return_type 逻辑型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
bool ExtSupport1FileIsDirectory(const std::string &path);

// @name 文件_删除
// @description 删除指定文件；成功返回真。
// @return_type 逻辑型
// @param_name path 欲删除的文件名
// @param_type path 文本型
// @param path 欲删除的文件名
bool ExtSupport1FileDelete(const std::string &path);

// @name 文件_复制
// @description 复制文件；overwrite 为 0 时覆盖，非 0 时目标存在则失败。
// @return_type 逻辑型
// @param_name source 被复制文件名
// @param_type source 文本型
// @param source 被复制文件名
// @param_name target 复制到文件名
// @param_type target 文本型
// @param target 复制到文件名
// @param_name overwrite 是否覆盖
// @param_type overwrite 整数型
// @param overwrite 是否覆盖，默认为 0
bool ExtSupport1FileCopy(const std::string &source, const std::string &target,
                    std::int32_t overwrite = 0);

// @name 文件_改名
// @description 重命名或移动文件；目标存在时失败。
// @return_type 逻辑型
// @param_name source 文件名
// @param_type source 文本型
// @param source 文件名
// @param_name target 新文件名
// @param_type target 文本型
// @param target 新文件名
bool ExtSupport1FileRename(const std::string &source, const std::string &target);

// @name 文件_取大小
// @description 返回文件字节长度，失败返回 -1。
// @return_type 长整数型
// @param_name path 文件的绝对路径
// @param_type path 文本型
// @param path 文件的绝对路径
std::int64_t ExtSupport1FileSize(const std::string &path);

// @name 文件_取扩展名
// @description 返回文件后缀名（包含点），没有后缀返回空文本。
// @return_type 文本型
// @param_name path 原始文件名
// @param_type path 文本型
// @param path 需要处理的原始文件名
std::string ExtSupport1FileExtension(const std::string &path);

// @name 文件_取文件名
// @description 返回路径末尾的文件名；with_extension 为真时保留后缀。
// @return_type 文本型
// @param_name path 文件完整地址
// @param_type path 文本型
// @param path 文件完整地址
// @param_name with_extension 是否带后缀
// @param_type with_extension 逻辑型
// @param with_extension 是否带后缀，默认为假
std::string ExtSupport1FileName(const std::string &path, bool with_extension = false);

// @name 文件_取目录
// @description 返回文件所在目录，末尾带反斜杠。
// @return_type 文本型
// @param_name path 文件的完整地址
// @param_type path 文本型
// @param path 文件的完整地址
std::string ExtSupport1FileDirectory(const std::string &path);

// @name 文件_取路径盘符
// @description 返回路径的盘符，如 C:。
// @return_type 文本型
// @param_name path 文件或目录名
// @param_type path 文本型
// @param path 文件或目录名
std::string ExtSupport1FileDrive(const std::string &path);

// @name 文件_创建
// @description 创建或调整文件到指定大小；成功返回 1，失败返回系统错误码。
// @return_type 整数型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
// @param_name size 文件大小
// @param_type size 长整数型
// @param size 要创建的大小
std::int32_t ExtSupport1FileCreate(const std::string &path, std::int64_t size);

// @name 文件_创建文件目录
// @description 为完整文件路径创建其上级目录链。
// @return_type 逻辑型
// @param_name path 完整路径的文件名
// @param_type path 文本型
// @param path 完整路径的文件名
bool ExtSupport1FileCreateParentDirectory(const std::string &path);

// @name 文件_读入字节集W
// @description 从文件句柄的当前读写位置读取指定长度字节；读取失败返回空字节集。
// @return_type 字节集
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
// @param_name length 读入长度
// @param_type length 整数型
// @param length 读入长度
std::vector<std::uint8_t> ExtSupport1FileReadBytes(std::intptr_t handle, std::int32_t length);

// @name 文件_写出字节集W
// @description 将字节集写入文件句柄的当前读写位置；成功返回真。
// @return_type 逻辑型
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
// @param_name data 要写出的数据
// @param_type data 字节集
// @param data 要写出的数据
bool ExtSupport1FileWriteBytes(std::intptr_t handle, const std::vector<std::uint8_t> &data);

// @name 文件_枚举
// @description 枚举目录下匹配模式的文件；支持 | 分隔多个模式，可选递归和排序。返回文件数量。
// @return_type 整数型
// @param_name directory 欲寻找的目录
// @param_type directory 文本型
// @param directory 欲寻找的目录
// @param_name pattern 文件模式
// @param_type pattern 文本型
// @param pattern 文件模式，如 *.* 或 *.txt|*.exe
// @param_name files 文件数组
// @param_type files 文本型数组
// @param files 返回的文件数组
// @param_name with_path 是否带路径
// @param_type with_path 逻辑型
// @param with_path 是否带路径，默认为假
// @param_name sort 是否按字母排序
// @param_type sort 逻辑型
// @param sort 是否按字母排序，默认为假
// @param_name recursive 是否遍历子目录
// @param_type recursive 逻辑型
// @param recursive 是否遍历子目录，默认为假
std::int32_t ExtSupport1FileEnum(const std::string &directory, const std::string &pattern,
                            std::vector<std::string> &files, bool with_path = false,
                            bool sort = false, bool recursive = false);

// @name 文件_取时间
// @description 返回文件的创建、修改、访问时间，格式为 YYYY-MM-DD HH:MM:SS。
// @return_type 逻辑型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
// @param_name created 创建时间输出变量
// @param_type created 文本型
// @param created 创建时间输出变量
// @param_name modified 最后修改时间输出变量
// @param_type modified 文本型
// @param modified 最后修改时间输出变量
// @param_name accessed 最后访问时间输出变量
// @param_type accessed 文本型
// @param accessed 最后访问时间输出变量
bool ExtSupport1FileTimes(const std::string &path, std::string &created,
                     std::string &modified, std::string &accessed);

// @name 文件_取属性
// @description 返回文件属性位组合；失败返回 -1。
// @return_type 整数型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
std::int32_t ExtSupport1FileAttributes(const std::string &path);

// @name 文件_路径是否规范
// @description 严格检查绝对路径是否包含盘符、目录和文件名；可选忽略后缀。
// @return_type 逻辑型
// @param_name path 要检查的完整路径
// @param_type path 文本型
// @param path 要检查的完整路径
// @param_name ignore_extension 是否不检查后缀
// @param_type ignore_extension 逻辑型
// @param ignore_extension 是否不检查后缀，默认为真
bool ExtSupport1FilePathValid(const std::string &path, bool ignore_extension = true);

// @name 文件_到长文件名
// @description 将短文件名转换为长文件名；失败返回原文。
// @return_type 文本型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
std::string ExtSupport1FileLongName(const std::string &path);

// @name 文件_到短文件名
// @description 将长文件名转换为 8.3 短文件名；失败返回原文。
// @return_type 文本型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
std::string ExtSupport1FileShortName(const std::string &path);

// @name 文件_删除到回收站
// @description 将文件移入回收站；成功返回真。
// @return_type 逻辑型
// @param_name path 欲删除的全路径文件名
// @param_type path 文本型
// @param path 欲删除的全路径文件名
// @param_name options 删除方式选项
// @param_type options 整数型
// @param options 删除方式选项，默认为 0
bool ExtSupport1FileRecycle(const std::string &path, std::int32_t options = 0);

// @name 文件_定位
// @description 打开资源管理器并选中指定文件；成功返回真。
// @return_type 逻辑型
// @param_name path 目标文件
// @param_type path 文本型
// @param path 欲定位的文件
// @param_name edit_mode 是否进入重命名模式
// @param_type edit_mode 逻辑型
// @param edit_mode 是否进入重命名模式，默认为假
bool ExtSupport1FileLocate(const std::string &path, bool edit_mode = false);

// @name 文件_取实际大小
// @description 返回文件在磁盘上的实际占用大小；失败返回 -1。
// @return_type 长整数型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
std::int64_t ExtSupport1FileActualSize(const std::string &path);

// @name 文件_取尺寸
// @description 返回文件大小文本；formatted 为真时转换为 B/KB/MB/GB。
// @return_type 文本型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
// @param_name formatted 是否格式化
// @param_type formatted 逻辑型
// @param formatted 是否格式化，默认为假
std::string ExtSupport1FileSizeText(const std::string &path, bool formatted = false);

// @name 文件_取MIME类型
// @description 按扩展名返回常见 MIME 类型；未知返回 application/octet-stream。
// @return_type 文本型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
std::string ExtSupport1FileMimeType(const std::string &path);

// @name 文件_是否被占用
// @description 尝试以独占方式打开文件，被其他进程占用时返回真。
// @return_type 逻辑型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
bool ExtSupport1FileInUse(const std::string &path);

// @name 文件_是否为64位
// @description 读取 PE 头判断文件是否为 64 位可执行文件。
// @return_type 逻辑型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
bool ExtSupport1FileIs64Bit(const std::string &path);

// @name 文件_是否在文件尾W
// @description 判断文件句柄的当前读写位置是否已到文件末尾。
// @return_type 逻辑型
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
bool ExtSupport1FileAtEnd(std::intptr_t handle);

// @name 文件_取读写位置W
// @description 返回文件句柄当前读写位置；失败返回 -1。
// @return_type 长整数型
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
std::int64_t ExtSupport1FilePosition(std::intptr_t handle);

// @name 文件_取文件长度W
// @description 返回文件句柄对应文件的总长度；失败返回 -1。
// @return_type 长整数型
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
std::int64_t ExtSupport1FileLength(std::intptr_t handle);

// @name 文件_移动读写位置W
// @description 移动文件句柄读写位置；start 为 0 文件头、1 当前位置、2 文件尾。
// @return_type 逻辑型
// @param_name handle 文件句柄
// @param_type handle 长整数型
// @param handle 文件句柄
// @param_name start 起始移动位置
// @param_type start 整数型
// @param start 起始移动位置，默认为 0
// @param_name distance 移动距离
// @param_type distance 长整数型
// @param distance 移动距离
bool ExtSupport1FileSeek(std::intptr_t handle, std::int32_t start, std::int64_t distance);

// @name 文件_写出字节集
// @description 将字节集写入文件句柄当前读写位置。
// @return_type 逻辑型
// @param_name handle 文件号
// @param_type handle 长整数型
// @param handle 文件号
// @param_name data 要写入的数据
// @param_type data 字节集
// @param data 要写入的数据
// @param_name mode 执行模式
// @param_type mode 整数型
// @param mode 执行模式，保留参数，默认为 0
bool ExtSupport1FileWrite(std::intptr_t handle, const std::vector<std::uint8_t> &data,
                     std::int32_t mode = 0);

// @name 文件_移动
// @description 移动文件，目标存在时覆盖。
// @return_type 逻辑型
// @param_name source 欲移动的文件名
// @param_type source 文本型
// @param source 欲移动的文件名
// @param_name target 移动到的文件名
// @param_type target 文本型
// @param target 移动到的文件名
bool ExtSupport1FileMove(const std::string &source, const std::string &target);

// @name 文件_移动W
// @description 移动 UTF-8 字节集路径表示的文件。
// @return_type 逻辑型
// @param_name source 被移动的文件
// @param_type source 字节集
// @param source 被移动的文件
// @param_name target 移动到的位置
// @param_type target 字节集
// @param target 移动到的位置
bool ExtSupport1FileMoveWide(const std::vector<std::uint8_t> &source,
                        const std::vector<std::uint8_t> &target);

// @name 文件_复制W
// @description 复制 UTF-8 字节集路径表示的文件。
// @return_type 逻辑型
// @param_name source 被复制的文件名
// @param_type source 字节集
// @param source 被复制的文件名
// @param_name target 复制到的文件名
// @param_type target 字节集
// @param target 复制到的文件名
// @param_name overwrite 是否覆盖
// @param_type overwrite 逻辑型
// @param overwrite 是否覆盖
bool ExtSupport1FileCopyWide(const std::vector<std::uint8_t> &source,
                        const std::vector<std::uint8_t> &target, bool overwrite);

// @name 文件_删除W
// @description 删除 UTF-8 字节集路径表示的文件。
// @return_type 逻辑型
// @param_name path 欲删除的文件名
// @param_type path 字节集
// @param path 欲删除的文件名
bool ExtSupport1FileDeleteWide(const std::vector<std::uint8_t> &path);

// @name 文件_是否存在W
// @description 判断 UTF-8 字节集路径表示的文件是否存在。
// @return_type 逻辑型
// @param_name path 文件的绝对路径
// @param_type path 字节集
// @param path 文件的绝对路径
bool ExtSupport1FileExistsWide(const std::vector<std::uint8_t> &path);

// @name 文件_是否为目录W
// @description 判断 UTF-8 字节集路径表示的目标是否为目录。
// @return_type 逻辑型
// @param_name path 文件路径
// @param_type path 字节集
// @param path 文件路径
bool ExtSupport1FileIsDirectoryWide(const std::vector<std::uint8_t> &path);

// @name 文件_取目录W
// @description 返回 UTF-8 字节集路径的所在目录。
// @return_type 字节集
// @param_name path 文件的绝对路径
// @param_type path 字节集
// @param path 文件的绝对路径
std::vector<std::uint8_t> ExtSupport1FileDirectoryWide(const std::vector<std::uint8_t> &path);

// @name 文件_取大小W
// @description 返回 UTF-8 字节集路径表示的文件大小。
// @return_type 长整数型
// @param_name path 文件的绝对路径
// @param_type path 字节集
// @param path 文件的绝对路径
std::int64_t ExtSupport1FileSizeWide(const std::vector<std::uint8_t> &path);

// @name 文件_取时间W
// @description 返回 UTF-8 字节集路径文件的创建、修改、访问时间。
// @return_type 逻辑型
// @param_name path 文件名
// @param_type path 字节集
// @param path 文件名
// @param_name created 创建时间
// @param_type created 文本型
// @param created 创建时间
// @param_name modified 最后修改时间
// @param_type modified 文本型
// @param modified 最后修改时间
// @param_name accessed 最后访问时间
// @param_type accessed 文本型
// @param accessed 最后访问时间
bool ExtSupport1FileTimesWide(const std::vector<std::uint8_t> &path, std::string &created,
                         std::string &modified, std::string &accessed);

// @name 文件_改扩展名
// @description 修改文件扩展名并重命名文件。
// @return_type 逻辑型
// @param_name path 原始文件名
// @param_type path 文本型
// @param path 原始文件名
// @param_name extension 新扩展名
// @param_type extension 文本型
// @param extension 新扩展名
bool ExtSupport1FileChangeExtension(const std::string &path, const std::string &extension);

// @name 文件_去扩展名
// @description 删除文件扩展名并重命名文件。
// @return_type 逻辑型
// @param_name path 原始文件名
// @param_type path 文本型
// @param path 原始文件名
bool ExtSupport1FileRemoveExtension(const std::string &path);

// @name 文件_删除某类文件
// @description 删除目录下匹配扩展名的文件，返回删除数量。
// @return_type 整数型
// @param_name directory 目录名
// @param_type directory 文本型
// @param directory 目录名
// @param_name extension 扩展名
// @param_type extension 文本型
// @param extension 扩展名，如 *.BAT 或 *.txt
// @param_name recursive 是否包含子目录
// @param_type recursive 逻辑型
// @param recursive 是否包含子目录，默认为假
// @param_name deleted_count 删除数量
// @param_type deleted_count 整数型
// @param deleted_count 删除数量，保留参数，默认为 0
std::int32_t ExtSupport1FileDeleteByType(const std::string &directory,
                                    const std::string &extension,
                                    bool recursive = false,
                                    std::int32_t deleted_count = 0);

// @name 文件_文件名是否可用
// @description 检查文件名是否包含非法字符或使用 Windows 保留名。
// @return_type 逻辑型
// @param_name name 文件名
// @param_type name 文本型
// @param name 文件名
bool ExtSupport1FileIsValidName(const std::string &name);

// @name 文件_执行
// @description 使用 ShellExecute 打开或执行文件。
// @return_type 逻辑型
// @param_name path 文件名
// @param_type path 文本型
// @param path 文件名
// @param_name parameters 命令行
// @param_type parameters 文本型
// @param parameters 命令行，默认为空
// @param_name show 窗口方式
// @param_type show 整数型
// @param show 窗口方式，默认为 1
bool ExtSupport1FileExecute(const std::string &path, const std::string &parameters = "",
                       std::int32_t show = 1);

// @name 文件_取文本编码
// @description 返回文本文件编码代码页：0 ANSI、65001 UTF-8、1200 UTF-16LE、1201 UTF-16BE。
// @return_type 整数型
// @param_name path 文件路径
// @param_type path 文本型
// @param path 文件路径
std::int32_t ExtSupport1FileTextEncoding(const std::string &path);
