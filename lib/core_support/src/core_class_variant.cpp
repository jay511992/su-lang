#include "core_class_variant.h"
#include <memory>
#include <mutex>
#include <shared_mutex>
#include <unordered_map>
#include <variant>

namespace
{
// 句柄 -> 变体型实例状态。
class VariantInstanceTable {
public:
    std::intptr_t Create() {
        std::lock_guard<std::mutex> guard(mutex_);
        const std::intptr_t handle = static_cast<std::intptr_t>(++next_);
        states_[handle] = std::make_shared<std::any>();
        return handle;
    }

    bool Release(std::intptr_t handle) {
        std::lock_guard<std::mutex> guard(mutex_);
        return states_.erase(handle) != 0;
    }

    std::shared_ptr<std::any> Get(std::intptr_t handle) const {
        std::lock_guard<std::mutex> guard(mutex_);
        const auto it = states_.find(handle);
        return it == states_.end() ? nullptr : it->second;
    }

private:
    mutable std::mutex mutex_;
    std::intptr_t next_ = 0;
    std::unordered_map<std::intptr_t, std::shared_ptr<std::any>> states_;
};

// 全局唯一实例表。
VariantInstanceTable &variant_table() {
    static VariantInstanceTable table;
    return table;
}

// 变体类型编号映射。
std::int32_t variant_type_of(const std::any &value) {
    if (!value.has_value())
        return 0; // 空
    const auto &type = value.type();
    if (type == typeid(std::string))
        return 2; // 文本型
    if (type == typeid(bool))
        return 3; // 逻辑型
    if (type == typeid(double) || type == typeid(float))
        return 1; // 数值型
    if (type == typeid(sulang::core::DateTime))
        return 4; // 日期型
    if (type == typeid(sulang::core::ByteArray))
        return 11; // 字节集型
    if (type == typeid(std::vector<std::any>))
        return 13; // 变体型数组
    return -1; // 未知
}

// 安全取值：尝试 any_cast 转换，失败返回 fallback。
template <typename T>
T any_get(const std::any &value, T fallback) {
    try {
        return std::any_cast<T>(value);
    } catch (...) {
        return fallback;
    }
}

// 将值转为指定类型，用于 取文本/取数值/取逻辑值/取日期 的自动转换。
std::string to_text(const std::any &value) {
    if (auto s = std::any_cast<std::string>(&value)) return *s;
    if (auto b = std::any_cast<bool>(&value)) return *b ? "真" : "假";
    if (auto d = std::any_cast<double>(&value)) return std::to_string(*d);
    if (auto f = std::any_cast<float>(&value)) return std::to_string(*f);
    if (auto bi = std::any_cast<sulang::core::ByteArray>(&value)) {
        return std::string(bi->begin(), bi->end());
    }
    return "";
}

double to_number(const std::any &value) {
    if (auto d = std::any_cast<double>(&value)) return *d;
    if (auto f = std::any_cast<float>(&value)) return static_cast<double>(*f);
    if (auto n = std::any_cast<std::uint8_t>(&value)) return *n;
    if (auto n = std::any_cast<std::int16_t>(&value)) return *n;
    if (auto n = std::any_cast<std::int32_t>(&value)) return *n;
    if (auto n = std::any_cast<std::int64_t>(&value)) return static_cast<double>(*n);
    if (auto b = std::any_cast<bool>(&value)) return *b ? 1.0 : 0.0;
    if (auto s = std::any_cast<std::string>(&value)) {
        try { return std::stod(*s); } catch (...) { return 0.0; }
    }
    return 0.0;
}

bool to_bool(const std::any &value) {
    if (auto b = std::any_cast<bool>(&value)) return *b;
    if (auto d = std::any_cast<double>(&value)) return *d != 0.0;
    if (auto s = std::any_cast<std::string>(&value)) {
        const auto &text = *s;
        if (text == "真" || text == "true" || text == "1") return true;
        if (text == "假" || text == "false" || text == "0") return false;
        return !text.empty();
    }
    return false;
}

sulang::core::DateTime to_datetime(const std::any &value) {
    if (auto dt = std::any_cast<sulang::core::DateTime>(&value)) return *dt;
    return sulang::core::DateTime{};
}

sulang::core::ByteArray to_bin(const std::any &value) {
    if (auto bi = std::any_cast<sulang::core::ByteArray>(&value)) return *bi;
    if (auto s = std::any_cast<std::string>(&value)) {
        return sulang::core::ByteArray(s->begin(), s->end());
    }
    return {};
}

// 数组索引访问：index > 0 时从 vector 中取值，index == 0 时取整体。
const std::any &resolve_array_element(const std::any &value, std::int32_t index,
                                      const std::any &default_val) {
    const auto *vec = std::any_cast<std::vector<std::any>>(&value);
    if (!vec || index <= 0 || index > static_cast<std::int32_t>(vec->size()))
        return default_val;
    return (*vec)[static_cast<std::size_t>(index) - 1];
}

// 创建指定类型的空白数组。
std::any make_blank_array(std::int32_t member_type, std::int32_t count) {
    if (count < 0) return {};
    switch (member_type) {
        case 1: return std::vector<std::uint8_t>(static_cast<std::size_t>(count), 0);
        case 2: return std::vector<std::int16_t>(static_cast<std::size_t>(count), 0);
        case 3: return std::vector<std::int32_t>(static_cast<std::size_t>(count), 0);
        case 4: return std::vector<float>(static_cast<std::size_t>(count), 0.0f);
        case 5: return std::vector<double>(static_cast<std::size_t>(count), 0.0);
        case 6: return std::vector<std::string>(static_cast<std::size_t>(count), "");
        case 7: return std::vector<bool>(static_cast<std::size_t>(count), false);
        case 8: return std::vector<sulang::core::DateTime>(static_cast<std::size_t>(count), sulang::core::DateTime{});
        case 9: return std::vector<std::intptr_t>(static_cast<std::size_t>(count), 0);
        case 10: return std::vector<std::any>(static_cast<std::size_t>(count));
        default: return {};
    }
}

bool array_element_count(const std::any &value, std::int32_t &count) {
    const auto *vec = std::any_cast<std::vector<std::any>>(&value);
    if (vec) {
        count = static_cast<std::int32_t>(vec->size());
        return true;
    }
    return false;
}
} // namespace

