"""验证项目生命周期服务的依赖边界。"""

from pathlib import Path

from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.project_service import ProjectService
from state.document import ProjectDocument


class FakeSerializer:
    """记录源码反序列化调用的替身。"""

    def __init__(self, program: Program):
        self.program = program
        self.sources: list[str] = []

    def deserialize(self, source: str) -> Program:
        """记录源码并返回预设 AST。

        参数：
            source: 待解析的源码文本。
        返回：
            预设的项目 AST。
        """
        self.sources.append(source)
        return self.program


class FakeRecovery:
    """记录恢复操作调用的替身。"""

    def __init__(self):
        self.calls: list[tuple[str, ProjectDocument]] = []

    def save(self, document: ProjectDocument) -> Path | None:
        """记录自动保存请求。

        参数：
            document: 待保存的项目文档。
        返回：
            模拟的恢复文件路径。
        """
        self.calls.append(("save", document))
        return Path("recovery.suproj")

    def recover(self, document: ProjectDocument) -> bool:
        """记录恢复请求并返回成功。

        参数：
            document: 待恢复的项目文档。
        返回：
            表示恢复成功的布尔值。
        """
        self.calls.append(("recover", document))
        return True

    def discard(self, document: ProjectDocument) -> None:
        """记录删除恢复副本请求。

        参数：
            document: 待清理的项目文档。
        返回：
            无。
        """
        self.calls.append(("discard", document))


def test_create_preserves_program_initialization():
    """验证创建服务会保留传入 AST 并执行文档初始化。"""
    program = Program(name="测试项目")
    document = ProjectService().create(program)

    assert document.program is program
    assert document.path is None


def test_open_source_uses_injected_serializer_and_project_path(tmp_path):
    """验证源码打开使用注入序列化器并转换为项目路径。"""
    source_path = tmp_path / "示例.su"
    source_path.write_text("源码内容", encoding="utf-8")
    serializer = FakeSerializer(Program(name="源码项目"))

    document = ProjectService(serializer=serializer).open(source_path)

    assert serializer.sources == ["源码内容"]
    assert document.path == tmp_path / "示例.suproj"
    assert document.program.name == "源码项目"


def test_open_project_delegates_to_project_document(monkeypatch, tmp_path):
    """验证项目文件打开委托给 ProjectDocument.load。"""
    path = tmp_path / "示例.suproj"
    expected = ProjectDocument.create_default()
    calls: list[Path] = []

    def fake_load(load_path):
        """记录项目加载路径并返回预设文档。

        参数：
            load_path: 待加载的项目路径。
        返回：
            预设项目文档。
        """
        calls.append(Path(load_path))
        return expected

    monkeypatch.setattr(ProjectDocument, "load", classmethod(lambda _cls, load_path: fake_load(load_path)))

    document = ProjectService().open(path)

    assert document is expected
    assert calls == [path]


def test_recovery_operations_use_injected_recovery_service():
    """验证自动保存、恢复和清理均通过恢复服务完成。"""
    recovery = FakeRecovery()
    document = ProjectDocument.create_default()
    service = ProjectService(recovery=recovery)

    assert service.autosave(document) == Path("recovery.suproj")
    assert service.recover(document) is True
    service.discard_recovery(document)

    assert [name for name, _document in recovery.calls] == ["save", "recover", "discard"]
    assert all(item is document for _name, item in recovery.calls)


def test_hash_build_symbols_option_persists_with_project(tmp_path):
    """构建符号开关应随 .suproj 保存并在重开后恢复。"""
    service = ProjectService()
    document = service.create(Program(name="符号配置项目"))
    document.set_build_configuration(BuildConfiguration(hash_build_symbols=False))

    path = service.save(document, tmp_path / "符号配置项目.suproj")
    reopened = service.open(path)

    assert reopened.get_build_configuration().hash_build_symbols is False
