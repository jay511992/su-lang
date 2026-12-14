from __future__ import annotations

import hashlib
import json
import struct

import pytest
from PySide6.QtCore import QSettings, Qt

from model.ast import Assembly, DataType, Parameter, Program, Subroutine, Variable
from model.e_language_colors import (
    DEFAULT_E_LANGUAGE_PALETTE,
    E_LANGUAGE_CLR_MAGIC,
    E_LANGUAGE_COLOR_NAMES,
    read_e_language_palette,
    settings_for_e_language_table,
    settings_from_e_language_palette,
    write_e_language_palette,
)
from model.editor_settings import EditorSettings
from model.editor_styles import (
    STYLE_COLOR_FIELDS,
    builtin_editor_styles,
    load_editor_style,
    save_editor_style,
)
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from storage.editor_settings import EditorSettingsStore
from ui.options_dialog import EditorOptionsDialog
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


def _unique_palette(length: int = 65) -> tuple[int, ...]:
    return (0x12345678, *(0x00010203 + index * 0x00010101 for index in range(length - 1)))


def test_function_color_is_authoritative_and_reads_legacy_fields():
    current = EditorSettings.from_mapping({
        "function_color": "#112233",
        "system_function_color": "#a0b0c0",
        "user_function_color": "#a0b0c0",
        "library_function_color": "#a0b0c0",
    })
    assert current.function_color == "#112233"
    assert current.system_function_color == "#112233"
    assert current.user_function_color == "#112233"
    assert current.library_function_color == "#112233"
    legacy = EditorSettings.from_mapping({"system_function_color": "#445566"})
    assert legacy.function_color == "#445566"
    assert legacy.user_function_color == "#445566"


def test_builtin_styles_include_surface_and_all_syntax_colors():
    styles = builtin_editor_styles()
    assert [style.style_id for style in styles] == ["dark", "light", "e_language"]
    for style in styles:
        values = style.to_dict()
        for field in (*STYLE_COLOR_FIELDS, "cursor_color"):
            assert values[field].startswith("#") and len(values[field]) == 7
    dark = styles[0].to_settings()
    light = styles[1].to_settings()
    assert dark.editor_background != light.editor_background
    assert dark.comment_color != light.comment_color
    assert dark.string_color != light.string_color
    assert light.comment_color == "#008000"


def test_e_language_59_matches_official_xianming_palette_and_item_order():
    assert DEFAULT_E_LANGUAGE_PALETTE[0] == E_LANGUAGE_CLR_MAGIC == 0x009CCA6D
    assert len(DEFAULT_E_LANGUAGE_PALETTE) == 65
    # 真实 5.95“显明配色.clr”样本的完整 260 字节 SHA-256。
    payload = struct.pack("<65I", *DEFAULT_E_LANGUAGE_PALETTE)
    assert hashlib.sha256(payload).hexdigest() == "012e06c1834ebe5ac3e8879cd499ef073ffea95fa2185b242d76ad10d897eaf0"
    assert E_LANGUAGE_COLOR_NAMES[10:12] == ("子程序变量表头背景", "子程序变量表背景")
    assert E_LANGUAGE_COLOR_NAMES[31:36] == (
        "常量集花括号前景", "子程序指针前景", "连接线", "表格线", "块内表格线",
    )
    assert E_LANGUAGE_COLOR_NAMES[39:48] == (
        "标志列背景", "变量或参数定义名", "数据类型", "数组定义", "选中标记",
        "子程序定义名", "自定义数据类型定义名", "DLL命令定义名", "程序集定义名",
    )
    assert E_LANGUAGE_COLOR_NAMES[57] == "窗体设计器背景"
    style = next(style for style in builtin_editor_styles() if style.style_id == "e_language")
    assert style.name == "易语言 5.9（显明配色）"
    assert style.editor_background == "#ffffff"
    assert style.table_header_background == "#ececec"
    assert style.table_header_foreground == "#0000a8"
    assert style.table_grid == "#606060"
    assert style.line_number_background == "#d4d0c8"
    assert style.function_color == "#800000"
    assert style.flow_command_color == "#0000ff"
    assert style.comment_color == "#008000"
    assert style.string_color == "#008080"
    assert style.builtin_type_color == "#0000ff"
    assert style.user_type_color == "#000000"
    assert style.member_variable_color == "#000000"
    assert style.component_color == "#8ca323"
    assert style.global_variable_color == "#807d26"
    assert style.assembly_color == "#004800"
    assert style.local_variable_color == "#4e9b00"
    assert style.parameter_color == "#b9ab2f"


