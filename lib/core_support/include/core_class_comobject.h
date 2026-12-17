#pragma once
#include "types.h"
#include <chrono>
#include <string>
#include <vector>

// @class 对象
// @class_source 支持库/核心支持库/类模块/对象.txt（易语言类模块）
// @class_handle CoreComObjectHandle
// 对象：本头文件是易语言类模块「对象」的成员方法导出契约，不是独立函数集合。
// 类实例以不透明整数句柄承载，所有成员方法的首个参数均为该句柄（隐式 this 显式化）。
using CoreComObjectHandle = std::intptr_t;

// @name 对象.创建
// @description 创建 对象 实例并返回其句柄；不再使用时用"对象.释放"回收。
// @return_type 长整数型
// @return_name 对象
CoreComObjectHandle CoreComObjectCreate();

// @name 对象.释放
// @description 释放由"对象.创建"返回的实例句柄。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
bool CoreComObjectRelease(CoreComObjectHandle self);

// @method 创建实例
// @name 对象.创建实例
// @description 在已创建的实例中创建指定类型的 COM 对象，本对象中的原有内容将被释放。成功返回真，否则返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name type 对象类型
// @param_type type 文本型
// @param type 指定对象的类型文本，譬如"Word.Application"、"Excel.Application"、"{000209FF-0000-0000-C000-000000000046}"等均可。
// @param_name type_lib_file 类型库文件名
// @param_type type_lib_file 文本型
// @param type_lib_file 可以被省略。如果需要通过类型库才能访问指定对象，可在本参数中提供其类型库或类型库数据所在文件名。
bool CoreComObjectCreateInstance(CoreComObjectHandle self, const std::string &type, const std::string &type_lib_file = "");

// @name 对象.获取
// @description 获取当前操作系统中已经存在的指定类型 COM 对象，本对象中的原有内容将被释放。成功返回真，否则返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name type 对象类型
// @param_type type 文本型
// @param type 指定对象的类型文本。
bool CoreComObjectGet(CoreComObjectHandle self, const std::string &type);

// @method 清除
// @name 对象.清除
// @description 将本对象的内容释放并清空。
// @return_type 无返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
void CoreComObjectClear(CoreComObjectHandle self);

// @method 是否为空
// @name 对象.是否为空
// @description 如果本对象的内容为空，返回真，否则返回假。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
bool CoreComObjectIsEmpty(CoreComObjectHandle self);

// @method 是否相等
// @name 对象.是否相等
// @description 如果本对象的内容与指定对象的内容相等，返回真，否则返回假。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name other 欲检查的对象
// @param_type other 对象型
// @param other 指定欲检查其内容是否相等的对象。
bool CoreComObjectIsEqual(CoreComObjectHandle self, CoreComObjectHandle other);

// @method 读文本属性
// @name 对象.读文本属性
// @description 读取并返回本对象的指定文本类型属性值，如果失败将返回空文本。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的文本类型属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
std::string CoreComObjectGetTextProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 读数值属性
// @name 对象.读数值属性
// @description 读取并返回本对象的指定数值类型属性值，如果失败将返回数值 0。
// @return_type 双精度小数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的数值类型属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
double CoreComObjectGetNumProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 读逻辑属性
// @name 对象.读逻辑属性
// @description 读取并返回本对象的指定逻辑型属性值，如果失败将返回假。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的逻辑型属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
bool CoreComObjectGetBoolProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 读日期属性
// @name 对象.读日期属性
// @description 读取并返回本对象的指定日期时间型属性值，如果失败将返回 100 年 1 月 1 日。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的日期时间型属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
sulang::core::DateTime CoreComObjectGetDateProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 读属性
// @name 对象.读属性
// @description 读取并返回本对象的指定属性值，本方法可以用作读取任意类型的属性。
// @return_type 通用型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
std::any CoreComObjectGetProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 写属性
// @name 对象.写属性
// @description 设置本对象指定属性的值，如果失败，返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲写入的属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
bool CoreComObjectSetProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 方法
// @name 对象.方法
// @description 执行本对象的指定方法并忽略其返回值。
// @return_type 无返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
void CoreComObjectRunMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 通用方法
// @name 对象.通用方法
// @description 执行本对象的指定方法并返回一个通用型对象值。
// @return_type 通用型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
std::any CoreComObjectRunVariantMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 文本方法
// @name 对象.文本方法
// @description 执行本对象返回文本类型数据的方法，如果失败将返回空文本。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
std::string CoreComObjectRunTextMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 数值方法
// @name 对象.数值方法
// @description 执行本对象返回数值类型数据的方法，如果失败将返回数值 0。
// @return_type 双精度小数型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
double CoreComObjectRunNumMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 逻辑方法
// @name 对象.逻辑方法
// @description 执行本对象返回逻辑型数据的方法，如果失败将返回假。
// @return_type 逻辑型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
bool CoreComObjectRunBoolMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 日期方法
// @name 对象.日期方法
// @description 执行本对象返回日期时间型数据的方法，如果失败将返回 100 年 1 月 1 日。
// @return_type 日期时间型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
sulang::core::DateTime CoreComObjectRunDateMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 取错误
// @name 对象.取错误
// @description 当读写对象属性、执行对象方法时，紧跟该语句后执行本方法可以检查其是否执行成功。
// @return_type 文本型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
std::string CoreComObjectGetErrorText(CoreComObjectHandle self);

