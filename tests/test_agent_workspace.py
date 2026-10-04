"""源码插件事务覆盖隔离、跨文件类引用、冲突与失败回滚。"""

from dataclasses import replace
from threading import Event

import pytest

from ide_api import BuildCheckResult, SourceChange
from model.ast import Assembly, Program, Subroutine
from services.source_workspace import (
    MAX_PROJECT_INSTRUCTION_BYTES,
    SourceWorkspaceService,
    apply_source_changes,
    load_project_instructions,
)
from state.document import ProjectDocument


@pytest.fixture
def document():
    return ProjectDocument(Program(assemblies=[Assembly(name="主", subroutines=[Subroutine(name="_startup")])]))


def code_path(workspace):
    return next(item.path for item in workspace.list_files() if item.kind == "code")


def test_source_proposal_isolated_apply_preserves_ids_and_undo(document):
    workspace = SourceWorkspaceService(document)
    path = code_path(workspace)
    before = document.snapshot().to_dict()
    routine_id = next(document.program.all_subroutines()).id
    workspace.stage_source(path, workspace.read_source(path) + '\n打印输出 ("完成")\n')
    proposal = workspace.changes()
    assert not proposal.diagnostics
    assert document.program.to_dict() == before
    assert len(document.history.past) == 0
    assert apply_source_changes(document, proposal)
    assert next(document.program.all_subroutines()).id == routine_id
    assert len(document.history.past) == 1
    assert document.undo()
    assert document.program.to_dict() == before
    assert document.redo()
    assert '打印输出 ("完成")' in document.read_source()


def test_new_class_and_object_apply_as_one_transaction(document):
    workspace = SourceWorkspaceService(document)
    workspace.stage_source(code_path(workspace), """.版本 2

.程序集 主
.程序集变量 实例, 新类
.子程序 _startup
实例.执行 ()
""")
    workspace.create_source("模型/新类.su", """.版本 2

.类模块 新类
.类成员 值, 整数型
.子程序 执行
""")
    proposal = workspace.changes()
    assert not [issue for issue in proposal.diagnostics if issue.level == "error"]
    assert apply_source_changes(document, proposal)
    assert document.program.assemblies[-1].is_class
    assert document.program.assemblies[0].assembly_variables[0].type.is_custom
    assert len(document.history.past) == 1
    assert document.undo()
    assert not any(item.is_class for item in document.program.assemblies)


def test_invalid_second_file_does_not_partially_apply(document):
    workspace = SourceWorkspaceService(document)
    workspace.stage_source(code_path(workspace), workspace.read_source(code_path(workspace)) + '\n打印输出 ("新")\n')
    workspace.create_source("错误.su", ".版本 2\n\n.程序集 错误\n.子程序 缺少返回, 整数型\n")
    before = document.snapshot().to_dict()
    proposal = workspace.changes()
    assert any(issue.level == "error" for issue in proposal.diagnostics)
    with pytest.raises(ValueError):
        apply_source_changes(document, proposal)
    assert document.program.to_dict() == before
    assert not document.history.past


def test_manual_change_and_project_switch_reject_stale_proposal(document):
    workspace = SourceWorkspaceService(document)
    workspace.stage_source(code_path(workspace), workspace.read_source(code_path(workspace)) + '\n打印输出 ("Agent")\n')
    proposal = workspace.changes()
    document.program.assemblies[0].subroutines.append(Subroutine(name="人工新增"))
    before = document.snapshot().to_dict()
    with pytest.raises(ValueError, match="项目已发生变化"):
        apply_source_changes(document, proposal)
    assert document.program.to_dict() == before
    with pytest.raises(ValueError, match="项目已发生变化"):
        apply_source_changes(ProjectDocument(), proposal)


@pytest.mark.parametrize("path", ["../逃逸.su", "C:/外部.su", "/绝对.su", "a/../b.su", "a.py", "NUL.su"])
def test_source_creation_restricts_paths(document, path):
    workspace = SourceWorkspaceService(document)
    with pytest.raises(ValueError):
        workspace.create_source(path, ".版本 2\n\n.程序集 新建\n")