def test_table_headers_and_semantic_cells_follow_editor_scheme(qtbot):
    routine = Subroutine(
        name="计算结果",
        return_type=DataType("整数型"),
        remark="函数备注",
        parameters=[Parameter(name="数量", type=DataType("自定义类型", is_custom=True))],
        variables=[Variable(name="结果")],
    )
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(name="全局值")],
        assembly_variables=[Variable(name="程序集值")],
        subroutines=[routine],
    )
    document = ProjectDocument(Program(assemblies=[assembly]))
    settings = EditorSettings(
        table_header_background="#101010", table_header_foreground="#f0f0f0",
        function_color="#110000", parameter_color="#220000", local_variable_color="#330000",
        global_variable_color="#440000", assembly_color="#550000", member_variable_color="#660000",
        builtin_type_color="#007700", user_type_color="#000088", comment_color="#009900",
    )
    routine_commands = SubroutineEditor(document, routine.id)
    assembly_commands = AssemblyEditor(document, assembly.id)
    cases = (
        (routine_commands, "declaration", settings.function_color),
        (routine_commands, "parameters", settings.parameter_color),
        (routine_commands, "variables", settings.local_variable_color),
        (assembly_commands, "assembly", settings.assembly_color),
        (assembly_commands, "assembly_variables", settings.assembly_color),
        (assembly_commands, "global_variables", settings.global_variable_color),
    )
    for commands, section, expected in cases:
        model = StructureTableModel(commands, section)
        table = StructureTableView(model)
        qtbot.addWidget(table)
        table.apply_editor_settings(settings)
        assert model.index(0, 0).data(Qt.ItemDataRole.ForegroundRole).name() == expected
        assert model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.ForegroundRole).name() == (
            settings.table_header_foreground
        )
        assert model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.BackgroundRole).name() == (
            settings.table_header_background
        )
        assert settings.table_header_background in table.horizontalHeader().styleSheet()
        assert settings.table_header_foreground in table.horizontalHeader().styleSheet()
        if section == "declaration":
            assert model.index(0, 1).data(Qt.ItemDataRole.ForegroundRole).name() == settings.builtin_type_color
            assert model.index(0, 3).data(Qt.ItemDataRole.ForegroundRole).name() == settings.comment_color
        if section == "parameters":
            assert model.index(0, 1).data(Qt.ItemDataRole.ForegroundRole).name() == settings.user_type_color


def test_old_partial_json_style_still_loads_and_exports_complete_scheme(tmp_path):
    source = tmp_path / "legacy.json"
    source.write_text(json.dumps({"id": "legacy", "name": "旧方案", "editor_background": "#010203"}))
    style = load_editor_style(source)
    assert style.editor_background == "#010203"
    assert style.comment_color == "#6a9955"
    target = tmp_path / "complete.json"
    save_editor_style(target, style)
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["format"] == "sulang-editor-style"
    assert payload["version"] == 1
    assert payload["comment_color"] == "#6a9955"
    assert load_editor_style(target).to_dict() == style.to_dict()


