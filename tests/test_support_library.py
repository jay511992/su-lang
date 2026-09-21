import json
from pathlib import Path

import pytest

from model.component_events import event_definition
from model.window_form import component_definition
from modules.compatibility import detect_toolchain, normalize_platform, version_matches
from modules.loader import ModuleLoader
from modules.manifest import ModuleManifest
from tools.validate_support_library import validate_target


def _manifest(root: Path, **overrides) -> ModuleManifest:
    values = {
        "id": "sample",
        "name": "示例库",
        "systems": ("native",),
        "root": root,
    }
    values.update(overrides)
    return ModuleManifest(**values)


def _write_component_library(
    library: Path,
    headers: dict[str, str],
    *,
    module_id: str = "custom_widgets",
    name: str = "自定义组件库",
) -> None:
    """创建只使用头文件元数据的最小组件支持库。"""
    include_dir = library / "include"
    include_dir.mkdir(parents=True)
    header_paths: list[str] = []
    for filename, content in headers.items():
        header = include_dir / filename
        header.parent.mkdir(parents=True, exist_ok=True)
        header.write_text(content, encoding="utf-8")
        header_paths.append(f"include/{Path(filename).as_posix()}")
    manifest = {
        "id": module_id,
        "name": name,
        "kind": "component",
        "capabilities": ["mfc_components"],
        "systems": ["native"],
        "headers": header_paths,
        "include_dirs": ["include"],
        "files": header_paths,
    }
    (library / f"{module_id}.sulib").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )


def test_manifest_diagnostics_report_missing_declared_paths(tmp_path):
    manifest = _manifest(
        tmp_path,
        headers=("include/missing.h",),
        include_dirs=("include",),
        runtime_files=("runtime/missing.dll",),
        files=("include/missing.h",),
    )

    diagnostics = manifest.diagnostics()

    assert any("头文件不存在" in item for item in diagnostics)
    assert any("包含目录不存在" in item for item in diagnostics)
    assert any("运行时文件不存在" in item for item in diagnostics)


def test_manifest_diagnostics_require_headers_and_runtime_in_files(tmp_path):
    header = tmp_path / "include" / "sample.h"
    runtime = tmp_path / "runtime" / "sample.dll"
    header.parent.mkdir(parents=True)
    runtime.parent.mkdir(parents=True)
    header.write_text("#pragma once", encoding="utf-8")
    runtime.write_bytes(b"runtime")
    manifest = _manifest(
        tmp_path,
        headers=("include/sample.h",),
        runtime_files=("runtime/sample.dll",),
        files=("docs/readme.txt",),
    )

    diagnostics = manifest.diagnostics()

    assert "files 未包含已声明文件：include/sample.h" in diagnostics
    assert "files 未包含已声明文件：runtime/sample.dll" in diagnostics


def test_manifest_diagnostics_require_declared_files_when_files_is_empty(tmp_path):
    header = tmp_path / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text("#pragma once", encoding="utf-8")
    manifest = _manifest(tmp_path, headers=("include/sample.h",))

    diagnostics = manifest.diagnostics()

    assert "files 未包含已声明文件：include/sample.h" in diagnostics


def test_manifest_diagnostics_validate_library_file_paths(tmp_path):
    manifest = _manifest(
        tmp_path,
        libraries=("lib/sample.lib", "system_library"),
        files=("include/sample.h",),
    )

    diagnostics = manifest.diagnostics()

    assert any("链接库文件不存在" in item for item in diagnostics)
    assert "files 未包含已声明文件：lib/sample.lib" in diagnostics
    assert not any("system_library" in item for item in diagnostics)


def test_manifest_rejects_library_path_outside_support_library(tmp_path):
    manifest = _manifest(tmp_path, libraries=("../outside.lib",))

    try:
        manifest.validate()
    except ValueError as error:
        assert "目录内相对路径" in str(error)
    else:
        raise AssertionError("链接库路径越界时必须拒绝清单")


def test_manifest_load_rejects_scalar_array_fields(tmp_path):
    manifest_path = tmp_path / "sample.sulib"
    manifest_path.write_text(
        '{"id":"sample","name":"示例库","systems":"native"}',
        encoding="utf-8",
    )

    with pytest.raises(TypeError, match="systems.*字符串数组"):
        ModuleManifest.load(manifest_path)


def test_manifest_rejects_self_dependency_and_invalid_dependency_id(tmp_path):
    with pytest.raises(ValueError, match="不能依赖自身"):
        _manifest(tmp_path, dependencies=("sample",)).validate()
    with pytest.raises(ValueError, match="依赖 ID 无效"):
        _manifest(tmp_path, dependencies=("不合法",)).validate()


def test_manifest_diagnostics_report_repeated_declarations(tmp_path):
    manifest = _manifest(
        tmp_path,
        libraries=("sample", "sample"),
        compile_definitions=("SAMPLE=1", "SAMPLE=1"),
    )

    diagnostics = manifest.diagnostics()

    assert "libraries 存在重复声明：sample" in diagnostics
    assert "compile_definitions 存在重复声明：SAMPLE=1" in diagnostics


