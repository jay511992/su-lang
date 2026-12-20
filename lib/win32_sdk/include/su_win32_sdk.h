#pragma once

/**
 * @file su_win32_sdk.h
 * SuLang Win32 SDK 主入口 — 应用生命周期、组件工厂注册、组件管理。
 * 所有窗口操作必须在 UI 线程执行；跨线程请求通过消息队列投递。
 */

#include "su_win32_component_api.h"

#include <windows.h>
#include <memory>
#include <string>
#include <functional>
#include <unordered_map>
#include <vector>

namespace su {
namespace win32 {

// 前向声明
class ComponentRegistry;
class EventDispatcher;
class ResourceManager;

/**
 * @class Win32Application
 * 应用对象 — 初始化 Common Controls、DPI 感知、Unicode，拥有顶层窗口。
 * 一个进程通常只有一个实例；多窗体项目共享同一应用对象。
 *
 * 线程安全：所有公开方法必须在 UI 线程调用。
 */
class Win32Application {
public:
    Win32Application();
    ~Win32Application();

    /**
     * 初始化应用对象。在创建任何窗口前调用一次。
     * @param instance HINSTANCE
     * @return 成功返回 kOk
     */
    ErrorCode initialize(HINSTANCE instance);

    /**
     * 运行消息循环，直到顶层窗口关闭。
     * @return 退出码
     */
    int run();

    /** 请求退出消息循环。 */
    void quit(int exit_code = 0);

    /** 返回应用持有的顶层窗口句柄（主窗体）。 */
    HWND main_window() const { return main_hwnd_; }

    /** 设置主窗体句柄（由生成的用户代码调用）。 */
    void set_main_window(HWND hwnd) { main_hwnd_ = hwnd; }

    /** 返回模块实例句柄。 */
    HINSTANCE instance() const { return instance_; }

    /** 返回组件注册表。 */
    ComponentRegistry& registry();

    /** 返回事件分发器。 */
    EventDispatcher& events();

    /** 返回资源管理器。 */
    ResourceManager& resources();

    /** 单例访问（可选）。 */
    static Win32Application* instance_ptr() { return s_instance; }

private:
    HINSTANCE instance_ = nullptr;
    HWND main_hwnd_ = nullptr;
    bool initialized_ = false;
    int exit_code_ = 0;

    std::unique_ptr<ComponentRegistry> registry_;
    std::unique_ptr<EventDispatcher> dispatcher_;
    std::unique_ptr<ResourceManager> resources_;

    static Win32Application* s_instance;
};

/**
 * @class ComponentRegistry
 * 组件工厂注册表 — 通过工厂 key（如 "button"、"edit"）查找 ISuWin32ComponentFactory。
 * 工厂由各支持库在初始化时注册，SDK 不内置具体工厂实现。
 *
 * 线程安全：注册和查找必须在 UI 线程。
 */
class ComponentRegistry {
public:
    ComponentRegistry() = default;
    ~ComponentRegistry() = default;

    /**
     * 注册一个工厂实例（所有权转移给 registry）。
     * @param factory 工厂指针，registry 接管 delete
     */
    ErrorCode register_factory(ISuWin32ComponentFactory* factory);

    /** 按 key 查找工厂，返回 nullptr 表示未找到。 */
    ISuWin32ComponentFactory* find_factory(const std::string& key) const;

    /** 返回已注册工厂的 key 列表，用于工具箱过滤。 */
    std::vector<std::string> factory_keys() const;

    /**
     * 创建组件实例 — 按 factory_key 查找工厂并调用 create。
     * @param factory_key 工厂 key，如 "button"
     * @param parent 父窗口
     * @param component_id 控件 ID
     * @param out_handle 输出 SDK 组件句柄
     * @param out_hwnd 输出创建的 HWND
     */
    ErrorCode create_component(
        const std::string& factory_key,
        HWND parent,
        int component_id,
        ComponentHandle* out_handle,
        HWND* out_hwnd, const ControlStyle& style = {}
    );

    /** 销毁组件，回收句柄。 */
    ErrorCode destroy_component(ComponentHandle handle);

    /** 按句柄查找对应的 HWND。 */
    HWND find_hwnd(ComponentHandle handle) const;

    /** 按 HWND 反查组件句柄（用于消息路由）。 */
    ComponentHandle find_handle(HWND hwnd) const;

    /** 为组件设置事件回调（SDK 把 Win32 消息翻译成事件后调用）。 */
    ErrorCode set_event_sink(ComponentHandle handle, EventSinkCallback callback);