// @method 读对象型属性
// @name 对象.读对象型属性
// @description 读取并返回本对象的指定对象属性值，如果失败将返回内容为空的对象。
// @return_type 对象型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 属性名称
// @param_type name 文本型
// @param name 指定欲读取的对象型属性名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供属性读写所需的额外参数数据。
CoreComObjectHandle CoreComObjectGetObjectProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 对象型方法
// @name 对象.对象型方法
// @description 执行本对象返回对象型数据的方法，如果失败将返回内容为空的对象。
// @return_type 对象型
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name name 方法名称
// @param_type name 文本型
// @param name 指定欲执行的方法名称。
// @param_name args 参数数据
// @param_type args 通用型
// @param args 提供方法调用所需的参数数据。
CoreComObjectHandle CoreComObjectRunObjectMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args);

// @method 创建图片对象
// @name 对象.创建图片对象
// @description 为指定图片数据创建对应的 COM 图片对象，本对象中的原有内容将被释放。成功返回真，否则返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name pic_data 图片数据
// @param_type pic_data 字节集
// @param pic_data 提供欲用作创建图片对象的图片数据。
bool CoreComObjectCreatePicDispObj(CoreComObjectHandle self, const sulang::core::ByteArray &pic_data);

// @method 创建字体对象
// @name 对象.创建字体对象
// @description 为指定字体数据创建对应的 COM 字体对象，本对象中的原有内容将被释放。成功返回真，否则返回假。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name font_data 字体数据
// @param_type font_data 字体
// @param font_data 提供欲用作创建字体对象的字体数据。
bool CoreComObjectCreateFontDispObj(CoreComObjectHandle self, const std::any &font_data);

// @method 取回图片
// @name 对象.取回图片
// @description 如果本对象为 COM 图片对象，则取回其具体图片数据。成功返回图片数据字节集，失败返回空字节集。
// @return_type 字节集
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
sulang::core::ByteArray CoreComObjectGetPic(CoreComObjectHandle self);

// @method 取回字体
// @name 对象.取回字体
// @description 如果本对象为 COM 字体对象，则取回其具体字体数据。如果失败，紧跟其后执行"取错误"方法将返回非空文本。
// @return_type 字体
// @return_name 返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
std::any CoreComObjectGetFont(CoreComObjectHandle self);

// @method 查看
// @name 对象.查看
// @description 通过对话框的方式查看本对象的调用格式信息，便于编写相关程序。
// @return_type 无返回值
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
void CoreComObjectViewObjInf(CoreComObjectHandle self);

// @method 取接口
// @name 对象.取接口
// @description 获取指定对象或者 OCX 窗口组件中的指定接口。
// @return_type 逻辑型
// @return_name 是否成功
// @param_name self 对象
// @param_type self 长整数型
// @param self 对象 实例句柄，由"对象.创建"返回
// @param_name obj 对象或窗口组件
// @param_type obj 通用型
// @param obj 提供欲获取其接口对象的对象数据。
// @param_name guid 接口标志符
// @param_type guid 文本型
// @param guid 可以被省略。可以在本参数中指定欲获取接口的具体名称或其全球唯一标志符(GUID)。
bool CoreComObjectQueryInterface(CoreComObjectHandle self, const std::any &obj, const std::string &guid = "");
