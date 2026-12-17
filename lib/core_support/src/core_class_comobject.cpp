#include "core_class_comobject.h"

#include <windows.h>
#include <oleauto.h>
#include <memory>
#include <mutex>
#include <shared_mutex>
#include <unordered_map>
#include <vector>

namespace
{
// COM 对象实例状态：持有 IDispatch 指针和最近一次错误文本。
struct ComObjectState {
    IDispatch *dispatch = nullptr;
    std::string last_error;

    ~ComObjectState() {
        if (dispatch) dispatch->Release();
    }
};

// 句柄 -> COM 对象实例状态。
class ComObjectInstanceTable {
public:
    std::intptr_t Create() {
        std::lock_guard<std::mutex> guard(mutex_);
        const std::intptr_t handle = static_cast<std::intptr_t>(++next_);
        states_[handle] = std::make_shared<ComObjectState>();
        return handle;
    }

    bool Release(std::intptr_t handle) {
        std::lock_guard<std::mutex> guard(mutex_);
        return states_.erase(handle) != 0;
    }

    std::shared_ptr<ComObjectState> Get(std::intptr_t handle) const {
        std::lock_guard<std::mutex> guard(mutex_);
        const auto it = states_.find(handle);
        return it == states_.end() ? nullptr : it->second;
    }

private:
    mutable std::mutex mutex_;
    std::intptr_t next_ = 0;
    std::unordered_map<std::intptr_t, std::shared_ptr<ComObjectState>> states_;
};

ComObjectInstanceTable &com_object_table() {
    static ComObjectInstanceTable table;
    return table;
}

// std::any -> VARIANT。
VARIANT any_to_variant(const std::any &value) {
    VARIANT result{};
    result.vt = VT_EMPTY;
    if (!value.has_value()) return result;

    const auto &type = value.type();
    if (auto s = std::any_cast<std::string>(&value)) {
        result.vt = VT_BSTR;
        // UTF-8 -> UTF-16 转换后用 SysAllocString，避免逐字节展开为 WCHAR 损坏多字节字符。
        if (!s->empty()) {
            const int wide_size = MultiByteToWideChar(CP_UTF8, 0, s->data(),
                                                      static_cast<int>(s->size()), nullptr, 0);
            if (wide_size > 0) {
                std::wstring wide_buf(static_cast<std::size_t>(wide_size), L'\0');
                MultiByteToWideChar(CP_UTF8, 0, s->data(), static_cast<int>(s->size()),
                                    wide_buf.data(), wide_size);
                result.bstrVal = SysAllocString(wide_buf.c_str());
            }
        } else {
            result.bstrVal = SysAllocString(L"");
        }
    } else if (auto d = std::any_cast<double>(&value)) {
        result.vt = VT_R8;
        result.dblVal = *d;
    } else if (auto b = std::any_cast<bool>(&value)) {
        result.vt = VT_BOOL;
        result.boolVal = *b ? VARIANT_TRUE : VARIANT_FALSE;
    } else if (auto bi = std::any_cast<sulang::core::ByteArray>(&value)) {
        result.vt = VT_ARRAY | VT_UI1;
        SAFEARRAYBOUND bound{static_cast<ULONG>(bi->size()), 0};
        result.parray = SafeArrayCreate(VT_UI1, 1, &bound);
        if (result.parray && !bi->empty()) {
            void *data = nullptr;
            if (SUCCEEDED(SafeArrayAccessData(result.parray, &data))) {
                std::memcpy(data, bi->data(), bi->size());
                SafeArrayUnaccessData(result.parray);
            }
        }
    }
    return result;
}

// VARIANT -> std::any。
std::any variant_to_any(const VARIANT &value) {
    switch (value.vt) {
        case VT_EMPTY:
        case VT_NULL:
            return std::any{};
        case VT_BSTR:
            if (value.bstrVal) {
                // BSTR -> UTF-8 转换，避免返回空文本。
                const int utf8_size = WideCharToMultiByte(CP_UTF8, 0, value.bstrVal,
                                                          static_cast<int>(SysStringLen(value.bstrVal)),
                                                          nullptr, 0, nullptr, nullptr);
                if (utf8_size > 0) {
                    std::string utf8_buf(static_cast<std::size_t>(utf8_size), '\0');
                    WideCharToMultiByte(CP_UTF8, 0, value.bstrVal,
                                      static_cast<int>(SysStringLen(value.bstrVal)),
                                      utf8_buf.data(), utf8_size, nullptr, nullptr);
                    return std::any{std::move(utf8_buf)};
                }
            }
            return std::any{std::string{}};
        case VT_DISPATCH:
            // IDispatch 指针转为句柄，供对象型属性/方法返回。
            if (value.pdispVal) {
                return std::any{static_cast<std::intptr_t>(reinterpret_cast<std::intptr_t>(value.pdispVal))};
            }
            return std::any{};
        case VT_R8:
            return std::any{value.dblVal};
        case VT_I4:
            return std::any{static_cast<std::int32_t>(value.lVal)};
        case VT_BOOL:
            return std::any{value.boolVal == VARIANT_TRUE};
        default:
            return std::any{};
    }
}

// std::wstring 转换辅助。
std::wstring wide(const std::string &value) {
    if (value.empty()) return {};
    const int size = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (size <= 0) return {};
    std::wstring result(static_cast<std::size_t>(size), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size);
    return result;
}

std::string utf8(const std::wstring &value) {
    if (value.empty()) return {};
    const int size = WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (size <= 0) return {};
    std::string result(static_cast<std::size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size, nullptr, nullptr);
    return result;
}

// DISPPARAMS 构建辅助。
void build_disp_params(const std::vector<std::any> &args, DISPPARAMS &params, std::vector<VARIANT> &variants) {
    variants.resize(args.size());
    params.cArgs = static_cast<UINT>(args.size());
    params.rgvarg = args.empty() ? nullptr : variants.data();
    for (std::size_t i = 0; i < args.size(); ++i) {
        // DISPPARAMS 参数按逆序排列。
        variants[args.size() - 1 - i] = any_to_variant(args[i]);
    }
    params.cNamedArgs = 0;
    params.rgdispidNamedArgs = nullptr;
}

// IDispatch 调用辅助：执行 GetProperty 或 RunMethod。
HRESULT invoke_dispatch(IDispatch *dispatch, const std::wstring &name,
                         DISPID dispid, bool is_method,
                         const std::vector<std::any> &args,
                         VARIANT *result) {
    OLECHAR *name_ole = const_cast<OLECHAR *>(name.c_str());
    DISPID named = DISPID_PROPERTYPUT;
    DISPPARAMS params{};
    std::vector<VARIANT> variants;
    build_disp_params(args, params, variants);

    EXCEPINFO excep{};
    UINT arg_err = 0;
    const HRESULT hr = dispatch->Invoke(dispid, IID_NULL, LOCALE_USER_DEFAULT,
                                        is_method ? DISPATCH_METHOD : DISPATCH_PROPERTYGET,
                                        &params, result, &excep, &arg_err);
    if (FAILED(hr)) {
        return hr;
    }
    return S_OK;
}

// 查找 DISPID。
HRESULT get_dispid(IDispatch *dispatch, const std::wstring &name, DISPID *dispid) {
    OLECHAR *name_ole = const_cast<OLECHAR *>(name.c_str());
    return dispatch->GetIDsOfNames(IID_NULL, &name_ole, 1, LOCALE_USER_DEFAULT, dispid);
}

// 释放 VARIANT。
void clear_variant(VARIANT *v) {
    if (v->vt == VT_BSTR && v->bstrVal) {
        SysFreeString(v->bstrVal);
    } else if ((v->vt & VT_ARRAY) && v->parray) {
        SafeArrayDestroy(v->parray);
    }
    VariantInit(v);
}

// 设置最近错误。
void set_last_error(std::shared_ptr<ComObjectState> state, HRESULT hr) {
    if (!state) return;
    wchar_t message[512]{};
    FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
                   nullptr, static_cast<DWORD>(hr), 0, message, 512, nullptr);
    state->last_error = *message ? utf8(message) : "COM 错误 " + std::to_string(hr);
}
} // namespace

