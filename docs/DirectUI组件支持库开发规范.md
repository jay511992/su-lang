# DirectUI 组件支持库开发规范

SuLang IDE 的窗口后端已全量迁移到 **duilib 官方仓库**（`third_party/duilib`），不再包含 MFC/ATL 后端。
组件支持库负责向 IDE 声明组件元数据，并在需要时提供自定义控件实现；设计器预览仍使用 Qt，与运行时后端无关。

## 1. 支持库清单

清单文件为 `库目录/库名.sulib`（JSON）。组件库关键字段：

| 字段 | 说明 |
| --- | --- |
| `id` / `version` | 稳定模块 ID 与语义化版本 |
| `kind` | 组件库使用 `component` |
| `capabilities` | 必须包含 `dui_components` |
| `component_mode` | `metadata`、`source`、`static` 或 `dynamic` |
| `headers` | 组件头文件，IDE 从中解析组件元数据 |
| `sources` | `source` 模式必填，随宿主工程一起编译 |
| `include_dirs` | 相对库目录的头文件搜索路径 |
| `dependencies` | 依赖模块，组件库通常依赖 `sulang-dui-sdk` |
| `component_runtime` | `dynamic` 模式必填，DLL 路径 |
| `component_entry` | 动态库入口，默认 `SuDuiGetComponentApi` |

| component_mode | 适用场景 | 运行方式 |
| --- | --- | --- |
| `metadata` | 由 duilib 或 SDK 工厂创建 | 只提供元数据，由 XML 布局创建控件；内置组件使用此模式 |
| `source` | 自定义 `CControlUI` 派生控件 | 源码随宿主编译，生成器用 C++ 创建控件 |
| `static` | 预编译静态库组件 | 链接 `.lib`，创建方式与 `source` 相同 |
| `dynamic` | 独立 DLL 组件 | 通过稳定 C ABI 创建与销毁控件 |

## 2. 组件元数据契约

元数据写在组件头文件的注释与接口宏中，**`@dui_event` 等组件级注释位于类声明之前**。

```cpp
#pragma once
#include <dui_component_sdk.h>

// @component sample_button
// @name 示例按钮
// @description 演示自定义 DirectUI 控件。
// @name_prefix 示例按钮
// @default_text "示例按钮"
// @default_size 120 36
// @preview QPushButton "示例按钮"
// @dui_create code
// @dui_event sample_activated click sender
class CSuSampleButton final : public sulang::dui::ComponentControl<DuiLib::CButtonUI> {
    // 属性、方法、事件声明宏……
};
```

| 元数据 | 含义 |
| --- | --- |
| `@dui_create xml` | 控件由 `SuDuiWindow.xml` 创建，必须同时声明 `@dui_control` |
| `@dui_create code` | 控件由支持库 C++ 类创建，类名取自 C++ 类声明 |
| `@dui_control Button` | duilib 控件标签，如 `Label`、`Button`、`Edit`、`CheckBox`、`Option`、`Combo`、`List` |
| `@dui_style …` | 追加到 XML 控件的属性片段，例如 `multiline="true"`；仅允许安全字符 |
| `@dui_event <事件key> <Notify类型> <参数生成器>` | 把 duilib `Notify` 映射到 SuLang 事件 |

参数生成器包括 `none`（空参数）、`integer`（整数）、`rectangle`（矩形四边坐标），以及兼容用的 `sender`（控件名）、`text`（控件文本）、`selection`（选中索引与文本）。
常用 Notify 类型：`click`、`textchanged`、`itemselect`；`setfocus`/`killfocus`/`buttondown` 等全部走控件事件通道（见 §7.3）。

### 公共接口继承

用 `@component_base` 标记公共接口基类，在类体内声明共享属性、方法和事件，在类前登记对应的 `@dui_event`。组件通过 C++ `public` 继承取得这些接口。基类头文件与组件头文件一并列入 `.sulib` 的 `headers` 和 `files`。加载器扫描完清单再解析继承关系，展开结果供设计器、支持库详情和代码生成使用。

同一祖先的接口只注册一次。循环继承、重复接口和无效事件路由会报告声明错误。默认事件可以通过 `@default_event` 指定，支持引用继承来的事件。

