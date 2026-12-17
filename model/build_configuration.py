from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path, PureWindowsPath
from typing import Any, ClassVar


@dataclass(slots=True)
class BuildConfiguration:
    """项目级构建与运行设置，保存于 Program.metadata["build_configuration"]。

    修改字段或默认值时同步环境对话框与配置说明。
    跨项目字体与配色由 EditorSettings 管理，不在此处持久化。
    """

    CONFIGURATIONS: ClassVar[tuple[str, ...]] = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
    PLATFORMS: ClassVar[tuple[str, ...]] = ("x64", "Win32", "ARM64", "native")
    CMAKE_GENERATORS: ClassVar[tuple[str, ...]] = ("Visual Studio 17 2022", "Ninja", "Ninja Multi-Config")
    # IDE 缓存、生成源码与默认运行目录位于项目内，随项目移动而重新解析。
    IDE_DIRECTORY: ClassVar[str] = ".sulang"
    # 发布产物按平台和配置隔离；Debug 构建使用 .sulang/build/<平台>/Debug。
    DEFAULT_BUILD_DIR: ClassVar[str] = "build"
    DEFAULT_OUTPUT_DIR: ClassVar[str] = f"{IDE_DIRECTORY}/generated/cpp"
    DEFAULT_DEBUG_DIR: ClassVar[str] = f"{IDE_DIRECTORY}/debug"

    name: str = "Debug"
    # 生成器设置供 CMake 导出使用。
    generator: str = "cmake"
    # 空值交给工具链检测；指定路径只影响当前项目，不修改系统 PATH。
    compiler: str = ""
    platform: str = "x64"
    build_dir: str = DEFAULT_BUILD_DIR
    output_dir: str = DEFAULT_OUTPUT_DIR
    # 默认运行目录须与构建、生成目录互不包含，避免运行清理影响生成文件。
    debug_dir: str = DEFAULT_DEBUG_DIR
    # 只覆盖编译/运行子进程环境，键按 Windows 规则不区分大小写。
    environment: dict[str, str] = field(default_factory=dict)
    cmake_path: str = "cmake"
    cmake_generator: str = "Visual Studio 17 2022"
    # 开启时由检测及安装流程选择工具；关闭后优先保留项目明确指定的工具。
    auto_toolchain: bool = True
    # 编译与调试默认使用稳定 ID 哈希符号；关闭后生成可读源码名称。
    hash_build_symbols: bool = True
    # 空调试器/程序路径由工具链及本次构建结果推导；参数逐项传递，不作 shell 拼接。
    debugger: str = ""
    executable: str = ""
    arguments: list[str] = field(default_factory=list)
    # 空值使用 debug_dir；显式指定时允许项目外目录，不改变生成产物位置。
    working_directory: str = ""
    # 单位秒，允许 5～86400；用于受控构建/工具进程，并非用户程序的最大运行时长。
    process_timeout: int = 300
    # 单位秒，允许 10～3600；控制自动恢复副本，不等于保存正式项目文件。
    autosave_interval: int = 60

    @classmethod
    def ide_root(cls, project_root: str | Path) -> Path:
        """返回当前项目的 IDE 缓存根目录。"""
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
        # 解析符号链接和目录联接后重新检查重叠，避免运行目录实际指向生成文件。
        self.resolve_directories(root)
        return (root / self.debug_dir).resolve()

    def resolve_working_directory(self, project_root: str | Path) -> Path:
        """优先使用项目指定工作目录，否则使用 IDE 默认运行目录。"""
        self.validate()
        if not self.working_directory:
            return self.resolve_debug_directory(project_root)
        return (Path(project_root).resolve() / self.working_directory).resolve()

    def platform_directory(self) -> str:
        """返回稳定的产物平台目录名，避免 ARM64 与 x64 共用目录。"""
        return {"Win32": "32", "x64": "64", "ARM64": "ARM64"}[self.platform]

    def resolve_build_cache_directory(self, project_root: str | Path) -> Path:
        """解析当前平台和配置的 IDE 构建缓存。"""
        root = Path(project_root).resolve()
        cache = (self.ide_root(root) / "build" / self.platform_directory() / self.name).resolve()
        if cache == root or not cache.is_relative_to(root):
            raise ValueError("构建缓存目录解析后超出项目目录")
        return cache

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
        configuration = cls(**values)
        configuration.validate()
        # 编辑配置时只能通过文档事务写回，避免直接改写清单中的容器。
        configuration.environment = dict(configuration.environment)
        configuration.arguments = list(configuration.arguments)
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
        # CMake 字段用于兼容及导出；普通构建直接调用原生 C++ 编译器。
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
            # 只有首级可使用 .sulang；版本控制和虚拟环境等隐藏目录仍受保护。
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

    def resolve_directories(self, project_root: str | Path, *, debug_build: bool = False) -> tuple[Path, Path]:
        self.validate()
        root = Path(project_root).resolve()
        output = (root / self.output_dir).resolve()
        platform_directory = self.platform_directory()
        # Debug 放在 IDE 缓存中，发布配置写入项目 build/<平台>/<配置>，
        # 避免 Release、RelWithDebInfo 和 MinSizeRel 互相覆盖。
        build = (self.resolve_build_cache_directory(root) if self.name == "Debug"
                 else (root / self.build_dir / platform_directory / self.name).resolve())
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
        if debug_build:
            # 调试输出宏会改变目标文件。调试版本独立缓存，清理当前配置时一并删除。
            session = self.resolve_build_cache_directory(root) / ".debug-session"
            generated, binaries = session / "generated", session / "bin"
            if any(path.resolve() != path for path in (session, generated, binaries)):
                raise ValueError("调试产物目录不能重定向")
            for path in (output, debug):
                if session == path or session in path.parents or path in session.parents:
                    raise ValueError("调试产物目录与生成或运行目录发生重叠")
            if session == build or session in build.parents:
                raise ValueError("调试产物目录与构建目录发生重叠")
            return generated, binaries
        return output, build

