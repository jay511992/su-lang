/**
 * @file component_registry.cpp
 * ComponentRegistry 实现 — 工厂注册、组件生命周期管理、句柄分配。
 *
 * 设计要点：
 * - 工厂注册表使用 unique_ptr 托管，避免 double-free
 * - 句柄表和 HWND 反查表互为镜像，destroy_component 必须同时清理两个
 * - 控件 ID 从 1000 开始分配，避开 0~999（WM_COMMAND 低 16 位 ID 可能被系统保留）
 */

#include "su_win32_sdk.h"

namespace su {
namespace win32 {

// ---- 工厂注册/查找 ---------------------------------------------------------

ErrorCode ComponentRegistry::register_factory(ISuWin32ComponentFactory* factory) {
    if (factory == nullptr) {
        return ErrorCode::kInvalidArgument;
    }
    std::string key = factory->factory_key();
    if (key.empty()) {
        delete factory;
        return ErrorCode::kInvalidArgument;
    }
    factories_[key].reset(factory);
    return ErrorCode::kOk;
}

ISuWin32ComponentFactory* ComponentRegistry::find_factory(const std::string& key) const {
    auto it = factories_.find(key);
    if (it == factories_.end()) {
        return nullptr;
    }
    return it->second.get();
}

std::vector<std::string> ComponentRegistry::factory_keys() const {
    std::vector<std::string> result;
    result.reserve(factories_.size());
    for (const auto& pair : factories_) {
        result.push_back(pair.first);
    }
    return result;
}

// ---- 组件创建/销毁 ---------------------------------------------------------

ErrorCode ComponentRegistry::create_component(
    const std::string& factory_key,
    HWND parent,
    int component_id,
    ComponentHandle* out_handle,
    HWND* out_hwnd, const ControlStyle& style
) {
    if (!out_handle || !out_hwnd || !parent || component_id <= 0 || component_id > 65535 || GetDlgItem(parent, component_id)) {
        return ErrorCode::kInvalidArgument;
    }
    ISuWin32ComponentFactory* factory = find_factory(factory_key);
    if (factory == nullptr) {
        return ErrorCode::kInvalidArgument;
    }
    HWND hwnd = nullptr;
    ErrorCode err = factory->create(parent, component_id, &hwnd, style);
    if (err != ErrorCode::kOk) {
        return err;
    }

    ComponentHandle handle = next_handle_++;
    ComponentEntry entry{};
    entry.factory_key = factory_key;
    entry.hwnd = hwnd;
    entry.component_id = component_id;
    handles_[handle] = std::move(entry);
    hwnd_to_handle_[hwnd] = handle;

    *out_handle = handle;
    *out_hwnd = hwnd;
    return ErrorCode::kOk;
}

ErrorCode ComponentRegistry::destroy_component(ComponentHandle handle) {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    ComponentEntry entry = std::move(it->second);
    hwnd_to_handle_.erase(entry.hwnd);
    handles_.erase(it);
    ISuWin32ComponentFactory* factory = find_factory(entry.factory_key);
    if (factory != nullptr && entry.hwnd != nullptr) {
        factory->destroy(entry.hwnd);
    }
    return ErrorCode::kOk;
}

void ComponentRegistry::destroy_all() {
    // 先收集所有 handle，再逐个销毁，避免迭代器失效
    std::vector<ComponentHandle> to_destroy;
    to_destroy.reserve(handles_.size());
    for (const auto& pair : handles_) {
        to_destroy.push_back(pair.first);
    }
    for (auto handle : to_destroy) {
        destroy_component(handle);
    }
}

// ---- 查找 -----------------------------------------------------------------

HWND ComponentRegistry::find_hwnd(ComponentHandle handle) const {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return nullptr;
    }
    return it->second.hwnd;
}

ComponentHandle ComponentRegistry::find_handle(HWND hwnd) const {
    auto it = hwnd_to_handle_.find(hwnd);
    if (it == hwnd_to_handle_.end()) {
        return kInvalidHandle;
    }
    return it->second;
}

// ---- 事件/属性桥 -----------------------------------------------------------

ErrorCode ComponentRegistry::set_event_sink(ComponentHandle handle, EventSinkCallback callback) {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    it->second.event_sink = std::move(callback);
    return ErrorCode::kOk;
}

ErrorCode ComponentRegistry::set_property(ComponentHandle handle, const std::string& name, const PropertyValue& value) {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    ISuWin32ComponentFactory* factory = find_factory(it->second.factory_key);
    if (factory == nullptr) {
        return ErrorCode::kInternalError;
    }
    return factory->set_property(it->second.hwnd, name.c_str(), value);
}

ErrorCode ComponentRegistry::get_property(ComponentHandle handle, const std::string& name, PropertyValue* out) {
    if (out == nullptr) {
        return ErrorCode::kInvalidArgument;
    }
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    ISuWin32ComponentFactory* factory = find_factory(it->second.factory_key);
    if (factory == nullptr) {
        return ErrorCode::kInternalError;
    }
    return factory->get_property(it->second.hwnd, name.c_str(), out);
}

ErrorCode ComponentRegistry::set_bounds(ComponentHandle handle, const RECT& rect) {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    ISuWin32ComponentFactory* factory = find_factory(it->second.factory_key);
    if (factory == nullptr) {
        return ErrorCode::kInternalError;
    }
    return factory->set_bounds(it->second.hwnd, rect);
}

ErrorCode ComponentRegistry::call_method(ComponentHandle handle, const std::string& method) {
    auto it = handles_.find(handle);
    if (it == handles_.end()) {
        return ErrorCode::kInvalidHandle;
    }
    ISuWin32ComponentFactory* factory = find_factory(it->second.factory_key);
    if (factory == nullptr) {
        return ErrorCode::kInternalError;
    }
    return factory->call_method(it->second.hwnd, method.c_str());
}

// ---- 控件 ID 分配 ----------------------------------------------------------

int ComponentRegistry::next_component_id() {
    // WM_COMMAND 低 16 位是 ID，最多 0xFFFF
    // 同一应用中不复用旧 ID，耗尽时交给创建入口返回参数错误。
    return next_component_id_ <= 0xFFFF ? next_component_id_++ : 0;
}

}  // namespace win32
}  // namespace su