CoreComObjectHandle CoreComObjectCreate() { return com_object_table().Create(); }

bool CoreComObjectRelease(CoreComObjectHandle self) { return com_object_table().Release(self); }

bool CoreComObjectCreateInstance(CoreComObjectHandle self, const std::string &type, const std::string &type_lib_file) {
    (void)type_lib_file;
    auto state = com_object_table().Get(self);
    if (!state) return false;

    // 释放旧对象。
    if (state->dispatch) {
        state->dispatch->Release();
        state->dispatch = nullptr;
    }

    HRESULT hr = S_OK;
    CLSID clsid{};
    const std::wstring wtype = wide(type);
    OLECHAR *wtype_ole = const_cast<OLECHAR *>(wtype.c_str());

    // 尝试从字符串解析 CLSID。
    hr = CLSIDFromString(wtype_ole, &clsid);
    if (FAILED(hr)) {
        // 回退到 CLSIDFromProgID。
        hr = CLSIDFromProgID(wtype_ole, &clsid);
    }
    if (FAILED(hr)) {
        state->last_error = "无法获取 COM 类标识符";
        return false;
    }

    hr = CoCreateInstance(clsid, nullptr, CLSCTX_ALL, IID_IDispatch, reinterpret_cast<void **>(&state->dispatch));
    if (FAILED(hr)) {
        state->last_error = "无法创建 COM 对象";
        return false;
    }
    state->last_error.clear();
    return true;
}

