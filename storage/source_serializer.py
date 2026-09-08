from __future__ import annotations

from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable


class SourceSerializer:
    """Serialize and parse the stable, human-readable e_ide source format."""

    VERSION_LINE = ".版本 2"

    def serialize(self, program: Program) -> str:
        lines = [self.VERSION_LINE, f".项目 {program.name}"]
        if program.description:
            lines.append(f".说明 {program.description}")
        for assembly in program.assemblies:
            lines.append("")
            lines.append(f".程序集 {assembly.name}" + self._remark(assembly.remark))
            for variable in assembly.global_variables:
                lines.append(self._global_variable_line(variable))
            for type_definition in assembly.type_definitions:
                lines.append(f".数据类型 {type_definition.name}, {type_definition.kind}" + self._remark(type_definition.remark))
                for member in type_definition.members:
                    lines.append(f".成员 {member.name}, {self._variable_flags(member.type.name, member.is_static, member.is_array)}" + self._remark(member.remark))
            for subroutine in assembly.subroutines:
                lines.append("")
                lines.extend(self.serialize_subroutine_lines(subroutine))
        return "\n".join(lines).rstrip() + "\n"

    def serialize_subroutine(self, subroutine: Subroutine, assembly_name: str | None = None) -> str:
        lines = []
        if assembly_name:
            lines.append(f".程序集 {assembly_name}")
            lines.append("")
        lines.extend(self.serialize_subroutine_lines(subroutine))
        return "\n".join(lines).rstrip() + "\n"

    def serialize_subroutine_lines(self, subroutine: Subroutine) -> list[str]:
        signature = [subroutine.name, subroutine.return_type.name]
        if subroutine.is_public:
            signature.append("公开")
        if subroutine.is_package:
            signature.append("易包")
        lines = [f".子程序 {', '.join(signature)}" + self._remark(subroutine.remark)]
        for parameter in subroutine.parameters:
            flags = [parameter.type.name]
            if parameter.is_by_ref:
                flags.append("参考")
            if parameter.is_nullable:
                flags.append("可空")
            if parameter.is_array:
                flags.append("数组")
            lines.append(f".参数 {parameter.name}, {', '.join(flags)}" + self._remark(parameter.remark))
        for variable in subroutine.variables:
            lines.append(f".局部变量 {variable.name}, {self._variable_flags(variable.type.name, variable.is_static, variable.is_array)}" + self._remark(variable.remark))
        lines.extend(self._statement_line(statement) for statement in subroutine.statements)
        return lines

    def deserialize(self, source: str) -> Program:
        program = Program(name="未命名项目")
        current_assembly: Assembly | None = None
        current_subroutine: Subroutine | None = None
        current_type: TypeDefinition | None = None

        for raw_line in source.splitlines():
            preserved = raw_line.rstrip("\r\n")
            line = preserved.strip()
            if not line or line == self.VERSION_LINE:
                continue
            line, remark = self._split_remark(line)
            if line.startswith(".项目 "):
                program.name = line[4:].strip()
                continue
            if line.startswith(".说明 "):
                program.description = line[4:].strip()
                continue
            if line.startswith(".程序集 "):
                current_assembly = Assembly(name=line[5:].strip(), remark=remark)
                program.assemblies.append(current_assembly)
                current_subroutine = None
                current_type = None
                continue
            if line.startswith(".数据类型 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                value = line[6:].strip()
                parts = self._parts(value)
                current_type = TypeDefinition(name=parts[0] if parts else "新数据类型", kind=parts[1] if len(parts) > 1 else "struct", remark=remark)
                current_assembly.type_definitions.append(current_type)
                current_subroutine = None
                continue
            if line.startswith(".成员 ") and current_type is not None:
                parts = self._parts(line[4:].strip())
                current_type.members.append(self._parse_variable_parts(parts, remark))
                continue
            if line.startswith(".全局变量 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                current_assembly.global_variables.append(self._parse_variable_parts(self._parts(line[6:].strip()), remark))
                current_subroutine = None
                current_type = None
                continue
            if line.startswith(".子程序 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                parts = self._parts(line[4:].strip())
                current_subroutine = Subroutine(
                    name=parts[0] if parts else "新子程序",
                    return_type=DataType(parts[1]) if len(parts) > 1 else DataType(),
                    is_public="公开" in parts[2:],
                    is_package="易包" in parts[2:],
                    remark=remark,
                )
                current_assembly.subroutines.append(current_subroutine)
                current_type = None
                continue
            if line.startswith(".参数 ") and current_subroutine:
                current_subroutine.parameters.append(self._parse_parameter_parts(self._parts(line[4:].strip()), remark))
                continue
            if line.startswith(".局部变量 ") and current_subroutine:
                current_subroutine.variables.append(self._parse_variable_parts(self._parts(line[6:].strip()), remark))
                continue
            if current_subroutine:
                current_subroutine.statements.append(Statement(kind=self._statement_kind(line), text=preserved))

        if not program.assemblies:
            program.assemblies.append(Assembly())
        return program

    def deserialize_subroutine(self, source: str) -> Subroutine:
        program = self.deserialize(source)
        subroutine = next(program.all_subroutines(), None)
        if subroutine is None:
            raise ValueError("源码中没有 .子程序 定义")
        return subroutine

    def _ensure_assembly(self, program: Program, current: Assembly | None) -> Assembly:
        if current is not None:
            return current
        current = Assembly()
        program.assemblies.append(current)
        return current

    def _parse_parameter_parts(self, parts: list[str], remark: str) -> Parameter:
        return Parameter(
            name=parts[0] if parts else "参数",
            type=DataType(parts[1] if len(parts) > 1 else "通用型"),
            is_by_ref="参考" in parts[2:],
            is_nullable="可空" in parts[2:],
            is_array="数组" in parts[2:],
            remark=remark,
        )

    def _parse_variable_parts(self, parts: list[str], remark: str) -> Variable:
        return Variable(
            name=parts[0] if parts else "变量",
            type=DataType(parts[1] if len(parts) > 1 else "通用型"),
            is_static="静态" in parts[2:],
            is_array="数组" in parts[2:],
            remark=remark,
        )

    def _variable_flags(self, type_name: str, is_static: bool, is_array: bool) -> str:
        flags = [type_name]
        if is_static:
            flags.append("静态")
        if is_array:
            flags.append("数组")
        return ", ".join(flags)

    def _statement_kind(self, text: str) -> str:
        if text.startswith(".如果"):
            return "if"
        if text.startswith(".计次循环首") or text.startswith(".循环"):
            return "loop"
        if text.startswith("返回") or text.startswith(".返回"):
            return "return"
        if text.startswith("跳出循环"):
            return "break"
        return "raw"

    def _statement_line(self, statement: Statement) -> str:
        if statement.kind in {"if", "loop"} and not statement.text.lstrip().startswith("."):
            indentation = statement.text[: len(statement.text) - len(statement.text.lstrip())]
            return f"{indentation}.{statement.text.lstrip()}"
        return statement.text

    def _global_variable_line(self, variable: Variable) -> str:
        return f".全局变量 {variable.name}, {self._variable_flags(variable.type.name, variable.is_static, variable.is_array)}" + self._remark(variable.remark)

    def _parts(self, value: str) -> list[str]:
        return [item.strip() for item in value.split(",") if item.strip()]

    def _remark(self, remark: str) -> str:
        return f"  // {remark}" if remark else ""

    def _split_remark(self, line: str) -> tuple[str, str]:
        if "//" not in line:
            return line, ""
        value, remark = line.split("//", 1)
        return value.rstrip(), remark.strip()