def test_clr_mapping_uses_header_offset_and_windows_colorref_order():
    palette = list(DEFAULT_E_LANGUAGE_PALETTE)
    palette[1] = 0x00336699   # 通常前景：COLORREF -> #996633
    palette[2] = 0x00112233   # 通常背景 -> #332211
    palette[17] = 0x000000ff  # 流程命令 -> #ff0000
    palette[21] = 0x00008000  # 注释 -> #008000
    palette[31] = 0x00a31515  # 字符串 -> #1515a3
    palette[35] = 0x00010203  # 表格线，同时作为引用色测试源值。
    palette[36] = 0x00040506
    palette[37] = 0x00070809
    palette[38] = 0x000a0b0c
    palette[40] = 0x00111111  # 标志列背景
    palette[42] = 0x000000ff  # 数据类型 -> #ff0000
    palette[46] = 0x00008000  # 自定义数据类型定义名 -> #008000
    palette[61:65] = palette[35:39]  # 5.41+ 引用色与对应声明色保持一致，便于验证映射。
    settings = settings_from_e_language_palette(tuple(palette))
    assert settings.editor_foreground == "#996633"
    assert settings.editor_background == "#332211"
    assert settings.flow_command_color == "#ff0000"
    assert settings.comment_color == "#008000"
    assert settings.string_color == "#1515a3"
    assert settings.table_grid == "#030201"
    assert settings.line_number_background == "#111111"
    assert settings.builtin_type_color == "#ff0000"
    assert settings.user_type_color == "#008000"
    assert settings.global_variable_color == "#030201"
    assert settings.assembly_color == "#060504"
    assert settings.local_variable_color == "#090807"
    assert settings.parameter_color == "#0c0b0a"
    assert settings.text_color == settings.editor_foreground
    assert settings.cursor_color == settings.editor_foreground


@pytest.mark.parametrize("byte_length", [232, 236, 260, 268, 272])
def test_clr_known_legacy_current_and_extended_lengths_are_accepted(tmp_path, byte_length):
    values = list(DEFAULT_E_LANGUAGE_PALETTE)
    count = byte_length // 4
    values = (values + [0x00c0ffee] * count)[:count]
    source = tmp_path / f"scheme_{byte_length}.clr"
    source.write_bytes(struct.pack(f"<{count}I", *values))
    loaded = read_e_language_palette(source)
    assert len(loaded) == count
    settings = settings_from_e_language_palette(loaded)
    assert settings.editor_background == "#ffffff"
    assert len(settings.e_language_palette.split(",")) == count


@pytest.mark.parametrize("payload", [b"", b"123", b"x" * 228])
def test_invalid_clr_is_rejected(tmp_path, payload):
    source = tmp_path / "broken.clr"
    source.write_bytes(payload)
    with pytest.raises(ValueError, match="有效的易语言"):
        read_e_language_palette(source)


def test_clr_export_preserves_header_and_extended_values(tmp_path):
    palette = list(_unique_palette(67))
    settings = settings_from_e_language_palette(tuple(palette))
    settings = EditorSettings.from_mapping({**settings.to_dict(), "comment_color": "#a0b0c0"})
    target = tmp_path / "extended.clr"
    write_e_language_palette(target, settings)
    exported = read_e_language_palette(target)
    assert len(exported) == len(palette)
    assert exported[0] == palette[0]
    assert exported[-2:] == tuple(palette[-2:])
    assert exported[58] == palette[58]  # 窗体设计器背景不属于代码配色，原样保留。
    # CLR 第 20 色（备注）对应 values[21]。
    assert exported[21] == 0x00c0b0a0


def test_unmodified_extended_clr_roundtrip_is_byte_identical(tmp_path):
    palette = _unique_palette(67)
    settings = settings_from_e_language_palette(palette)
    target = tmp_path / "unmodified.clr"

    write_e_language_palette(target, settings)

    assert target.read_bytes() == struct.pack("<67I", *palette)