def test_manifest_source_files_are_validated_and_converted_to_reference(tmp_path):
    source = tmp_path / "src" / "sample.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("int sample() { return 1; }", encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        kind="static",
        sources=("src/sample.cpp",),
        files=("src/sample.cpp",),
    )

    reference = manifest.to_reference()

    assert manifest.diagnostics() == []
    assert reference.sources == [str(source)]
    assert reference.module_id == "sample"
    assert reference.module_version == "1.0.0"


def test_manifest_preserves_module_library_kind(tmp_path):
    manifest = _manifest(tmp_path, kind="module")

    reference = manifest.to_reference()

    assert reference.kind == "module_library"


def test_version_ranges_support_comparison_compatible_and_wildcard_syntax():
    """依赖版本范围支持常用比较、兼容发布和通配符写法。"""
    assert version_matches("1.5.2", ">=1.2,<2.0") is True
    assert version_matches("1.5.2", "~=1.4") is True
    assert version_matches("2.0.0", "~=1.4") is False
    assert version_matches("1.4.9", "~=1.4.5") is True
    assert version_matches("1.5.0", "~=1.4.5") is False
    assert version_matches("1.5.2", "==1.5.*") is True
    assert version_matches("2.0.0", ">=1.2,<2.0") is False
    with pytest.raises(ValueError, match="版本格式无效"):
        version_matches("1.0.0", ">=latest")


def test_platform_and_toolchain_detection_follow_operating_system():
    assert normalize_platform("x64", "Windows") == "windows-x64"
    assert normalize_platform("x64", "Linux") == "linux-x64"
    assert detect_toolchain("g++", operating_system="Windows") == "mingw"
    assert detect_toolchain("g++", operating_system="Linux") == "gcc"
    assert detect_toolchain("", operating_system="Linux") == "gcc"


def test_manifest_loads_versioned_dependencies_and_build_compatibility(tmp_path):
    """第二版清单可声明依赖范围、IDE/API、ABI、工具链和构建配置。"""
    manifest_path = tmp_path / "sample.sulib"
    manifest_path.write_text(
        '{"id":"sample","name":"示例库","version":"2.1.0",'
        '"manifest_version":2,"api_version":"1.0.0","ide_version":">=0.1,<1.0",'
        '"abi":"msvc","systems":["windows-x64"],"toolchains":["msvc"],'
        '"configurations":["Release"],'
        '"dependencies":[{"id":"base","version":">=1.5,<2.0"}]}',
        encoding="utf-8",
    )

    manifest = ModuleManifest.load(manifest_path)
    reference = manifest.to_reference()

    assert manifest.dependency_version("base") == ">=1.5,<2.0"
    assert manifest.compatibility_issues("x64", "Release", "msvc", "Windows") == []
    assert any("不支持工具链 mingw" in item for item in manifest.compatibility_issues(
        "x64", "Release", "mingw", "Windows"
    ))
    assert reference.module_manifest_version == 2
    assert reference.module_abi == "msvc"
    assert reference.module_toolchains == ["msvc"]
    assert reference.module_configurations == ["Release"]


def test_registry_rejects_dependency_version_outside_requested_range(tmp_path):
    registry = ModuleLoader().discover([])
    registry.register(_manifest(tmp_path, id="base", name="基础库", version="2.0.0"))
    registry.register(_manifest(
        tmp_path,
        id="network",
        name="网络库",
        dependencies=("base",),
        dependency_versions=(("base", ">=1.0,<2.0"),),
    ))

    with pytest.raises(ValueError, match="依赖版本不兼容.*需要 base >=1.0,<2.0.*当前为 2.0.0"):
        registry.resolve_dependencies("network")


def test_manifest_rejects_invalid_abi_toolchain_and_configuration(tmp_path):
    with pytest.raises(ValueError, match="ABI"):
        _manifest(tmp_path, abi="unknown").validate()
    with pytest.raises(ValueError, match="未知工具链"):
        _manifest(tmp_path, toolchains=("unknown",)).validate()
    with pytest.raises(ValueError, match="未知构建配置"):
        _manifest(tmp_path, configurations=("Profile",)).validate()


def test_symbol_categories_use_header_filename_as_library_category(tmp_path):
    """支持库显式声明分类能力时，每个头文件名成为符号分类。"""
    include = tmp_path / "include"
    include.mkdir()
    (include / "文本操作.h").write_text(
        "// @name 取长度\nint text_length(const char* value);\n",
        encoding="utf-8",
    )
    manifest = _manifest(
        tmp_path,
        capabilities=("symbol_categories",),
        headers=("include/文本操作.h",),
        include_dirs=("include",),
        files=("include/文本操作.h",),
    )

    symbols = manifest.parse_symbols()

    assert symbols.categories == ["文本操作"]
    assert symbols.functions[0].category == "文本操作"