bool CoreComObjectGet(CoreComObjectHandle self, const std::string &type) {
    auto state = com_object_table().Get(self);
    if (!state) return false;

    if (state->dispatch) {
        state->dispatch->Release();
        state->dispatch = nullptr;
    }

    HRESULT hr = S_OK;
    CLSID clsid{};
    IUnknown *unknown = nullptr;
    const std::wstring wtype = wide(type);
    OLECHAR *wtype_ole = const_cast<OLECHAR *>(wtype.c_str());

    hr = CLSIDFromProgID(wtype_ole, &clsid);
    if (FAILED(hr)) {
        state->last_error = "无法获取 COM 类标识符";
        return false;
    }

    hr = GetActiveObject(clsid, nullptr, &unknown);
    if (FAILED(hr) || !unknown) {
        state->last_error = "无法获取活动的 COM 对象";
        return false;
    }

    hr = unknown->QueryInterface(IID_IDispatch, reinterpret_cast<void **>(&state->dispatch));
    unknown->Release();
    if (FAILED(hr)) {
        state->last_error = "无法获取 IDispatch 接口";
        return false;
    }
    state->last_error.clear();
    return true;
}

void CoreComObjectClear(CoreComObjectHandle self) {
    auto state = com_object_table().Get(self);
    if (state && state->dispatch) {
        state->dispatch->Release();
        state->dispatch = nullptr;
    }
}

bool CoreComObjectIsEmpty(CoreComObjectHandle self) {
    auto state = com_object_table().Get(self);
    return !state || !state->dispatch;
}

bool CoreComObjectIsEqual(CoreComObjectHandle self, CoreComObjectHandle other) {
    auto a = com_object_table().Get(self);
    auto b = com_object_table().Get(other);
    if (!a || !b) return false;
    return a->dispatch == b->dispatch;
}

std::any CoreComObjectGetProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto state = com_object_table().Get(self);
    if (!state || !state->dispatch) return std::any{};

    DISPID dispid{};
    const std::wstring wname = wide(name);
    HRESULT hr = get_dispid(state->dispatch, wname, &dispid);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        return std::any{};
    }

    VARIANT result{};
    VariantInit(&result);
    hr = invoke_dispatch(state->dispatch, wname, dispid, false, args, &result);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        clear_variant(&result);
        return std::any{};
    }
    state->last_error.clear();
    std::any out = variant_to_any(result);
    clear_variant(&result);
    return out;
}

std::string CoreComObjectGetTextProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectGetProperty(self, name, args);
    if (auto s = std::any_cast<std::string>(&value)) return *s;
    return "";
}

double CoreComObjectGetNumProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectGetProperty(self, name, args);
    if (auto d = std::any_cast<double>(&value)) return *d;
    return 0.0;
}

bool CoreComObjectGetBoolProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectGetProperty(self, name, args);
    if (auto b = std::any_cast<bool>(&value)) return *b;
    return false;
}

sulang::core::DateTime CoreComObjectGetDateProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectGetProperty(self, name, args);
    if (auto dt = std::any_cast<sulang::core::DateTime>(&value)) return *dt;
    return sulang::core::DateTime{};
}

bool CoreComObjectSetProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto state = com_object_table().Get(self);
    if (!state || !state->dispatch || args.empty()) return false;

    DISPID dispid{};
    const std::wstring wname = wide(name);
    HRESULT hr = get_dispid(state->dispatch, wname, &dispid);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        return false;
    }

    // 最后一个参数是属性值。
    std::vector<std::any> invoke_args(args.begin(), args.end() - 1);
    const std::any &prop_value = args.back();

    DISPPARAMS params{};
    std::vector<VARIANT> variants;
    VARIANT value = any_to_variant(prop_value);
    variants.push_back(value);
    // 属性PUT 需要 DISPID_PROPERTYPUT。
    DISPID put_id = DISPID_PROPERTYPUT;
    variants.resize(2);
    params.cArgs = 1;
    params.rgvarg = variants.data();
    params.cNamedArgs = 1;
    params.rgdispidNamedArgs = &put_id;

    EXCEPINFO excep{};
    UINT arg_err = 0;
    hr = state->dispatch->Invoke(dispid, IID_NULL, LOCALE_USER_DEFAULT,
                                DISPATCH_PROPERTYPUT, &params, nullptr, &excep, &arg_err);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        clear_variant(&variants[0]);
        return false;
    }
    clear_variant(&variants[0]);
    state->last_error.clear();
    return true;
}

void CoreComObjectRunMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto state = com_object_table().Get(self);
    if (!state || !state->dispatch) return;

    DISPID dispid{};
    const std::wstring wname = wide(name);
    HRESULT hr = get_dispid(state->dispatch, wname, &dispid);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        return;
    }

    VARIANT result{};
    VariantInit(&result);
    hr = invoke_dispatch(state->dispatch, wname, dispid, true, args, &result);
    if (FAILED(hr)) {
        set_last_error(state, hr);
    } else {
        state->last_error.clear();
    }
    clear_variant(&result);
}

std::any CoreComObjectRunVariantMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto state = com_object_table().Get(self);
    if (!state || !state->dispatch) return std::any{};

    DISPID dispid{};
    const std::wstring wname = wide(name);
    HRESULT hr = get_dispid(state->dispatch, wname, &dispid);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        return std::any{};
    }

    VARIANT result{};
    VariantInit(&result);
    hr = invoke_dispatch(state->dispatch, wname, dispid, true, args, &result);
    if (FAILED(hr)) {
        set_last_error(state, hr);
        clear_variant(&result);
        return std::any{};
    }
    state->last_error.clear();
    std::any out = variant_to_any(result);
    clear_variant(&result);
    return out;
}

std::string CoreComObjectRunTextMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectRunVariantMethod(self, name, args);
    if (auto s = std::any_cast<std::string>(&value)) return *s;
    return "";
}

double CoreComObjectRunNumMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectRunVariantMethod(self, name, args);
    if (auto d = std::any_cast<double>(&value)) return *d;
    return 0.0;
}

bool CoreComObjectRunBoolMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectRunVariantMethod(self, name, args);
    if (auto b = std::any_cast<bool>(&value)) return *b;
    return false;
}

sulang::core::DateTime CoreComObjectRunDateMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectRunVariantMethod(self, name, args);
    if (auto dt = std::any_cast<sulang::core::DateTime>(&value)) return *dt;
    return sulang::core::DateTime{};
}

std::string CoreComObjectGetErrorText(CoreComObjectHandle self) {
    auto state = com_object_table().Get(self);
    if (!state) return "";
    return state->last_error;
}

bool CoreComObjectQueryInterface(CoreComObjectHandle self, const std::any &obj, const std::string &guid) {
    (void)self;
    (void)guid;
    // 简化实现：仅支持同一实例表的句柄查询。
    if (auto handle = std::any_cast<std::intptr_t>(&obj)) {
        return com_object_table().Get(*handle) != nullptr;
    }
    return false;
}

CoreComObjectHandle CoreComObjectGetObjectProperty(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto state = com_object_table().Get(self);
    if (!state || !state->dispatch) return 0;
    // 对象型属性返回新实例句柄。
    CoreComObjectHandle result = com_object_table().Create();
    auto result_state = com_object_table().Get(result);
    if (result_state && state->dispatch) {
        result_state->dispatch = state->dispatch;
        state->dispatch->AddRef();
    }
    return result;
}

CoreComObjectHandle CoreComObjectRunObjectMethod(CoreComObjectHandle self, const std::string &name, const std::vector<std::any> &args) {
    auto value = CoreComObjectRunVariantMethod(self, name, args);
    if (auto handle = std::any_cast<std::intptr_t>(&value)) return *handle;
    return com_object_table().Create();
}

bool CoreComObjectCreatePicDispObj(CoreComObjectHandle self, const sulang::core::ByteArray &pic_data) {
    (void)self;
    (void)pic_data;
    // 需要 GDI+ 或 StdPicture API 创建图片对象；返回 false 表示未实现。
    return false;
}

bool CoreComObjectCreateFontDispObj(CoreComObjectHandle self, const std::any &font_data) {
    (void)self;
    (void)font_data;
    // 需要 GDI 或 CreateFont API 创建字体对象；返回 false 表示未实现。
    return false;
}

sulang::core::ByteArray CoreComObjectGetPic(CoreComObjectHandle self) {
    (void)self;
    return {};
}

std::any CoreComObjectGetFont(CoreComObjectHandle self) {
    (void)self;
    return std::any{};
}

void CoreComObjectViewObjInf(CoreComObjectHandle self) {
    auto state = com_object_table().Get(self);
    if (!state) return;
    state->last_error = "查看功能需要调试版本支持";
}