def test_imported_clr_specific_table_surfaces_survive_until_generic_override():
    palette = list(DEFAULT_E_LANGUAGE_PALETTE)
    for offset in range(6):
        palette[7 + offset] = (0x11 + 0x11 * offset) * 0x00010101
    settings = settings_from_e_language_palette(tuple(palette))

    assembly = settings_for_e_language_table(settings, "assembly")
    declaration = settings_for_e_language_table(settings, "declaration")
    parameters = settings_for_e_language_table(settings, "parameters")
    variables = settings_for_e_language_table(settings, "variables")
    assert (assembly.table_header_background, assembly.table_background) == ("#111111", "#222222")
    assert (declaration.table_header_background, declaration.table_background) == ("#333333", "#444444")
    assert (parameters.table_header_background, parameters.table_background) == ("#555555", "#666666")
    assert (variables.table_header_background, variables.table_background) == ("#555555", "#666666")

    modified = EditorSettings.from_mapping({
        **settings.to_dict(), "table_header_background": "#abcdef", "table_background": "#123456",
    })
    for section in ("assembly", "assembly_variables", "declaration", "parameters", "variables"):
        effective = settings_for_e_language_table(modified, section)
        assert effective.table_header_background == "#abcdef"
        assert effective.table_background == "#123456"


def test_default_clr_export_is_260_byte_e_language_541_layout(tmp_path):
    target = tmp_path / "sulang.clr"
    save_editor_style(target, builtin_editor_styles()[0])
    data = target.read_bytes()
    assert len(data) == 260
    assert read_e_language_palette(target)[0] == E_LANGUAGE_CLR_MAGIC
    assert len(read_e_language_palette(target)) == len(E_LANGUAGE_COLOR_NAMES) + 1


def test_editor_settings_store_roundtrips_clr_palette(tmp_path):
    store = EditorSettingsStore(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    settings = EditorSettings.from_mapping({
        "style_id": "e_language_test",
        "style_name": "测试",
        "e_language_palette": "0,1,65535,16777215",
    })
    store.save(settings)
    loaded = store.load()
    assert loaded.e_language_palette == "0,1,65535,16777215"
    assert loaded.style_name == "测试"


def test_options_dialog_preset_updates_surface_and_syntax_colors(qapp):
    dialog = EditorOptionsDialog(EditorSettings.defaults())
    dialog.style_combo.setCurrentIndex(dialog.style_combo.findData("light"))
    settings = dialog.settings()
    assert settings.editor_background == "#ffffff"
    assert settings.comment_color == "#008000"
    assert settings.string_color == "#a31515"
    assert settings.keyword_color == "#0000ff"
    assert settings.function_color == "#795e26"
    assert settings.cursor_color == "#202124"
    dialog.deleteLater()


def test_options_dialog_exports_current_scheme_as_clr(qapp, tmp_path, monkeypatch):
    target = tmp_path / "exported_scheme"  # 不填写扩展名，由所选过滤器补全。
    monkeypatch.setattr(
        "ui.options_dialog.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: (str(target), "易语言配色 (*.clr)"),
    )
    monkeypatch.setattr("ui.options_dialog.QMessageBox.information", lambda *args, **kwargs: None)
    dialog = EditorOptionsDialog(EditorSettings.defaults())
    dialog.style_combo.setCurrentIndex(dialog.style_combo.findData("light"))
    dialog._export_style()
    exported = target.with_suffix(".clr")
    assert exported.exists()
    assert len(exported.read_bytes()) == 260
    palette = read_e_language_palette(exported)
    assert palette[2] == 0x00FFFFFF  # 浅色编辑器背景写回“通常背景”。
    dialog.deleteLater()


def test_options_dialog_imports_clr_and_retains_palette(qapp, tmp_path, monkeypatch):
    source = tmp_path / "sample.clr"
    palette = _unique_palette()
    source.write_bytes(struct.pack(f"<{len(palette)}I", *palette))
    monkeypatch.setattr(
        "ui.options_dialog.QFileDialog.getOpenFileName",
        lambda *args, **kwargs: (str(source), "易语言配色 (*.clr)"),
    )
    dialog = EditorOptionsDialog(EditorSettings.defaults())
    dialog._load_style_file()
    settings = dialog.settings()
    assert settings.style_file == str(source)
    assert settings.style_name == "sample"
    assert settings.e_language_palette == ",".join(str(value) for value in palette)
    assert settings.editor_foreground == "#030201"
    assert settings.editor_background == "#040302"
    dialog.deleteLater()