def test_symbol_categories_use_manifest_mapping_for_english_header(tmp_path):
    """英文头文件名可通过清单映射为稳定的中文分类。"""
    include = tmp_path / "include"
    include.mkdir()
    (include / "text.h").write_text(
        "// @name 取长度\nint text_length(const char* value);\n",
        encoding="utf-8",
    )
    manifest = _manifest(
        tmp_path,
        capabilities=("symbol_categories",),
        headers=("include/text.h",),
        header_categories=(("include/text.h", "文本操作"),),
        include_dirs=("include",),
        files=("include/text.h",),
    )

    symbols = manifest.parse_symbols()

    assert symbols.categories == ["文本操作"]
    assert symbols.functions[0].category == "文本操作"
    assert manifest.to_dict()["header_categories"] == {"include/text.h": "文本操作"}


def test_manifest_rejects_header_category_outside_headers(tmp_path):
    """分类映射不能偷偷引用清单未声明的头文件。"""
    manifest = _manifest(
        tmp_path,
        headers=("include/text.h",),
        header_categories=(("include/other.h", "其他"),),
    )

    with pytest.raises(ValueError, match="header_categories"):
        manifest.validate()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"compile_definitions": ("VALUE=1;message(FATAL_ERROR injected)",)}, "编译宏值"),
        ({"libraries": ("sample) message(FATAL_ERROR injected)",)}, "链接库名"),
    ],
)
def test_manifest_rejects_unsafe_build_fields(tmp_path, overrides, message):
    with pytest.raises(ValueError, match=message):
        _manifest(tmp_path, **overrides).validate()


def test_manifest_converts_display_name_to_valid_reference_identifier(tmp_path):
    manifest = _manifest(tmp_path, name="SuLang 测试支持库")

    reference = manifest.to_reference()

    assert reference.name == "SuLang_测试支持库"


def test_manifest_maps_ide_platform_names_to_declared_systems(tmp_path):
    manifest = _manifest(
        tmp_path,
        systems=("windows-x64", "linux-arm64"),
    )

    assert manifest.supports_platform("x64", "Windows") is True
    assert manifest.supports_platform("Win32", "Windows") is False
    assert manifest.supports_platform("ARM64", "Linux") is True


def test_manifest_caches_unchanged_header_symbols(tmp_path, monkeypatch):
    header = tmp_path / "sample.h"
    header.write_text("int sample_value();", encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        headers=("sample.h",),
        files=("sample.h",),
    )
    from modules.header_parser import HeaderParser

    original = HeaderParser.parse_file
    calls = 0

    def counted_parse(parser, path):
        nonlocal calls
        calls += 1
        return original(parser, path)

    monkeypatch.setattr(HeaderParser, "parse_file", counted_parse)

    assert manifest.parse_symbols().functions
    assert manifest.parse_symbols().functions
    assert calls == 1


def test_header_parser_reads_component_chinese_interface_names():
    """组件接口沿用普通支持库元数据，并绑定到紧随其后的声明宏。"""
    from modules.header_parser import HeaderParser

    components = HeaderParser().parse_component_text(
        """
// @component sample_button
// @name 示例按钮
// @description 示例组件
// @name_prefix 示例按钮
// @default_text "示例"
// @default_size 120 36
// @preview QPushButton "示例按钮"
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE | WS_TABSTOP
class CSampleButton final : public CButton {
public:
    // @name 强调色
    // @description 按钮强调色
    // @type 文本型
    // @default "#0078d7"
    SULANG_MFC_PROPERTY(accent);

    // @name 设置强调色
    // @description 修改按钮强调色
    // @param_name value 颜色
    // @param_type value 文本型
    // @param value 新颜色
    // @return_name 是否成功
    // @return_type 逻辑型
    SULANG_MFC_METHOD(set_accent, value);

    // @name 被激活
    // @description 用户激活按钮
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发组件
    SULANG_MFC_EVENT(activated, sender);
};
"""
    )

    assert len(components) == 1
    component = components[0]
    assert component.key == "sample_button"
    assert component.display_name == "示例按钮"
    assert component.description == "示例组件"
    assert component.class_name == "CSampleButton"
    assert component.name_prefix == "示例按钮"
    assert component.default_text == "示例"
    assert (component.default_width, component.default_height) == (120, 36)
    assert component.preview_qt_class == "QPushButton"
    assert component.preview_placeholder == "示例按钮"
    assert component.mfc_style == "WS_CHILD | WS_VISIBLE | WS_TABSTOP"
    assert component.properties[0].display_name == "强调色"
    assert component.properties[0].description == "按钮强调色"
    assert component.properties[0].type_name == "文本型"
    assert component.properties[0].default_value == "#0078d7"
    assert component.methods[0].display_name == "设置强调色"
    assert component.methods[0].parameters[0].key == "value"
    assert component.methods[0].parameters[0].name == "颜色"
    assert component.methods[0].return_display_name == "是否成功"
    assert component.methods[0].return_display_type == "逻辑型"
    assert component.events[0].display_name == "被激活"
    assert component.events[0].description == "用户激活按钮"
    assert component.events[0].parameters[0].key == "sender"
    assert component.events[0].parameters[0].name == "发送者"
    assert component.events[0].parameters[0].remark == "触发组件"