内置声明示例见 `lib/dui_controls/include/component_interfaces.h`。`SuComponent` 提供通用属性，`SuVisualComponent` 提供显示状态、显示和隐藏方法以及共用交互事件，`SuTabFocus` 提供键盘停留属性。编辑框、列表、选项控件和数值控件还可复用各自的公共接口。共享事件的中文名称、参数和通知路由应一致，滑块条和滚动条的「位置被改变」分别保留各自的路由。

## 3. 属性、方法与事件声明

```cpp
// @name 标题
// @type 文本型
// @default "按钮"
// @group 基本
SULANG_DUI_PROPERTY(text);

// @name 设置强调色
// @param_name value 颜色
// @param_type value 文本型
// @param value 新的强调色
SULANG_DUI_METHOD(set_accent, value);

// @name 被单击
// @param_name sender 发送者
// @param_type sender 文本型
// @param sender 触发事件的控件名称
SULANG_DUI_EVENT(click, sender);
```

- 属性默认值决定设计器初始属性；`text` 属性与组件主文本字段绑定。
- `@runtime_only true` 用于仅在业务代码中读写的属性。此属性不声明 `@default`，设计器和生成器均不应用设计初值。
- `@repeat_last_parameter true` 可声明方法的末参数允许重复。调用校验对每次传入的值使用末参数的数据类型及传递方式。
- 事件参数必须与 `@dui_event` 的参数生成器一致：`selection` 对应 `index`（整数型）与 `text`（文本型）。
- 宏只提供解析锚点，不生成 C++ 成员；实际行为由 SDK 或组件类实现。

## 4. DUI SDK 运行时接口

`lib/dui_sdk/include/dui_component_sdk.h` 提供：

| 接口 | 用途 |
| --- | --- |
| `sulang::dui::set_property_json(control, name, value_json)` | 通用属性适配：文本、颜色、字体、可见性、选中项、列表项、图片等 |
| `sulang::dui::call_method_json(control, name, args, result, size)` | 通用方法：焦点、显示隐藏、模拟点击、清空、全选等 |
| `sulang::dui::event_arguments_json(msg, kind)` | 按参数生成器产生事件 JSON 数组 |
| `sulang::dui::EventArguments` | 宿主侧按清单参数顺序读取事件 JSON |
| `sulang::dui::ComponentControl<Base>` | 自定义控件基类，提供属性/方法分发与 `emit_event` |

自定义控件示例（完整模板见 `templates/dui_component_library`）：

```cpp
void CSuSampleButton::DoEvent(DuiLib::TEventUI& event) {
    if (event.Type == DuiLib::UIEVENT_BUTTONUP) {
        const std::string args = "[" + sulang::dui::json_string_value(GetName().GetData()) + "]";
        emit_event("sample_activated", args.c_str());
    }
    DuiLib::CButtonUI::DoEvent(event);
}
```

## 5. 动态组件 C ABI

跨 DLL 边界只使用 C ABI，字符串一律 UTF-8：

```cpp
SuDuiComponentHandle create(const char* key, DuiLib::CPaintManagerUI* manager);
int32_t set_bounds(handle, x, y, width, height);
int32_t set_property(handle, name, value_json);
int32_t call_method(handle, name, args_json, result, result_size);
int32_t set_event_sink(handle, sink, user_data);
void destroy(handle);
```

- `SuDuiComponentHandle` 即 `DuiLib::CControlUI*`，控件由组件库创建并加入宿主容器。
- 事件通过 `SuDuiComponentEventSinkV1` 回调，参数为 JSON 数组。
- 导出 `SuDuiGetComponentApi`，宿主校验 `abi_version == SULANG_DUI_COMPONENT_ABI_VERSION`。

## 6. 编译与发布约束

- duilib 源码为 GBK，独立编译（C++17），**不得**添加 `/utf-8`；SuLang 生成代码使用 UTF-8 + `/utf-8`。
- 全工程定义 `UNICODE`、`_UNICODE`、`UILIB_STATIC`、`_HAS_STD_BYTE=0`、`_CRT_SECURE_NO_WARNINGS`、`_WIN32_WINNT=0x0601`。
- 宿主编译使用 `/wd4828`，避免 duilib GBK 头文件在 UTF-8 编译单元中产生警告噪音。
- 生成程序静态链接 duilib 与 CRT。窗体 XML 由 `SuDuiResources.rc` 以 **RCDATA** 资源编入 EXE（资源 ID 见 `SuDuiResources.h` 的 `SU_DUI_WINDOW_XML_ID`），单文件 EXE 即可独立运行；同目录 `SuDuiWindow.xml` 仍会发布一份，仅供设计期替换布局，资源缺失时程序回退加载它。图片框图片同样编入 EXE（自定义字符串类型 `SUIMAGE`，资源名 `SU_PIC_<摘要>`，生成代码值 `res='SU_PIC_x' restype='SUIMAGE'`），不再随 EXE 旁发布图片文件；`.rc` 里类型名不能加引号，否则引号会进入类型名导致 `FindResource` 失败。
- 资源类型必须是 `RT_RCDATA`（数值 10）：`rc.exe` 的 `RCDATA` 关键字生成数值类型，`CDialogBuilder::Create` 传字符串 `"RCDATA"` 时 `FindResource` 查不到该资源。
- duilib 的 Flash、ActiveX、WebBrowser 已裁剪，组件不得依赖 ATL/MFC。

