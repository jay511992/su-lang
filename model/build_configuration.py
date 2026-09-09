from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path, PureWindowsPath
from typing import ClassVar


@dataclass(slots=True)
class BuildConfiguration:
    """Project-owned build and launch settings, independent of Qt and the compiler."""

    CONFIGURATIONS: ClassVar[tuple[str, ...]] = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
    PLATFORMS: ClassVar[tuple[str, ...]] = ("x64", "Win32", "ARM64", "native")
    CMAKE_GENERATORS: ClassVar[tuple[str, ...]] = ("Visual Studio 17 2022", "Ninja", "Ninja Multi-Config")

    name: str = "Debug"
    generator: str = "cmake"
    compiler: str = ""
    platform: str = "x64"
    build_dir: str = "build"
    output_dir: str = "generated/cpp"
    environment: dict[str, str] = field(default_factory=dict)
    cmake_path: str = "cmake"
    cmake_generator: str = "Visual Studio 17 2022"
    dry_run: bool = True
    debugger: str = ""
    executable: str = ""
    arguments: list[str] = field(default_factory=list)
    working_directory: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object = None) -> BuildConfiguration:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("构建环境必须是配置对象")
        defaults = cls()
        values = {item.name: data.get(item.name, getattr(defaults, item.name)) for item in fields(cls)}
        configuration = cls(**values)
        configuration.validate()
        return cls(**configuration.to_dict())

    def validate(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if item.name not in {"environment", "arguments", "dry_run"}:
                if not isinstance(value, str) or any(character in value for character in "\0\r\n"):
                    raise ValueError(f"配置字段 {item.name} 必须是不含换行的文本")
        if self.name not in self.CONFIGURATIONS:
            raise ValueError(f"不支持的构建配置：{self.name}")
        if self.platform not in self.PLATFORMS:
            raise ValueError(f"不支持的目标平台：{self.platform}")
        if self.generator != "cmake" or self.cmake_generator not in self.CMAKE_GENERATORS:
            raise ValueError("请选择受支持的 CMake 生成器")
        if not self.cmake_path.strip():
            raise ValueError("CMake 路径不能为空")
        if not isinstance(self.dry_run, bool):
            raise ValueError("构建预演选项必须为布尔值")
        if self.cmake_generator.startswith("Visual Studio"):
            if self.platform == "native":
                raise ValueError("Visual Studio 生成器需要明确的 x64、Win32 或 ARM64 平台")
            if self.compiler:
                raise ValueError("Visual Studio 生成器使用其 MSVC 工具链；自定义编译器请选择 Ninja")
        elif self.platform != "native":
            raise ValueError("Ninja 使用当前编译器环境的架构，请选择 native 平台")
        if not isinstance(self.arguments, list) or any(
            not isinstance(argument, str) or "\0" in argument for argument in self.arguments
        ):
            raise ValueError("运行参数必须为不含空字符的字符串列表")
        if not isinstance(self.environment, dict):
            raise ValueError("环境变量必须为名称和值的映射")
        names: set[str] = set()
        for name, value in self.environment.items():
            if not isinstance(name, str) or not name or any(character.isspace() or character in "=\0" for character in name):
                raise ValueError("环境变量名称不能为空、包含空白或等号")
            if not isinstance(value, str) or "\0" in value or "\n" in value or "\r" in value:
                raise ValueError(f"环境变量 {name} 的值必须是不含换行的文本")
            if name.casefold() in names:
                raise ValueError(f"环境变量名称重复：{name}")
            names.add(name.casefold())
        for label, value in (("构建目录", self.build_dir), ("生成目录", self.output_dir)):
            path = PureWindowsPath(value)
            if not value.strip() or path.anchor or ".." in path.parts or not path.parts:
                raise ValueError(f"{label}必须是项目内的非空相对目录")
            reserved = {"con", "prn", "aux", "nul", *(f"com{number}" for number in range(1, 10)),
                        *(f"lpt{number}" for number in range(1, 10))}
            if any(part.startswith(".") or part.endswith((".", " "))
                   or part.split(".")[0].casefold() in reserved
                   or any(character in part for character in ':*?"<>|') for part in path.parts):
                raise ValueError(f"{label}不能指向隐藏目录或特殊路径")
        build = PureWindowsPath(self.build_dir)
        output = PureWindowsPath(self.output_dir)
        if build == output or build in output.parents or output in build.parents:
            raise ValueError("构建目录和生成目录不能相同或互相包含")

    def resolve_directories(self, project_root: str | Path) -> tuple[Path, Path]:
        self.validate()
        root = Path(project_root).resolve()
        output = (root / self.output_dir).resolve()
        build = (root / self.build_dir / self.platform / self.name).resolve()
        for target in (output, build):
            if target == root or not target.is_relative_to(root):
                raise ValueError("构建或生成目录解析后超出项目目录")
        if output == build or output in build.parents or build in output.parents:
            raise ValueError("构建与生成目录解析后发生重叠")
        return output, build
