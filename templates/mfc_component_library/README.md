# MFC 组件支持库模板

复制 `my_component/` 并修改支持库 ID、组件 key、C++ 类名和显示名称。模板使用
`component_mode: "source"`：IDE 引用原始 `sources`，每次构建都与宿主工程一起编译，不生成中间
组件 DLL。如改为动态库发布，应导出 SDK 的 `SuMfcGetComponentApi`，并在清单中填写
`component_runtime`、导入库和 `runtime_files`。

组件头文件中声明的每个属性、方法和事件都必须由组件支持库实现。源码和静态模式实现
`set_property_json()`、`call_method_json()`，并通过 `emit_event()` 发送声明的事件 key 与 JSON 参数数组；动态模式还需通过
`SuMfcComponentApiV1` 把相同接口导出。IDE 不会替组件实现或推断额外接口。

组件类头文件是接口定义的唯一来源。组件元数据使用紧贴类声明的 `@component`、`@name`、
`@description`、`@default_size`、`@preview`、`@mfc_create` 和 `@mfc_style`。属性、方法和事件分别
使用 `SULANG_MFC_PROPERTY`、`SULANG_MFC_METHOD`、`SULANG_MFC_EVENT` 空声明宏；每个宏前用
`@name`、`@description`、`@group`、`@type`、`@default` 和 `@param_*` 描述对应接口。`@group`
由支持库决定属性面板中的分组名称；未填写时，属性、方法、事件分别显示在“基本”“方法”“事件”组。
元数据必须紧贴声明，
空行或其他成员会终止绑定。IDE 显示中文名称，构建与项目文件使用稳定英文 key。

模板同时声明 `font_family`、`font_size`、`font_bold`、`font_italic` 和 `font_underline`，用于演示
组件字体接口；`accent` 使用“颜色型”，IDE 会自动提供颜色选择器。实际组件必须在
`set_property_json()` 中解析这些属性，并由组件对象长期持有 `CFont`、`CBrush` 等 GDI 对象；
仅声明而不实现会导致设计期样式与运行时样式不一致。

开发和验证流程见 `docs/MFC组件支持库开发规范.md`。