## 7. 内置组件矩阵

内置十四类组件通过 `metadata` 清单注册。DUI SDK 提供原生控件适配和默认皮肤。

| 组件 | duilib 控件 | 属性 | 方法 | 事件 |
| --- | --- | --- | --- | --- |
| 标签 | `Label` | text、visible、enabled、字体五项、text_color、background_color、alignment | set_focus、show、hide | 交互十项（见下）、无 click（`CLabelUI` 不发 click） |
| 按钮 | `Button` | text、visible、enabled、字体五项、text_color、background_color、alignment | set_focus、show、hide、click | click（被单击）+ 交互十项 |
| 单行编辑 | `Edit` | text、visible、enabled、字体五项、text_color、background_color、read_only、password | set_focus、show、hide、clear、select_all | text_changed + 交互十项 |
| 多行编辑 | `RichEdit` | text、visible、enabled、字体五项、text_color、background_color、alignment、read_only | set_focus、show、hide、clear、select_all | text_changed + 交互十项 |
| 复选框 | `CheckBox` | text、visible、enabled、字体五项、text_color、background_color、checked | set_focus、show、hide、toggle | click + 交互十项 |
| 单选框 | `Option` | text、visible、enabled、字体五项、text_color、background_color、group、checked | set_focus、show、hide、toggle | click + 交互十项 |
| 组合框 | `Combo` | visible、enabled、background_color、items、current_index | set_focus、show、hide、clear | selection_changed（index、text）+ 交互十项 |
| 列表 | `List` | visible、enabled、background_color、items、current_index | set_focus、show、hide、clear | selection_changed（index、text）+ 交互十项 |
| 图片 | `Label` + `bkimage` | text、visible、enabled、字体五项、text_color、background_color、alignment、image | set_focus、show、hide、clear_image | 交互十项、无 click（`CLabelUI` 不发 click） |
| 进度条 | `Progress` | minimum、maximum、value、orientation、draw_mode、fill_color、background_color、visible、enabled | show、hide | 交互十项 |
| 滑块条 | `Slider` | minimum、maximum、value、orientation、line_step、background_color、visible、enabled | set_focus、show、hide | position_changed（位置被改变，无参数）及交互十项 |
| 横向滚动条、纵向滚动条 | `ScrollBar` | minimum、maximum、value、line_step、page_step、track_drag、background_color、visible、enabled | show、hide | position_changed（位置被改变，无参数）及交互十项 |
| 分组框 | `SuGroupBox` | text、alignment、字体五项、text_color、background_color、visible、enabled | show、hide | 交互十项 |

交互十项：`mouse_left_down`（鼠标左键被按下）、`mouse_left_up`（鼠标左键被放开）、`double_click`（被双击）、`mouse_right_down`（鼠标右键被按下）、`mouse_right_up`（鼠标右键被放开）、`mouse_move`（鼠标位置被移动）、`focus_in`（获得焦点）、`focus_out`（失去焦点）、`key_down`（按下某键）、`key_up`（放开某键）。

进度条、滑块条和滚动条的「最小位置」「最大位置」「位置」可以在速语言代码中直接读写，例如 `进度条1.位置 = 滑块条1.位置`。进度条方向 `0` 为横向、`1` 为纵向，显示方式 `0` 为分块、`1` 为连续。滑块和滚动条的位置改变事件通过 duilib 的 `valuechanged` 和 `scroll` 通知触发。分组框已支持标题和边框，可把控件布置在框内，目前框内的控件仍按窗体客户区坐标独立布局。

已移除的接口及原因：