CoreVariantHandle CoreVariantCreate() { return variant_table().Create(); }

bool CoreVariantRelease(CoreVariantHandle self) { return variant_table().Release(self); }

void CoreVariantClear(CoreVariantHandle self) {
    if (auto state = variant_table().Get(self)) *state = std::any{};
}

std::int32_t CoreVariantGetType(CoreVariantHandle self) {
    if (auto state = variant_table().Get(self)) return variant_type_of(*state);
    return 0;
}

std::int32_t CoreVariantGetElementCount(CoreVariantHandle self) {
    if (auto state = variant_table().Get(self)) {
        std::int32_t count = -1;
        if (array_element_count(*state, count)) return count;
        return -1;
    }
    return -1;
}

std::string CoreVariantGetText(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        return to_text(value);
    }
    return "";
}

double CoreVariantGetNum(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        return to_number(value);
    }
    return 0.0;
}

bool CoreVariantGetBool(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        return to_bool(value);
    }
    return false;
}

sulang::core::DateTime CoreVariantGetDateTime(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        return to_datetime(value);
    }
    return sulang::core::DateTime{};
}

CoreVariantHandle CoreVariantGetObject(CoreVariantHandle self, std::int32_t index) {
    // 对象型数据返回句柄 0 表示空对象。
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        if (auto handle = std::any_cast<std::intptr_t>(&value)) return *handle;
    }
    return 0;
}

CoreVariantHandle CoreVariantGetVariant(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        if (auto handle = std::any_cast<std::intptr_t>(&value)) return *handle;
    }
    return CoreVariantCreate();
}

bool CoreVariantSet(CoreVariantHandle self, const std::any &value, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        auto *vec = std::any_cast<std::vector<std::any>>(state.get());
        if (index > 0 && vec) {
            if (index <= static_cast<std::int32_t>(vec->size())) {
                (*vec)[static_cast<std::size_t>(index) - 1] = value;
                return true;
            }
            return false;
        }
        *state = value;
        return true;
    }
    return false;
}

bool CoreVariantCreateArray(CoreVariantHandle self, std::int32_t member_type, std::int32_t count) {
    if (auto state = variant_table().Get(self)) {
        *state = make_blank_array(member_type, count);
        return true;
    }
    return false;
}

bool CoreVariantSetType(CoreVariantHandle self, std::int32_t type) {
    if (auto state = variant_table().Get(self)) {
        *state = std::any{};
        return true;
    }
    return false;
}

sulang::core::ByteArray CoreVariantGetBin(CoreVariantHandle self, std::int32_t index) {
    if (auto state = variant_table().Get(self)) {
        const std::any &value = resolve_array_element(*state, index, *state);
        return to_bin(value);
    }
    return {};
}
