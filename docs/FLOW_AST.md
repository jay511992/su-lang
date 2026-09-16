# 系统流程 AST

`model/flow_ast.py` 是 SuLang 流程命令的派生 AST。项目文件仍使用原有的
`Statement` 线性格式保存，流程 AST 在读取后按需构建，不改变现有文件格式。

```python
from model.flow_ast import build_flow_ast

flow = build_flow_ast(subroutine.statements)
if not flow.valid:
    for item in flow.diagnostics:
        print(item.code, item.message)
```

当前节点包括：

- `FlowIf`、`FlowSwitch`
- `FlowWhile`、`FlowDoWhile`
- `FlowCountLoop`、`FlowForLoop`
- `FlowContinue`、`FlowBreak`
- `FlowReturn`、`FlowEnd`
- `FlowInstruction`（普通语句）

流程尾命令会与最近的匹配首命令配对。校验器会报告循环尾不匹配、流程未闭合、
循环外使用“到循环尾/跳出循环”等错误。该模块是编译器结构化生成 C++ 和编辑器
流程树的基础，后续可在不改变源码格式的情况下扩展更多系统命令。

## 条件流程

条件流程使用一个显式结束命令：

```text
如果（条件）
    条件成立时的命令
否则如果（其他条件）
    其他条件成立时的命令
否则（）
    所有条件都不成立时的命令
如果结束（）
条件块之后的命令
```

一个“如果结束”会关闭整条“如果/否则如果/否则”链，因此结束后的命令回到外层。
编译器将这组节点生成 C++ 的 `if / else if / else`。在“否则”分支中重新开始的
“如果”仍是独立嵌套条件，需要自己的“如果结束”。

## 判断流程

同层连续的“判断”组成一条有序分支链，每个判断都包含自己的分支正文：

```text
判断（条件1）
    第一分支
判断（条件2）
    第二分支
判断尾（）
```

“判断尾”可以显式结束分支链，也可以省略；省略时，同层普通语句或更外层语句会按缩进结束判断，
判断位于子程序末尾时由子程序结尾自动结束。编译器按源码顺序将其转换为 C++ `if / else if`，
只执行第一个成立的分支。循环命令仍必须保留对应的循环尾。