| 接口 | 原因 |
| --- | --- |
| 所有组件的 `tab_stop` | duilib 的 Tab 顺序由 `GetControlFlags()` 决定，`SetAttribute("tabstop")` 无效 |
| 标签、图片的 `click` | `CLabelUI` 不发送 click 通知（只有 `CButtonUI` 系发送）；鼠标动作改用交互十项覆盖 |
| 组合框、列表的字体五项与 `text_color` | 文字由条目统一绘制：`CComboUI::PaintText` 调条目的 `DrawItemText`（只认 `itemfont`/`itemtextcolor`），`CListUI` 同理只认 `item*` 属性，`CControlUI` 基类没有 `font`/`textcolor` 处理分支，控件级设置运行时完全无效 |
| 单行编辑的 `alignment` | `CEditUI` 的 `SetAttribute` 不处理 `align` |
| 多行编辑的 `Edit` + `multiline` | `CEditUI` 不支持多行；改用 `RichEdit`（原生支持多行、align、readonly） |

`clear` 方法对 Combo/List 执行 `RemoveAll()`（清空条目），对文本类控件清空文本；`select_all` 同时支持 `CEditUI` 与 `CRichEditUI`。

### 7.1 XML 布局与窗口显示约定

生成器（`compiler/dui_generator.py`）遵循下列 duilib 语义，缺失任一条都会出现"窗口空白/控件不显示"：

| 约定 | 生成器实现 | 依据 |
| --- | --- | --- |
| 根控件尺寸同步 | `WM_CREATE` 中 `::GetClientRect` + `root->SetPos(rcClient)`；`WM_SIZE` 中 `SetPos(0,0,LOWORD,HWORD)` | `CPaintManagerUI::MessageHandler` 的 `WM_SIZE`（`Core/UIManager.cpp:1113`）只调用 `m_pRoot->NeedUpdate()`，从不给根控件设置尺寸 |
| 控件绝对定位 | 每个控件 XML 声明 `float="true"` 与 `pos="x,y,x+w,y+h"`，并在 `InitializeComponents` 里 `SetPos(RECT{...})` 兜底 | `CContainerUI::SetPos`（`Core/UIContainer.cpp:622`）会把**非 float** 子控件强制拉伸到父区域；`pos` 属性只写 `m_cXY`/`m_cxyFixed`（`Core/UIControl.cpp:894`），非 float 时不参与定位；float 控件走 `SetFloatPos`，按 `GetFixedXY`+`GetFixedWidth/Height` 绝对定位 |
| 窗口真正可见 | `frame.ShowWindow(true, true)` | `CWindowWnd::ShowWindow`（`Core/UIBase.cpp:282`）在 `bTakeFocus=false` 时使用 `SW_SHOWNOACTIVATE`，窗口不会置上 `WS_VISIBLE` |
| 单一根容器 | `<Window>` 下放一个非 float 的 `<Container name="su_root_container">` 承载全部控件 | `CDialogBuilder` 只需要一个容器挂载子控件；容器由根控件拉伸到客户区，子控件再按自身 `float` 定位 |
| `SetPos` 签名 | 一律构造 `RECT` 传给 `SetPos(rc)` | `CControlUI` 只有 `SetPos(RECT rc, bool bNeedInvalidate = true)`（`Core/UIControl.h:72`），没有四参数重载 |
| 窗体 XML 资源化 | `SuDuiResources.rc` 把 `SuDuiWindow.xml` 打成 `RCDATA`（ID 9001），`WM_CREATE` 里 `builder.Create(STRINGorID(MAKEINTRESOURCE(id)), RT_RCDATA, ...)`，失败回退 `_T("SuDuiWindow.xml")` | `CDialogBuilder::Create`（`Core/UIDlgBuilder.cpp:16-35`）只有 `HIWORD(m_lpstr) == NULL`（即整数 ID）时才走 `FindResource`；字符串会被当作文件路径。`LoadFromMem` 默认 `XMLFILE_ENCODING_UTF8`（`Core/UIMarkup.h:27`），与文件加载编码行为一致 |

### 7.2 设计器事件绑定与命名

窗体设计器属性面板的「事件」是底部一个**裸下拉框**（`QComboBox`，`ui/form_property_editor.py` 的 `self.event_binding`）：无标签、无分组框，直接挂在面板顶层布局、滚动区下方，滚动属性列表时始终固定可见；面板也不再列出组件方法行。