def test_component_interface_metadata_only_applies_to_the_next_macro():
    """空行或普通成员会终止接口元数据，避免中文信息串到后续接口。"""
    from modules.header_parser import HeaderParser

    components = HeaderParser().parse_component_text(
        """
// @component sample
// @name 示例组件
class CSample {
public:
    // @name 不应绑定

    SULANG_MFC_PROPERTY(first);

    // @name 也不应绑定
    int value = 0;
    SULANG_MFC_PROPERTY(second);

    // @name 正常属性
    // 这是一行普通说明注释，不应打断上面的元数据。
    SULANG_MFC_PROPERTY(third);
};
"""
    )

    assert [item.display_name for item in components[0].properties] == ["", "", "正常属性"]


def test_component_parser_does_not_change_regular_support_library_metadata():
    """组件声明解析规则不影响普通常量和函数的头文件元数据。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 默认数量
// @description 默认项目数量
#define DEFAULT_COUNT 8

// @name 两数相加
// @description 将两个整数相加
// @param_name left 左值
// @param_type left 整数型
// @param left 左操作数
// @return_name 计算结果
// @return_type 整数型
int SuTestAdd(int left, int right);
"""
    )

    assert symbols.constants[0].display_name == "默认数量"
    assert symbols.constants[0].description == "默认项目数量"
    assert symbols.functions[0].display_name == "两数相加"
    assert symbols.functions[0].parameters[0].display_name == "左值"
    assert symbols.functions[0].return_display_name == "计算结果"


def test_regular_symbol_parser_supports_formatted_references_and_metadata_continuations():
    """格式化后的引用参数和折行中文说明仍应被完整读取。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 示例
// @description 第一行
// 第二行
// @param_name value 数据
// @param_type value 文本型
// @param value
// 参数续行说明
std::string sample(const std::string &value);
"""
    )

    function = symbols.functions[0]
    parameter = function.parameters[0]
    assert function.description == "第一行 第二行"
    assert parameter.name == "value"
    assert parameter.type == "const std::string &"
    assert parameter.is_by_ref is False
    assert parameter.display_name == "数据"
    assert parameter.display_type == "文本型"
    assert parameter.description == "参数续行说明"


def test_regular_symbol_parser_distinguishes_writable_and_readonly_references():
    """只有可写左值引用才要求调用方传入变量。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
void ReadOnly(const std::string &value);
void Writable(std::string &value);
void PointerTargetConst(const char *&value);
void PointerConst(char * const &value);
void Temporary(std::string &&value);
"""
    )

    parameters = {
        function.name: function.parameters[0]
        for function in symbols.functions
    }
    assert parameters["ReadOnly"].is_by_ref is False
    assert parameters["Writable"].is_by_ref is True
    assert parameters["PointerTargetConst"].is_by_ref is True
    assert parameters["PointerConst"].is_by_ref is False
    assert parameters["Temporary"].is_by_ref is False


def test_regular_symbol_parser_skips_component_interface_macros():
    """组件接口宏只进入组件树，不能重复成为普通支持库函数。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 标题
// @type 文本型
SULANG_MFC_PROPERTY(text);

// @name 清空
SULANG_MFC_METHOD(clear);

// @name 被单击
SULANG_MFC_EVENT(click, sender);
"""
    )

    assert symbols.functions == []


def test_regular_symbol_parser_reads_named_cpp_class_types():
    """普通支持库中带中文名称的 C++ class 应进入类型接口。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 会话信息
// @description 保存当前登录会话数据。
class SAMPLE_API SessionInfo final : public BaseInfo {
public:
    int user_id;
    bool active;
};
"""
    )

    assert len(symbols.types) == 1
    type_definition = symbols.types[0]
    assert type_definition.name == "SessionInfo"
    assert type_definition.display_name == "会话信息"
    assert type_definition.kind == "class"
    assert type_definition.description == "保存当前登录会话数据。"
    assert [member.name for member in type_definition.members] == ["user_id", "active"]


def test_regular_symbol_parser_reads_named_using_alias_types():
    """现代 C++ using 类型别名应与 typedef 一样进入支持库类型接口。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 文本列表
// @description 一组文本值。
using StringList = std::vector<std::string>;
"""
    )

    assert len(symbols.types) == 1
    type_definition = symbols.types[0]
    assert type_definition.name == "StringList"
    assert type_definition.display_name == "文本列表"
    assert type_definition.kind == "using"
    assert type_definition.description == "一组文本值。"


def test_regular_symbol_parser_reads_split_braces_enum_class_and_anonymous_typedef():
    """常见换行类声明、enum class 和匿名 typedef 结构都应进入类型接口。"""
    from modules.header_parser import HeaderParser

    symbols = HeaderParser().parse_text(
        """
// @name 分行记录
class SplitRecord
{
public:
    int value;
};

// @name 状态值
enum class Status
{
    Ready,
    Busy
};

// @name 坐标点
typedef struct
{
    int x;
    int y;
} Point;
"""
    )

    assert [(item.name, item.display_name, item.kind) for item in symbols.types] == [
        ("SplitRecord", "分行记录", "class"),
        ("Status", "状态值", "enum"),
        ("Point", "坐标点", "struct"),
    ]
    assert [member.name for member in symbols.types[0].members] == ["value"]
    assert [member.name for member in symbols.types[2].members] == ["x", "y"]


