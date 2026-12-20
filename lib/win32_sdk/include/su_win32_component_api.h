#pragma once

/**
 * @file su_win32_component_api.h
 * 组件工厂接口 — 每个具体控件（button、edit 等）通过实现 ISuWin32ComponentFactory
 * 注册到 ComponentRegistry。组件句柄与 HWND 解耦，支持组合控件和非可视组件。
 */

#include <windows.h>
#include <string>
#include <functional>
#include <unordered_map>
#include <memory>

namespace su {
namespace win32 {

// 组件句柄类型 — 由 SDK 分配，不等同于 HWND
using ComponentHandle = uint64_t;
constexpr ComponentHandle kInvalidHandle = 0;

// 属性/方法类型标记
enum class ValueType {
    kNone = 0,
    kBool,
    kInteger,
    kFloat,
    kString,
    kRect,      // left, top, width, height
    kPoint,
    kFont,      // 后续扩展
};

// 属性值的统一容器 — 避免跨 DLL 边界传递 STL
struct PropertyValue {
    ValueType type = ValueType::kNone;
    union {
        bool bool_value;
        int32_t int_value;
        double float_value;
    };
    std::string str_value;  // UTF-8
    RECT rect_value{};
    POINT point_value{};
};

// 结构化错误 — 替代无声忽略
enum class ErrorCode {
    kOk = 0,
    kInvalidHandle,
    kPropertyNotFound,
    kMethodNotFound,
    kTypeMismatch,
    kReadOnlyProperty,
    kRequiresRecreate,
    kInvalidArgument,
    kOutOfMemory,
    kInternalError,
};

inline std::string error_message(ErrorCode code) {
    switch (code) {
        case ErrorCode::kOk: return "OK";
        case ErrorCode::kInvalidHandle: return "无效的组件句柄";
        case ErrorCode::kPropertyNotFound: return "属性未找到";
        case ErrorCode::kMethodNotFound: return "方法未找到";
        case ErrorCode::kTypeMismatch: return "属性类型不匹配";
        case ErrorCode::kReadOnlyProperty: return "只读属性";
        case ErrorCode::kRequiresRecreate: return "修改需要重建控件";
        case ErrorCode::kInvalidArgument: return "参数无效";
        case ErrorCode::kOutOfMemory: return "内存不足";
        case ErrorCode::kInternalError: return "内部错误";
    }
    return "未知错误";
}

// 仅在创建窗口时应用的样式。
struct ControlStyle {
    bool multiline = false;
    bool password = false;
    bool number_only = false;
    bool default_button = false;
    int alignment = 0;
    bool multi_select = false;
};

class ISuWin32ComponentFactory {
public:
    virtual ~ISuWin32ComponentFactory() = default;

    /** 返回工厂的唯一 key，如 "button"、"edit"。 */
    virtual const char* factory_key() const = 0;

    /**
     * 创建原生控件实例。
     * @param parent_hwnd 父窗口句柄
     * @param component_id 控件 ID（用于 WM_COMMAND/WM_NOTIFY 路由）
     * @param out_hwnd 输出创建的子窗口句柄
     * @return 成功返回 kOk
     */
    virtual ErrorCode create(HWND parent_hwnd, int component_id, HWND* out_hwnd, const ControlStyle& style) = 0;

    /** 销毁原生控件，释放资源。 */
    virtual void destroy(HWND hwnd) = 0;

    /**
     * 设置控件边界（客户区坐标）。
     * @param hwnd 控件句柄
     * @param rect 新的边界矩形（逻辑像素）
     */
    virtual ErrorCode set_bounds(HWND hwnd, const RECT& rect) = 0;

    /** 查询属性值。 */
    virtual ErrorCode get_property(HWND hwnd, const char* property_name, PropertyValue* out) = 0;

    /** 设置属性值。某些属性可能返回 kRequiresRecreate，调用方需决定是否重建。 */
    virtual ErrorCode set_property(HWND hwnd, const char* property_name, const PropertyValue& value) = 0;

    /**
     * 调用控件方法（如 button.click()）。
     * @param hwnd 控件句柄
     * @param method_name 方法名
     */
    virtual ErrorCode call_method(HWND hwnd, const char* method_name) = 0;
};

// 事件回调类型 — SDK 把 Win32 消息翻译成组件事件后通过此回调投递
// 参数：(组件句柄, 事件 key, 两个整数参数，返回值由具体事件解释)
using EventSinkCallback = std::function<int(ComponentHandle, const std::string&, int, int)>;

}  // namespace win32
}  // namespace su