| 环节 | 实现 | 说明 |
| --- | --- | --- |
| 位置 | `self.event_binding` 直接 `_main_layout.addWidget` | 滚动区下方常驻；不随属性滚动，不并入滚动内容 |
| 常驻策略 | 始终可见且 `setEnabled(True)` | 选中窗体时列出 13 项窗口事件，选中组件时列出该组件事件；二者都不为空，下拉不会空白/灰显 |
| 下拉来源 | 组件：`COMPONENT_DEFINITION_BY_KEY[kind].events`；窗体：`model/form_events.py::form_event_keys` | 组件取自支持库头文件登记的事件 key，窗体参考 `支持库/界面组件支持库/窗口.txt` 的 13 项 |
| 中文显示名 | `event_display_name` / `form_event_display_name` | 组件名由 `ModuleLoader` 扫描 `// @name` 注册，窗体名在 `_FORM_EVENTS` 静态登记；未登记时回退 key |
| 勾标记 | `_sync_event_combo` | 已绑定事件项加 `✔` 前缀并附处理函数名，如 `✔ 被单击（_按钮3_被单击）`、`✔ 创建完毕（_主窗口_创建完毕）`；未绑定项用全角空格占位保持对齐 |
| 触发信号 | `QComboBox.activated[int]` | 单事件组件（按钮）只有一项，`currentIndexChanged` 不会因重复点选而发出；`activated` 只在用户交互时发出，程序化刷新不受影响 |
| 子程序命名 | `state/form_editor.py::create_event_handler` | `_{组件名}_{事件中文名}`，例 `_按钮3_被单击`；窗体用 `_{窗体名}_{事件中文名}`，例 `_主窗口_创建完毕`；名称非法回退 `_组件_事件`/`_窗口_事件`，重名加 `_2` |
| 选中后的动作 | `event_handler_requested` → `main_window._create_component_event_handler` → `_create_form_event_handler` | 已存在则跳转到该子程序；不存在则创建并跳转，状态栏提示绑定结果；窗体与组件共用同一入口 |
| 生成器路由 | `compiler/dui_generator.py::_form_event_targets` + `_render_handle_message` | 窗体事件按 key 注入 `SuDuiApplication.cpp` 的 `WM_CREATE`（创建完毕）、`WM_CLOSE`（可否被关闭/窗口可否被关闭）、`WM_DESTROY`（将被销毁）、`WM_MOVE`（位置被改变）、`WM_SIZE`（尺寸被改变）、`WM_ACTIVATE`（被激活/被取消激活/首次激活）、`WM_SHOWWINDOW`（被显示/被隐藏）；未绑定的 key 不生成任何代码 |
| 解绑清理 | `_prune_handler` | 解除绑定/删除组件时，只清理「`_` 开头且至少两段（`_组件名_事件名`）、无语句、无变量、无其它引用」的自动子程序；`_启动子程序` 这类单段名称不受影响。`clear_event_handler` 同时支持组件与窗体 |

### 7.3 组件交互事件的双通道：Notify 与 DoEvent

`click`、`textchanged`、`itemselect`、`valuechanged` 和 `scroll` 走 duilib 的 Notify 通道。鼠标、焦点和键盘的通用交互走 `TEventUI`，由 SDK 在 DoEvent 中转发：

| 通道 | 事件 | 链路 |
| --- | --- | --- |
| Notify | `click`、`text_changed`、`selection_changed` | duilib `SendNotify` → `SuFrame::Notify` → 事件子程序 |
| DoEvent | 交互十项 | `ComponentControl<T>::DoEvent` → `dispatch_control_event` → C ABI sink → `SuFrame::OnComponentEvent` → 按 `strcmp(eventKey)` 分发 |

| 事件 key | duilib 来源 | 备注 |
| --- | --- | --- |
| `mouse_left_down` | `UIEVENT_BUTTONDOWN` | `CPaintManagerUI` 在 `WM_LBUTTONDOWN` 里先 `SetFocus` 再派发 |
| `mouse_left_up` | `UIEVENT_BUTTONUP` | |
| `double_click` | `UIEVENT_DBLCLICK` | 类样式含 `CS_DBLCLKS` |
| `mouse_right_down` | `UIEVENT_RBUTTONDOWN` | |
| `mouse_right_up` | `UIEVENT_CONTEXTMENU` | duilib 不派发 `WM_RBUTTONUP`；按住右键移出控件再放开不会触发 |
| `mouse_move` | `UIEVENT_MOUSEMOVE` | 鼠标禁用时不转发 |
| `focus_in` / `focus_out` | `UIEVENT_SETFOCUS` / `UIEVENT_KILLFOCUS` | `CPaintManagerUI::SetFocus` 通过 `CControlUI::Event` → `DoEvent` 派发，控件被点击或 `set_focus` 方法调用时触发 |
| `key_down` / `key_up` | `UIEVENT_KEYDOWN` / `UIEVENT_KEYUP` | 只发给焦点控件，内置组件不附带参数 |