    /** 按句柄设置属性。 */
    ErrorCode set_property(ComponentHandle handle, const std::string& name, const PropertyValue& value);

    /** 按句柄查询属性。 */
    ErrorCode get_property(ComponentHandle handle, const std::string& name, PropertyValue* out);

    /** 按句柄设置边界。 */
    ErrorCode set_bounds(ComponentHandle handle, const RECT& rect);

    /** 按句柄调用方法。 */
    ErrorCode call_method(ComponentHandle handle, const std::string& method);

    /** 批量销毁所有组件（应用退出时调用）。 */
    void destroy_all();
    bool dispatch_command(HWND source, int code);
    int emit_event(HWND source, const char* event, int first = 0, int second = 0, int fallback = 0);

    /**
     * 分配下一个可用的子控件 ID。
     * 检测冲突（超出范围或已分配），不截断模型 ID。
     */
    int next_component_id();

private:
    struct ComponentEntry {
        std::string factory_key;
        HWND hwnd = nullptr;
        int component_id = 0;
        EventSinkCallback event_sink;
    };

    std::unordered_map<std::string, std::unique_ptr<ISuWin32ComponentFactory>> factories_;
    std::unordered_map<ComponentHandle, ComponentEntry> handles_;     // handle → entry
    std::unordered_map<HWND, ComponentHandle> hwnd_to_handle_;        // hwnd → handle
    ComponentHandle next_handle_ = 1;
    int next_component_id_ = 1000;  // 从 1000 开始，避开 0~999 保留区
};

/**
 * @class EventDispatcher
 * 把 Win32 消息（WM_COMMAND / WM_NOTIFY / WM_HSCROLL / WM_VSCROLL）
 * 翻译成组件事件 key，投递到 ComponentRegistry 中注册的事件回调。
 *
 * 设计决策：
 * - 用控件 ID + 通知码识别事件，不用窗口标题文本
 * - 不在持有注册表锁时调用业务代码（先拷贝回调再调用）
 * - 已投递回调通过实例代次检查避免访问旧对象
 */
class EventDispatcher {
public:
    EventDispatcher() = default;

    /**
     * 处理来自某个顶层窗口的消息。
     * 返回 true 表示消息被消费（WM_COMMAND/WM_NOTIFY 且有匹配的组件）。
     */
    bool dispatch(HWND top_level, UINT msg, WPARAM wparam, LPARAM lparam, LRESULT* result);

    /**
     * 通知分发器窗口即将销毁 — 清理与该顶层窗口关联的临时路由。
     */
    void window_destroyed(HWND top_level);

    // --- 事件抑制（系统产生的程序修改 vs 用户交互） ---
    // 设置抑制标志期间，产生的事件被丢弃，避免用户的程序代码被自己触发的"修改"事件调用
    void begin_suppress_events() { suppress_depth_++; }
    void end_suppress_events() { if (suppress_depth_ > 0) suppress_depth_--; }
    bool suppressing_events() const { return suppress_depth_ > 0; }

private:
    int suppress_depth_ = 0;
};

/**
 * @class ResourceManager
 * 管理应用的 GDI 资源（字体、画刷、图标等）。
 * 自建资源有明确所有权并由 RAII 回收；系统共享资源（如系统光标）不释放。
 */
class ResourceManager {
public:
    ResourceManager() = default;
    ~ResourceManager();

    // --- 字体 ---
    /**
     * 创建字体。
     * @param point_size 点数（如 9、10）
     * @param family 字体族名（UTF-8）
     * @param bold 是否粗体
     * @param italic 是否斜体
     * @return HFONT，失败返回 nullptr
     */
    HFONT create_font(int point_size, const std::string& family, bool bold = false, bool italic = false);

    /** 释放字体。 */
    void release_font(HFONT font);

    /** 返回默认 UI 字体（系统 message box 字体）。 */
    HFONT default_font() { return static_cast<HFONT>(GetStockObject(DEFAULT_GUI_FONT)); }

private:
    std::vector<HFONT> created_fonts_;  // 统一释放
};

}  // namespace win32
}  // namespace su

// 声明仅供元数据解析和编译期引用，运行时由工厂实现属性和事件。
#define SU_WIN32_PROPERTY(name) static constexpr const char* kProperty_##name = #name
#define SU_WIN32_METHOD(name, ...) static constexpr const char* kMethod_##name = #name
#define SU_WIN32_EVENT(name, ...) static constexpr const char* kEvent_##name = #name