def test_tampered_change_is_rechecked_on_apply(document):
    workspace = SourceWorkspaceService(document)
    path = code_path(workspace)
    file = next(item for item in workspace.list_files() if item.path == path)
    change = SourceChange(path, file.id, "伪造旧版本", workspace.read_source(path))
    proposal = replace(workspace.changes(), changes=(change,))
    with pytest.raises(ValueError, match="源码版本不一致"):
        apply_source_changes(document, proposal)
    assert not document.history.past


def test_search_reads_staged_text_and_case_insensitive_paths(document):
    workspace = SourceWorkspaceService(document)
    workspace.create_source("Extra.su", ".版本 2\n\n.程序集 额外\n.子程序 新方法\n")
    assert "新方法" in workspace.read_source("extra.SU")
    assert workspace.search("新方法")[0]["path"] == "Extra.su"
    with pytest.raises(ValueError, match="源码已存在"):
        workspace.create_source("extra.su", ".版本 2\n\n.程序集 额外\n")


def test_create_source_does_not_overwrite_unregistered_disk_file(document, tmp_path):
    document.path = tmp_path / "项目.suproj"
    existing = tmp_path / "已有.su"
    existing.write_text("必须保留", encoding="utf-8")
    workspace = SourceWorkspaceService(document)
    with pytest.raises(ValueError, match="磁盘文件占用"):
        workspace.create_source("已有.su", ".版本 2\n\n.程序集 新建\n")
    assert existing.read_text(encoding="utf-8") == "必须保留"


def test_declaration_source_edit_round_trip():
    document = ProjectDocument.create_default()
    workspace = SourceWorkspaceService(document)
    file = next(item for item in workspace.list_files() if item.kind == "globals")
    workspace.stage_source(file.path, ".版本 2\n\n.全局变量 全局计数, 整数型\n")
    assert apply_source_changes(document, workspace.changes())
    assert ".全局变量 全局计数, 整数型" in document.read_code_file_source(file.id)
    assert document.undo()
    assert "全局计数" not in document.read_code_file_source(file.id)


def test_new_file_requires_explicit_module_header(document):
    workspace = SourceWorkspaceService(document)
    workspace.create_source("空.su", ".版本 2\n\n")
    changes = workspace.changes()
    assert any("显式声明" in item.message for item in changes.diagnostics)
    with pytest.raises(ValueError, match="显式声明"):
        apply_source_changes(document, changes)


def test_project_instructions_only_read_root_utf8_file(document, tmp_path):
    document.path = tmp_path / "项目.suproj"
    (tmp_path / "AGENTS.md").write_bytes("\ufeff# 团队规则\r\n保留中文备注".encode())
    nested = tmp_path / "源码"
    nested.mkdir()
    (nested / "AGENTS.md").write_text("不能采用", encoding="utf-8")

    instructions = load_project_instructions(document.path)

    assert [(item.source, item.content) for item in instructions] == [
        ("AGENTS.md", "# 团队规则\n保留中文备注"),
    ]
    workspace = SourceWorkspaceService(document, project_instructions=instructions)
    assert workspace.project_instructions() == instructions


def test_project_instructions_reject_oversize_invalid_encoding_and_external_link(document, tmp_path):
    document.path = tmp_path / "项目.suproj"
    instructions = tmp_path / "AGENTS.md"
    instructions.write_bytes(b"x" * (MAX_PROJECT_INSTRUCTION_BYTES + 1))
    assert not load_project_instructions(document.path)

    instructions.write_bytes(b"\xff\xfe\x00")
    assert not load_project_instructions(document.path)

    instructions.unlink()
    external = tmp_path.parent / "external-agent-instructions.md"
    external.write_text("不能采用", encoding="utf-8")
    try:
        instructions.symlink_to(external)
    except OSError:
        pytest.skip("当前环境不允许创建文件符号链接")
    assert not load_project_instructions(document.path)


def test_build_check_uses_staged_candidate_without_modifying_active_document(document):
    received = []

    def check(program, cancellation):
        received.append(program)
        return BuildCheckResult(True, False, "检查通过")

    workspace = SourceWorkspaceService(document, build_checker=check)
    path = code_path(workspace)
    workspace.stage_source(path, workspace.read_source(path) + '\n打印输出 ("候选")\n')

    result = workspace.check_build(Event())

    assert result.success
    assert '打印输出 ("候选")' in ProjectDocument(received[0]).read_source()
    assert "候选" not in document.read_source()