def test_component_manifest_only_exposes_named_regular_symbols(tmp_path):
    """组件支持库隐藏实现辅助符号，并保留明确标注中文名称的普通接口。"""
    header = tmp_path / "component.h"
    header.write_text(
        """
#pragma once

inline int internal_helper(int value) {
    const int parsed = value;
    return call_common_method(value);
}

// @name 获取组件版本
// @return_name 版本号
// @return_type 整数型
int SuComponentVersion();

// @name 默认组件数量
#define SU_COMPONENT_DEFAULT_COUNT 8

// @name 组件坐标
struct SuComponentPoint { int x; int y; };
""",
        encoding="utf-8",
    )
    manifest = _manifest(
        tmp_path,
        kind="component",
        capabilities=("mfc_components",),
        headers=("component.h",),
        files=("component.h",),
    )

    symbols = manifest.parse_symbols()

    assert [item.name for item in symbols.functions] == ["SuComponentVersion"]
    assert [item.display_name for item in symbols.functions] == ["获取组件版本"]
    assert [item.name for item in symbols.constants] == ["SU_COMPONENT_DEFAULT_COUNT"]
    assert [item.name for item in symbols.types] == ["SuComponentPoint"]
    assert "internal_helper" not in symbols.all_names()
    assert "call_common_method" not in symbols.all_names()
    assert "parsed" not in symbols.all_names()


def test_manifest_prefers_prebuilt_symbol_index_for_complex_cpp_declarations(tmp_path):
    """复杂模板、重载等声明可由离线索引提供，不依赖轻量头文件解析器。"""
    index = tmp_path / "symbols.json"
    index.write_text(
        '{"functions":[{"name":"parse_values","display_name":"解析值",'
        '"return_type":"std::vector<std::string>",'
        '"parameters":[{"name":"source","type":"const std::string &"}]}],'
        '"types":[{"name":"net::Client<std::string>","kind":"class"}],'
        '"constants":[{"name":"DEFAULT_LIMIT","type":"std::size_t","value":"64"}]}',
        encoding="utf-8",
    )
    manifest = _manifest(
        tmp_path,
        symbol_index="symbols.json",
        files=("symbols.json",),
    )

    symbols = manifest.parse_symbols()

    assert symbols.functions[0].return_type == "std::vector<std::string>"
    assert symbols.functions[0].parameters[0].type == "const std::string &"
    assert symbols.types[0].name == "net::Client<std::string>"
    assert symbols.constants[0].value == "64"


def test_manifest_reports_invalid_prebuilt_symbol_index(tmp_path):
    index = tmp_path / "symbols.json"
    index.write_text('{"functions":"invalid"}', encoding="utf-8")
    manifest = _manifest(tmp_path, symbol_index="symbols.json", files=("symbols.json",))

    diagnostics = manifest.parse_symbols().diagnostics

    assert any("符号索引字段 functions 必须是数组" in item for item in diagnostics)


def test_loader_reports_missing_support_library_dependencies(tmp_path):
    library = tmp_path / "sample"
    library.mkdir()
    (library / "sample.sulib").write_text(
        '{"id":"sample","name":"示例库","systems":["native"],'
        '"dependencies":["missing"]}',
        encoding="utf-8",
    )

    registry = ModuleLoader().discover([tmp_path])

    assert registry.get("sample") is not None
    assert any("找不到支持库依赖：missing" in item for item in registry.diagnostics)


def test_loader_reports_support_library_dependency_cycles(tmp_path):
    for module_id, dependency in (("first", "second"), ("second", "first")):
        library = tmp_path / module_id
        library.mkdir()
        (library / f"{module_id}.sulib").write_text(
            '{"id":"' + module_id + '","name":"示例库","systems":["native"],'
            '"dependencies":["' + dependency + '"]}',
            encoding="utf-8",
        )

    registry = ModuleLoader().discover([tmp_path])

    assert any("支持库依赖循环" in item for item in registry.diagnostics)


def test_default_directories_follow_project_user_bundled_priority(tmp_path):
    project = tmp_path / "project"
    application = tmp_path / "application"

    directories = ModuleLoader.default_directories(project, application)

    assert directories.index((project / "modules").resolve()) == 0
    assert directories.index((Path.home() / ".sulang" / "modules").resolve()) == 1
    assert directories.index((application / "lib").resolve()) == 2


