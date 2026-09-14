"""源码转换管线失败边界测试。"""

from compiler.cpp_generator import CppProject
from converter.pipeline import SourceConverter
from model.ast import Assembly, Program


class FailingSerializer:
    def deserialize(self, _source):
        raise UnicodeError("invalid text")


class FailingGenerator:
    def generate(self, _program, _project_root=None, _generated_root=None):
        raise OSError("disk unavailable")


def test_parse_converts_serializer_failure_to_diagnostic():
    """验证解析异常不会越过转换边界。"""
    result = SourceConverter(serializer=FailingSerializer()).parse("source")
    assert result.success is False
    assert result.diagnostics[0].code == "parse_failed"
    assert "invalid text" in result.diagnostics[0].message


def test_convert_stops_before_generator_when_validation_fails():
    """验证模型校验失败时不执行生成器。"""
    generator = FailingGenerator()
    result = SourceConverter(generator=generator).convert(Program(name=""))
    assert result.success is False
    assert any(item.code == "empty_name" for item in result.diagnostics)
    assert not any(item.code == "generation_failed" for item in result.diagnostics)


def test_convert_converts_generator_failure_to_diagnostic():
    """验证生成异常以结构化诊断返回。"""
    result = SourceConverter(generator=FailingGenerator()).convert(
        Program(name="demo", assemblies=[Assembly(name="main")])
    )
    assert result.success is False
    assert result.diagnostics[-1].code == "generation_failed"
    assert "disk unavailable" in result.diagnostics[-1].message


def test_failed_conversion_cannot_write_output(tmp_path):
    """验证失败结果不会产生输出目录。"""
    result = SourceConverter(generator=FailingGenerator()).convert(
        Program(name="demo", assemblies=[Assembly(name="main")])
    )
    try:
        result.write_to(tmp_path / "generated")
    except ValueError as error:
        assert "转换未成功" in str(error)
    else:
        raise AssertionError("失败转换不得写出文件")
    assert not (tmp_path / "generated").exists()


def test_success_result_writes_generated_project(tmp_path):
    """验证成功结果仍可写出生成工程。"""

    class Generator:
        def generate(self, _program, _project_root=None, _generated_root=None):
            return CppProject("demo")

    result = SourceConverter(generator=Generator()).convert(
        Program(name="demo", assemblies=[Assembly(name="main")])
    )
    assert result.success is True
    written = result.write_to(tmp_path / "generated")
    assert [path.name for path in written] == ["CMakeLists.txt"]
