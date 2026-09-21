"""直接编译缓存的依赖失效和真实工具链回归。"""

import subprocess
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppProject, GeneratedCppFile
from compiler.environment import process_environment, tool_environment
from compiler.object_cache import dependencies_unchanged, parse_dependencies
from model.ast import ModuleReference, Program
from model.build_configuration import BuildConfiguration


def test_make_dependencies_preserve_windows_paths_and_escapes():
    """依赖行支持 Windows 盘符、中文、空格、井号和续行。"""
    text = '__sulang_object__: main.cpp C:/源码/带\\ 空格.h \\\n C:/inc/含\\#号.h D:\\sdk\\header.h\n'
    assert parse_dependencies(text) == ['main.cpp', 'C:/源码/带 空格.h', 'C:/inc/含#号.h', 'D:\\sdk\\header.h']
    assert not dependencies_unchanged([[None, 1, 2]])
    assert not dependencies_unchanged([])


@pytest.mark.integration
def test_real_incremental_build_tracks_source_nested_header_and_failed_compile(tmp_path, monkeypatch):
    """源码库只重编译受影响文件，嵌套头变更和失败不能误用旧产物。"""
    compiler = Path(__file__).resolve().parents[1] / 'tools/mingw64/bin/g++.exe'
    if not compiler.is_file():
        pytest.skip('未安装随附 GCC 工具链')
    library = tmp_path / 'source library'
    (library / 'nested').mkdir(parents=True)
    header = library / 'nested/detail.h'
    header.write_text('#define VALUE 0\n', encoding='utf-8')
    helper = library / 'helper.cpp'
    helper_source = '#include "nested/detail.h"\nint helper() { return VALUE; }\n'
    helper.write_text(helper_source, encoding='utf-8')
    program = Program(name='cache_test', module_references=[ModuleReference(
        path=str(library), sources=['helper.cpp'],
    )])
    program.ensure_code_files()
    config = BuildConfiguration(auto_toolchain=False, compiler=str(compiler), process_timeout=30)
    source_dir, build_dir = config.resolve_directories(tmp_path)
    project = CppProject('cache_test', [GeneratedCppFile('main.cpp', 'int helper(); int main() { return helper(); }\n')])
    manager = BuildManager()
    monkeypatch.setattr(manager, 'generate', lambda *_args: (project, project.write_to(source_dir, include_cmake=False)))

    def build(operation='build'):
        result = manager.build(program, tmp_path, config, operation=operation)
        assert result.success, result.output
        return result

    def execute(result):
        return subprocess.run([str(result.output_path)], env=tool_environment(tmp_path, process_environment({})),
                              capture_output=True, timeout=10, check=False).returncode

    first = build()
    assert '编译 2 个' in first.output
    assert execute(first) == 0
    assert '复用现有产物' in build().output

    project.files[0].content = 'int helper(); int main() { return helper() + 1; }\n'
    changed = build()
    assert '编译 1 个' in changed.output and '复用 1 个' in changed.output
    assert execute(changed) == 1

    # detail.h 未出现在支持库清单，只能通过编译器依赖文件发现。
    header.write_text('#define VALUE 2\n', encoding='utf-8')
    changed = build()
    assert '编译 1 个' in changed.output
    assert execute(changed) == 3
    config.environment['SULANG_CACHE_TEST'] = 'changed'
    assert '编译 2 个' in build().output
    before = changed.output_path.read_bytes()
    helper.write_text(helper_source + '\ninvalid syntax!\n', encoding='utf-8')
    failed = manager.build(program, tmp_path, config)
    assert not failed.success
    assert failed.output_path.read_bytes() == before
    helper.write_text(helper_source, encoding='utf-8')
    assert '编译 2 个' in build('rebuild').output
    assert (build_dir / 'objects').is_dir()
    assert manager.build(program, tmp_path, config, operation='clean').success
    assert not build_dir.exists()