def test_loader_keeps_first_duplicate_id_and_reports_both_sources(tmp_path):
    roots = [tmp_path / name for name in ("project", "user", "bundled")]
    for root, name in zip(roots, ("项目版本", "用户版本", "内置版本"), strict=True):
        library = root / "sample"
        library.mkdir(parents=True)
        (library / "sample.sulib").write_text(
            '{"id":"sample","name":"' + name + '","systems":["native"]}',
            encoding="utf-8",
        )

    registry = ModuleLoader().discover(roots)

    assert registry.get("sample").name == "项目版本"
    duplicate_messages = [
        message for message in registry.diagnostics if "支持库 ID 重复：sample" in message
    ]
    assert len(duplicate_messages) == 2
    assert str((roots[0] / "sample").resolve()) in duplicate_messages[0]
    assert str((roots[1] / "sample").resolve()) in duplicate_messages[0]


def test_loader_recognizes_and_registers_mfc_component_library(tmp_path):
    """组件支持库应直接从头文件注册组件、事件、预览和 MFC 适配信息。"""
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "my_widgets.h": """
// @component custom_tree
// @name 中文树组件
// @description 用户自定义树组件
// @name_prefix 树
// @default_text ""
// @default_size 240 180
// @preview QTreeWidget "树组件"
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE | WS_BORDER
class CMyTreeCtrl {
public:
    // @name 项目列表
    // @description 树组件项目
    // @type 文本型数组
    // @default []
    // @group 数据
    SULANG_MFC_PROPERTY(items);

    // @name 外观主题
    // @type 文本型
    // @default "light"
    SULANG_MFC_PROPERTY(theme);

    // @name 清空项目
    // @description 清空全部项目
    // @group 操作
    SULANG_MFC_METHOD(clear);

    // @name 项目被激活
    // @group 交互事件
    // @param_name sender 发送者
    // @param_type sender 文本型
    SULANG_MFC_EVENT(item_activated, sender);
};
""",
    })

    registry = ModuleLoader().discover([tmp_path])

    definition = registry.component_definitions["custom_tree"]
    assert registry.get("custom_widgets").is_component_library is True
    assert definition.display_name == "中文树组件"
    assert definition.description == "用户自定义树组件"
    assert definition.methods == ("clear",)
    assert definition.method_display_name("clear") == "清空项目"
    assert definition.properties == ("items", "theme")
    assert definition.property_display_name("items") == "项目列表"
    assert definition.property_display_name("theme") == "外观主题"
    assert definition.property_interface("items").type_name == "文本型数组"
    assert definition.property_interface("items").group_name == "数据"
    assert definition.method_interface("clear").description == "清空全部项目"
    assert definition.method_interface("clear").group_name == "操作"
    assert definition.property_defaults == (("items", []), ("theme", "light"))
    assert definition.preview.qt_class == "QTreeWidget"
    assert definition.preview.placeholder == "树组件"
    assert definition.default_width == 240
    assert definition.default_height == 180
    assert definition.mfc.class_name == "CMyTreeCtrl"
    assert definition.mfc.header == "my_widgets.h"
    assert component_definition("custom_tree") == definition
    assert event_definition("item_activated").display_name == "项目被激活"
    assert event_definition("item_activated").group_name == "交互事件"


def test_component_header_does_not_require_ide_event_mapping(tmp_path):
    """事件由支持库主动上报，头文件无需绑定具体 MFC 通知。"""
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "custom_button.h": """
// @component custom_button
// @name 自定义按钮
// @name_prefix 按钮
// @default_text "按钮"
// @default_size 96 32
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE
class CCustomButton {
public:
    // @name 被激活
    SULANG_MFC_EVENT(activated);
};
""",
    })

    registry = ModuleLoader().discover([tmp_path])

    assert "custom_button" in registry.component_definitions
    assert registry.component_definitions["custom_button"].events == ("activated",)
    assert registry.component_definitions["custom_button"].mfc.events == ()


def test_bundled_mfc_controls_load_from_support_library_manifest():
    """九类基础组件应从内置支持库清单注册，并保留稳定所属库 ID。"""
    registry = ModuleLoader().discover([Path("lib")])

    assert registry.get("sulang-mfc-controls") is not None
    assert len(registry.component_definitions) == 9
    assert registry.component_definitions["button"].module_id == "sulang-mfc-controls"


