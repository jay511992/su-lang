"""model.build_configuration 的配置校验与迁移边界测试。"""

import pytest

from model.build_configuration import BuildConfiguration


def test_from_dict_migrates_legacy_eide_paths():
    config = BuildConfiguration.from_dict({"build_dir": ".eide/build"})
    assert config.build_dir == "build"


def test_from_dict_rejects_non_mapping():
    with pytest.raises(ValueError):
        BuildConfiguration.from_dict("Debug")


def test_validate_rejects_invalid_configuration_name():
    with pytest.raises(ValueError):
        BuildConfiguration(name="NotAConfig").validate()


def test_post_init_normalizes_native_platform():
    assert BuildConfiguration(platform="native").platform == "x64"


def test_resolve_directories_returns_distinct_paths(tmp_path):
    output, build = BuildConfiguration(auto_toolchain=False).resolve_directories(tmp_path)
    assert output != build
    assert output.is_relative_to(tmp_path)
    assert build.is_relative_to(tmp_path)


def test_validate_rejects_overlapping_directories():
    config = BuildConfiguration(build_dir="build", output_dir="build", debug_dir="debug")
    with pytest.raises(ValueError):
        config.validate()


def test_hash_build_symbols_defaults_on_and_roundtrips():
    assert BuildConfiguration().hash_build_symbols is True

    restored = BuildConfiguration.from_dict(
        BuildConfiguration(hash_build_symbols=False).to_dict()
    )

    assert restored.hash_build_symbols is False


def test_validate_rejects_non_boolean_hash_build_symbols():
    config = BuildConfiguration()
    config.hash_build_symbols = "yes"  # type: ignore[assignment]

    with pytest.raises(ValueError, match="构建符号哈希选项"):
        config.validate()
