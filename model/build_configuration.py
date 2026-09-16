from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path, PureWindowsPath
from typing import Any, ClassVar


@dataclass(slots=True)
class BuildConfiguration:
    """Project-owned build and launch settings, independent of Qt and the compiler."""

    CONFIGURATIONS: ClassVar[tuple[str, ...]] = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
    PLATFORMS: ClassVar[tuple[str, ...]] = ("x64", "Win32", "ARM64", "native")
    CMAKE_GENERATORS: ClassVar[tuple[str, ...]] = ("Visual Studio 17 2022", "Ninja", "Ninja Multi-Config")
    # All files produced by the IDE live below one project-local directory.
    # Keeping these paths together makes a project portable and means users do
    # not have to choose build/generated locations before the first build.
    IDE_DIRECTORY: ClassVar[str] = ".sulang"
    # Build products are intentionally kept at the project root and separated
    # by target bitness.  IDE metadata/generated sources remain in .sulang.
    DEFAULT_BUILD_DIR: ClassVar[str] = "build"
    DEFAULT_OUTPUT_DIR: ClassVar[str] = f"{IDE_DIRECTORY}/generated/cpp"
    DEFAULT_DEBUG_DIR: ClassVar[str] = f"{IDE_DIRECTORY}/debug"

    name: str = "Debug"
    generator: str = "cmake"
    compiler: str = ""
    platform: str = "x64"
    build_dir: str = DEFAULT_BUILD_DIR
    output_dir: str = DEFAULT_OUTPUT_DIR
    # Default working directory for launched programs, kept separate from
    # generated source files and CMake's build cache.
    debug_dir: str = DEFAULT_DEBUG_DIR
    environment: dict[str, str] = field(default_factory=dict)
    cmake_path: str = "cmake"
    cmake_generator: str = "Visual Studio 17 2022"
    auto_toolchain: bool = True
    # 编译与调试默认使用稳定 ID 哈希符号；关闭后生成可读源码名称。
    hash_build_symbols: bool = True
    debugger: str = ""
    executable: str = ""
    arguments: list[str] = field(default_factory=list)
    working_directory: str = ""
    process_timeout: int = 300
    autosave_interval: int = 60

    @classmethod
    def ide_root(cls, project_root: str | Path) -> Path:
        """Return the project-local directory reserved for IDE artifacts."""
        return Path(project_root).resolve() / cls.IDE_DIRECTORY

    @classmethod
    def default_debug_dir(cls, project_root: str | Path) -> Path:
        return cls.ide_root(project_root) / "debug"

    def __post_init__(self) -> None:
        # 构造与 replace() 时统一规范化平台别名，保持校验方法无副作用。
        if self.platform == "native":
            self.platform = "x64"

    def resolve_debug_directory(self, project_root: str | Path) -> Path:
        root = Path(project_root).resolve()
        # Include resolved overlap checks: a junction or symlink inside the
        # project can otherwise make the run directory point at generated files.
        self.resolve_directories(root)
        return (root / self.debug_dir).resolve()

    def resolve_working_directory(self, project_root: str | Path) -> Path:
        """Use the IDE run directory unless the project chose a working directory."""
        self.validate()
        if not self.working_directory:
            return self.resolve_debug_directory(project_root)
        return (Path(project_root).resolve() / self.working_directory).resolve()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object = None) -> BuildConfiguration:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("构建环境必须是配置对象")  # noqa: TRY004
        if "dry_run" in data:
            raise ValueError("已移除预演模式配置，请使用直接编译")
        defaults = cls()
        values: dict[str, Any] = {
            item.name: data.get(item.name, getattr(defaults, item.name)) for item in fields(cls)
        }
        # Migrate persisted profiles from the pre-SuLang layout in memory.
        # The next save writes only the new project-local paths.
        for key, replacement in (("build_dir", "build"), ("output_dir", ".sulang/generated/cpp"),
                                 ("debug_dir", ".sulang/debug")):
            value = str(values.get(key, ""))
            if value.casefold().startswith(".eide/") or value.casefold().startswith(".eide\\"):
                values[key] = replacement
        if "auto_toolchain" not in data and any(name in data for name in ("cmake_generator", "compiler", "cmake_path")):
            # Legacy profiles did not record whether tools were selected
            # automatically. Preserve their saved selections until opted in.
            values["auto_toolchain"] = False
        configuration = cls(**values)
        configuration.validate()
        return configuration

    def validate(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if item.name not in {
                "environment", "arguments", "auto_toolchain", "hash_build_symbols",
                "process_timeout", "autosave_interval",
            } and (
                not isinstance(value, str) or any(character in value for character in "\0\r\n")
            ):
                raise ValueError(f"配置字段 {item.name} 必须是不含换行的文本")
        if self.name not in self.CONFIGURATIONS:
            raise ValueError(f"不支持的构建配置：{self.name}")
        if self.platform not in self.PLATFORMS:
            raise ValueError(f"不支持的目标平台：{self.platform}")
        # CMake fields are retained only for loading old project profiles.
        # Normal builds use the configured native C++ compiler directly.
        if not isinstance(self.process_timeout, int) or isinstance(self.process_timeout, bool) or not 5 <= self.process_timeout <= 86400:
            raise ValueError("进程超时必须是 5 到 86400 秒之间的整数")
        if not isinstance(self.autosave_interval, int) or isinstance(self.autosave_interval, bool) or not 10 <= self.autosave_interval <= 3600:
            raise ValueError("自动保存间隔必须是 10 到 3600 秒之间的整数")
        if not isinstance(self.auto_toolchain, bool):
            raise ValueError("自动工具链选项必须为布尔值")  # noqa: TRY004
        if not isinstance(self.hash_build_symbols, bool):
            raise ValueError("构建符号哈希选项必须为布尔值")  # noqa: TRY004
        if not isinstance(self.arguments, list) or any(
            not isinstance(argument, str) or "\0" in argument for argument in self.arguments
        ):
            raise ValueError("运行参数必须为不含空字符的字符串列表")
        if not isinstance(self.environment, dict):
            raise ValueError("环境变量必须为名称和值的映射")  # noqa: TRY004
        names: set[str] = set()
        for name, value in self.environment.items():
            if not isinstance(name, str) or not name or any(character.isspace() or character in "=\0" for character in name):
                raise ValueError("环境变量名称不能为空、包含空白或等号")
            if not isinstance(value, str) or "\0" in value or "\n" in value or "\r" in value:
                raise ValueError(f"环境变量 {name} 的值必须是不含换行的文本")
            if name.casefold() in names:
                raise ValueError(f"环境变量名称重复：{name}")
            names.add(name.casefold())
        for label, value in (("构建目录", self.build_dir), ("生成目录", self.output_dir), ("调试目录", self.debug_dir)):
            path = PureWindowsPath(value)
            if not value.strip() or path.anchor or ".." in path.parts or not path.parts:
                raise ValueError(f"{label}必须是项目内的非空相对目录")
            if len(path.parts) == 1 and path.parts[0].casefold() == self.IDE_DIRECTORY:
                raise ValueError(f"{label}必须使用 {self.IDE_DIRECTORY} 下的独立子目录")
            reserved = {"con", "prn", "aux", "nul", *(f"com{number}" for number in range(1, 10)),
                        *(f"lpt{number}" for number in range(1, 10))}
            # Only the first component may name the reserved IDE root.  Hidden
            # source-control/virtual-environment directories remain protected.
            if any((part.startswith(".") and not (index == 0 and part.casefold() == self.IDE_DIRECTORY))
                   or part.endswith((".", " "))
                   or part.split(".")[0].casefold() in reserved
                   or any(character in part for character in ':*?"<>|') for index, part in enumerate(path.parts)):
                raise ValueError(f"{label}不能指向隐藏目录或特殊路径")
        build = PureWindowsPath(self.build_dir)
        output = PureWindowsPath(self.output_dir)
        debug = PureWindowsPath(self.debug_dir)
        if build == output or build in output.parents or output in build.parents:
            raise ValueError("构建目录和生成目录不能相同或互相包含")
        if debug == output or debug in output.parents or output in debug.parents:
            raise ValueError("调试目录和生成目录不能相同或互相包含")
        if debug == build or debug in build.parents or build in debug.parents:
            raise ValueError("调试目录和构建目录不能相同或互相包含")

    def resolve_directories(self, project_root: str | Path) -> tuple[Path, Path]:
        self.validate()
        root = Path(project_root).resolve()
        output = (root / self.output_dir).resolve()
        bitness = "32" if self.platform.casefold() == "win32" else "64"
        # Debug is an IDE cache under .sulang. Release-like configurations
        # publish their target beneath the project-level build/bitness root.
        if self.name == "Debug":
            build = (root / self.IDE_DIRECTORY / "build" / bitness / self.name).resolve()
        else:
            build = (root / self.build_dir / bitness).resolve()
        debug = (root / self.debug_dir).resolve()
        for target in (output, build, debug):
            if target == root or not target.is_relative_to(root):
                raise ValueError("构建、生成或调试目录解析后超出项目目录")
        if output == build or output in build.parents or build in output.parents:
            raise ValueError("构建与生成目录解析后发生重叠")
        if debug == output or debug in output.parents or output in debug.parents:
            raise ValueError("调试与生成目录解析后发生重叠")
        if debug == build or debug in build.parents or build in debug.parents:
            raise ValueError("调试与构建目录解析后发生重叠")
        return output, build