def test_bundled_core_support_library_exposes_reference_categories():
    """核心支持库按参考 TXT 文件名展示分类并导出真实实现符号。"""
    registry = ModuleLoader().discover([Path("lib")])
    manifest = registry.get("sulang-core-support")

    assert manifest is not None
    assert all(Path(path).name.isascii() for path in manifest.headers)
    header_categories = dict(manifest.header_categories)
    assert len(header_categories) == 17
    assert header_categories["include/text.h"] == "文本操作"
    assert set(header_categories) == set(manifest.headers)
    symbols = manifest.parse_symbols()
    assert symbols.categories == [
        "变量操作", "常量", "程序调试", "磁盘操作", "环境读取", "控制台操作",
        "媒体播放", "拼音处理", "其他", "时间操作", "数值转换", "数组操作",
        "网络通讯", "文本操作", "文件读写", "系统处理", "字节集操作",
    ]
    assert len(symbols.functions) == 162
    assert len(symbols.constants) == 335
    assert any(item.display_name == "取文本长度" for item in symbols.functions)
    assert any(item.display_name == "取磁盘卷标" for item in symbols.functions)
    assert any(item.display_name == "取文件属性" for item in symbols.functions)
    assert any(item.display_name == "换行符" for item in symbols.constants)
    assert all(item.name.startswith("Core") for item in symbols.functions)
    assert all(item.name.startswith("Core") for item in symbols.constants)
    assert not any(item.name.startswith("Su") for item in (*symbols.functions, *symbols.constants))
    assert all(item.display_name and item.description for item in symbols.functions)
    assert all(
        parameter.display_name and parameter.display_type and parameter.description
        for item in symbols.functions
        for parameter in item.parameters
    )
    assert all(item.display_name and item.description for item in symbols.constants)
    assert symbols.diagnostics == []
    assert registry.component_definitions["button"].mfc.class_name == "CSuButton"
    assert registry.component_definitions["button"].mfc.header == "button.h"
    assert registry.component_definitions["button"].properties == (
        "text",
        "visible",
        "enabled",
        "tab_stop",
        "font_family",
        "font_size",
        "font_bold",
        "font_italic",
        "font_underline",
        "text_color",
        "background_color",
        "alignment",
    )
    assert registry.component_definitions["button"].methods == (
        "set_focus",
        "show",
        "hide",
        "click",
    )
    assert registry.component_definitions["button"].property_display_name("text") == "标题"
    assert registry.component_definitions["button"].property_display_name("font_family") == "字体"
    assert registry.component_definitions["button"].property_display_name("font_size") == "字号"
    assert registry.component_definitions["button"].property_interface("text").group_name == "基本"
    assert registry.component_definitions["button"].property_interface("font_family").group_name == "字体"
    assert registry.component_definitions["button"].method_interface("click").group_name == "方法"
    assert dict(registry.component_definitions["button"].property_defaults) == {
        "text": "按钮",
        "visible": True,
        "enabled": True,
        "tab_stop": True,
        "font_family": "Microsoft YaHei UI",
        "font_size": 9,
        "font_bold": False,
        "font_italic": False,
        "font_underline": False,
        "text_color": "#202124",
        "background_color": "#f5f5f5",
        "alignment": "center",
    }
    assert registry.component_definitions["button"].method_display_name("click") == "单击"
    assert registry.component_definitions["button"].mfc.events == ()
    for definition in registry.component_definitions.values():
        assert "font_family" in definition.properties
        assert "font_size" in definition.properties
        assert dict(definition.property_defaults)["font_family"] == "Microsoft YaHei UI"
        assert dict(definition.property_defaults)["font_size"] == 9
        assert dict(definition.property_defaults)["font_bold"] is False
        assert dict(definition.property_defaults)["font_italic"] is False
        assert dict(definition.property_defaults)["font_underline"] is False
        expected_background = (
            "#f5f5f5" if definition.key == "button"
            else "#f0f0f0" if definition.key in {"label", "checkbox", "radio"}
            else "#ffffff"
        )
        assert dict(definition.property_defaults)["background_color"] == expected_background
        expected_text_color = "#6b6b6b" if definition.key == "picture" else "#202124"
        assert dict(definition.property_defaults)["text_color"] == expected_text_color
    unsupported_properties = {
        "label": {"tab_stop"},
        "picture": {"tab_stop"},
        "checkbox": {"alignment"},
        "radio": {"alignment"},
        "combo": {"text", "alignment"},
        "listbox": {"text", "alignment"},
    }
    for component_key, property_names in unsupported_properties.items():
        assert property_names.isdisjoint(
            registry.component_definitions[component_key].properties
        )
    assert event_definition("click").display_name == "被单击"
    reference = registry.get("sulang-mfc-controls").to_reference()
    assert reference.module_component_mode == "source"
    assert len(reference.sources) == 9
    assert any(path.endswith(("src\\button.cpp", "src/button.cpp")) for path in reference.sources)
    assert not [
        message
        for message in registry.diagnostics
        if "sulang-mfc-controls" in message
    ]


def test_component_fallback_does_not_define_library_interfaces():
    """IDE 占位组件不能在支持库之外声明属性、方法或事件。"""
    from model.component_events import reset_event_definitions
    from model.window_form import reset_component_definitions

    reset_component_definitions()
    reset_event_definitions()

    definition = component_definition("button")
    assert definition is not None
    assert definition.properties == ()
    assert definition.methods == ()
    assert definition.events == ()
    assert definition.property_defaults == ()
    assert definition.mfc is None
    assert event_definition("click") is None

    ModuleLoader().discover([Path("lib")])


def test_mfc_component_sdk_dependency_converts_to_build_reference_tree():
    """组件库引用树应先包含系统 SDK，再包含组件库本身。"""
    registry = ModuleLoader().discover([Path("lib")])
    manifest = registry.get("sulang-mfc-controls")

    assert manifest is not None
    references = manifest.to_reference_tree(registry)
    assert [item.module_id for item in references] == [
        "sulang-mfc-sdk",
        "sulang-mfc-controls",
    ]
    assert references[0].include_dirs
    assert references[0].headers[0].endswith("mfc_component_sdk.h")
    assert "SULANG_MFC_COMPONENT_SDK=1" in references[0].compile_definitions