**统一挂接点**：`ComponentEventSource` 是非模板基类，只保存 sink 与 user data；`ComponentControl<T>` 继承它并实现事件转发。`attach_event_sink` 用 `dynamic_cast<ComponentEventSource*>` 挂接，不再局限于按钮类型。

**工厂覆盖**：`ControlFactory` 处理 `Label`、`Button`、`Edit`、`RichEdit`、`CheckBox`、`Option`、`Combo`、`List`、`Progress`、`Slider`、`ScrollBar` 和 `SuGroupBox`。需要 SDK 皮肤的组件即使没有绑定事件也经过工厂。`_xml_event_components` 为绑定 UIEVENT 的控件生成 `attach_event_sink()`。`_render_notify` 跳过 `is_uievent_source` 的事件，避免两通道重复触发。

**duilib 补丁（vendored 源码，必须保留）**：`third_party/duilib/DuiLib/Core/UIDlgBuilder.cpp::_Parse` 原本先 `new CButtonUI`、只有内置分支全落空才问 `IDialogBuilderCallback`，导致 XML 里的 `<Button>` 永远是原生 `CButtonUI`、`attach_event_sink` 的 `dynamic_cast` 失败。补丁把宿主工厂调用提到内置创建之前，并用 `if( pControl == NULL )` 包住内置 switch。回归测试 `tests/test_dui_component_contract.py::test_duilib_host_factory_priority_patch` 断言工厂下标必须小于 `new CButtonUI` 下标。

实机实证（2026-11-19，x64 `su_931c35.exe`，真实鼠标 + `keybd_event`，事件写入日志）：`mouse_move`、`left_down`、`click`、`left_up`、`dblclick`、`right_down`、`right_up`、`key_down`、`key_up` 全部触发（按钮）。

交互十项保留 SuLang 的事件入口，内置组件以无参签名分发。第三方组件可按自己的声明使用 SDK 发送者参数。`click` 由 `CButtonUI` 系控件提供。

窗体事件参考 `支持库/界面组件支持库/窗口.txt`：创建完毕、可否被关闭、将被销毁、位置被改变、尺寸被改变、被激活、被取消激活、空闲、首次激活、托盘事件、被显示、被隐藏、窗口可否被关闭。关闭查询读取逻辑型返回值。空闲事件接收整数型「已空闲时间」，逻辑型返回值决定继续通知。托盘事件接收整数型「操作类型」，托盘图标的创建与移除仍待实现。

## 8. 扩展组件与参考接口

- 原生子窗口共用布局、裁剪、启用状态、焦点与事件转发。日期、月历、调节器、AVI、文件、目录、驱动器、表格、选择列表和选择夹从 `dui_native_controls.h` 创建。
- 图形按钮、外形框、画板、超链接、颜色选择器、时钟和通用对话框从 `dui_extended_controls.h` 创建。构建指纹包括 SDK 内全部头文件。
- 公开接口按参考资料定义名称、类型、参数顺序和返回值。逐项实现状态见 [界面组件支持库接口审计](界面组件支持库接口审计.md)。

## 9. 当前边界

- `key_down` 和 `key_up` 由取得焦点的控件接收。标签和图片可以通过 `set_focus` 获取焦点。进度条和分组框用于显示，不进入 Tab 焦点顺序。
- 组合框、列表不提供控件级字体与文字颜色：文字由条目绘制，只能在 XML 侧用 `itemfont`/`itemtextcolor` 调整（生成器按默认字体写入）。
- 窗体菜单使用 Win32 菜单栏（`CreateMenu`/`AppendMenuW`），当前仅创建菜单，不绑定菜单命令子程序。
- 当前生成器仅支持单主窗体；多窗体需要在后续版本扩展。
- 设计器预览使用 `definition.preview.qt_class`，不保证与 duilib 运行时像素级一致。