def test_mfc_component_template_is_discoverable_with_system_sdk(tmp_path):
    """复制开发模板后应解析组件，并能通过系统 SDK 依赖校验。"""
    import shutil

    module_root = tmp_path / "modules"
    module_root.mkdir()
    shutil.copytree(
        Path("templates/mfc_component_library/my_component"),
        module_root / "my_component",
    )

    registry = ModuleLoader().discover([Path("lib"), module_root])

    definition = registry.component_definitions["sample_button"]
    assert definition.module_id == "my-mfc-component"
    assert definition.mfc.class_name == "CSuSampleButton"
    assert registry.resolve_dependencies("my-mfc-component")[-1].id == "my-mfc-component"


def test_mfc_component_template_validator_resolves_bundled_sdk():
    """独立校验工具应自动从 IDE 内置目录解析系统 MFC SDK。"""
    results = validate_target(
        Path("templates/mfc_component_library/my_component/my_component.sulib"),
        compiler="cl.exe",
    )

    assert results == [
        {
            "path": str(
                Path("templates/mfc_component_library/my_component/my_component.sulib").resolve()
            ),
            "id": "my-mfc-component",
            "errors": [],
        }
    ]


def test_support_library_validator_accepts_explicit_dependency_directory(tmp_path):
    """私有依赖应能通过可重复的依赖目录参数参与拓扑校验。"""
    target_root = tmp_path / "target"
    dependency_root = tmp_path / "private_modules" / "private_sdk"
    target_root.mkdir()
    dependency_root.mkdir(parents=True)
    target_manifest = target_root / "target.sulib"
    target_manifest.write_text(
        '{"id":"target","name":"目标库","systems":["native"],'
        '"dependencies":[{"id":"private-sdk","version":">=1.0,<2.0"}]}',
        encoding="utf-8",
    )
    (dependency_root / "private_sdk.sulib").write_text(
        '{"id":"private-sdk","name":"私有 SDK","version":"1.2.0","systems":["native"]}',
        encoding="utf-8",
    )

    results = validate_target(
        target_manifest,
        dependency_dirs=[tmp_path / "private_modules"],
    )

    assert results[0]["errors"] == []


def test_bad_component_header_does_not_prevent_other_headers_from_loading(tmp_path):
    """单个坏头文件只产生诊断，其他组件头文件仍可注册。"""
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "bad.h": """
// @component bad key
// @name 错误组件
class CBadWidget {};
""",
        "valid.h": """
// @component valid_widget
// @name 有效组件
// @name_prefix 组件
// @default_text ""
// @default_size 120 32
// @mfc_style WS_CHILD | WS_VISIBLE
class CValidWidget {};
""",
    })

    registry = ModuleLoader().discover([tmp_path])

    assert "valid_widget" in registry.component_definitions
    assert "bad" not in registry.component_definitions
    assert any("组件 key 无效" in message for message in registry.diagnostics)


def test_component_library_cannot_override_builtin_component(tmp_path):
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "button.h": """
// @component button
// @name 替换按钮
// @name_prefix 按钮
// @default_text "按钮"
// @default_size 120 32
// @mfc_style WS_CHILD | WS_VISIBLE
class CBadButton {};
""",
    })

    registry = ModuleLoader().discover([tmp_path])

    assert "button" not in registry.component_definitions
    assert component_definition("button").display_name == "按钮"
    assert any("组件已存在：button" in message for message in registry.diagnostics)


def test_unregister_component_library_removes_dynamic_definitions(tmp_path):
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "temporary_widget.h": """
// @component temporary_widget
// @name 临时组件
// @name_prefix 临时
// @default_text ""
// @default_size 120 32
// @mfc_style WS_CHILD | WS_VISIBLE
class CTemporary {};
""",
    })
    registry = ModuleLoader().discover([tmp_path])
    assert "temporary_widget" in registry.component_definitions

    registry.unregister("custom_widgets")

    assert "temporary_widget" not in registry.component_definitions
    assert component_definition("temporary_widget") is None


def test_component_library_can_split_components_across_headers(tmp_path):
    """每个组件可放在独立头文件中，无需额外索引清单。"""
    library = tmp_path / "custom_widgets"
    _write_component_library(library, {
        "controls/button.h": """
// @component library_button
// @name 库按钮
// @name_prefix 按钮
// @default_text "按钮"
// @default_size 96 32
// @mfc_style WS_CHILD | WS_VISIBLE
class CLibraryButton {};
""",
        "controls/label.h": """
// @component library_label
// @name 库标签
// @name_prefix 标签
// @default_text "标签"
// @default_size 88 24
// @mfc_style WS_CHILD | WS_VISIBLE
class CLibraryLabel {};
""",
    })

    registry = ModuleLoader().discover([tmp_path])

    assert set(registry.component_definitions) == {"library_button", "library_label"}
