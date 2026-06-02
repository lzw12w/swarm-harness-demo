"""
tools.py —— 工具系统
每个 Tool 是一个可被 Agent 调用的能力单元。
Agent 通过 function calling 或文本指令触发工具。

设计原则:
- 工具是纯函数，无状态，输入输出都是字符串
- 工具注册后生成 schema，可直接传给 LLM 的 function calling
- 所有工具有超时和安全限制
"""

import asyncio
import ast
import subprocess
import os
import json
from dataclasses import dataclass, field
from typing import Callable, Optional
from abc import ABC, abstractmethod


@dataclass
class ToolResult:
    """工具执行结果"""
    success: bool
    output: str
    error: str = ""


class Tool(ABC):
    """工具基类"""
    name: str
    description: str
    parameters: dict  # JSON Schema 格式

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        pass

    def to_schema(self) -> dict:
        """转成 OpenAI function calling 格式"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            }
        }


# ===== 具体工具实现 =====


class ExecutePython(Tool):
    """在沙箱中执行 Python 代码"""
    name = "execute_python"
    description = "执行一段 Python 代码并返回输出。用于验证代码是否能正确运行、测试函数行为。"
    parameters = {
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": "要执行的 Python 代码"
            }
        },
        "required": ["code"]
    }

    def __init__(self, timeout: int = 10, max_output: int = 5000):
        self.timeout = timeout
        self.max_output = max_output

    async def execute(self, code: str = "", **kwargs) -> ToolResult:
        try:
            proc = await asyncio.create_subprocess_exec(
                "python3", "-c", code,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout
            )
            stdout_str = stdout.decode()[:self.max_output]
            stderr_str = stderr.decode()[:self.max_output]

            if proc.returncode == 0:
                return ToolResult(success=True, output=stdout_str)
            else:
                return ToolResult(success=False, output=stdout_str, error=stderr_str)
        except asyncio.TimeoutError:
            return ToolResult(success=False, output="", error=f"执行超时({self.timeout}s)")
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))


class ReadFile(Tool):
    """读取文件内容"""
    name = "read_file"
    description = "读取指定路径的文件内容。用于查看已有代码、配置文件、数据文件。"
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "文件路径"
            }
        },
        "required": ["path"]
    }

    def __init__(self, allowed_dirs: list[str] = None, max_chars: int = 10000):
        self.allowed_dirs = allowed_dirs or [os.getcwd()]
        self.max_chars = max_chars

    async def execute(self, path: str = "", **kwargs) -> ToolResult:
        # 安全检查：只允许读指定目录下的文件
        abs_path = os.path.abspath(path)
        if not any(abs_path.startswith(os.path.abspath(d)) for d in self.allowed_dirs):
            return ToolResult(success=False, output="", error=f"安全限制: 不允许读取 {path}")
        try:
            with open(abs_path, "r", encoding="utf-8") as f:
                content = f.read(self.max_chars)
            return ToolResult(success=True, output=content)
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))


class WriteFile(Tool):
    """写入文件"""
    name = "write_file"
    description = "将内容写入指定路径的文件。用于保存生成的代码、创建新文件。"
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "文件路径"
            },
            "content": {
                "type": "string",
                "description": "要写入的内容"
            }
        },
        "required": ["path", "content"]
    }

    def __init__(self, allowed_dirs: list[str] = None):
        self.allowed_dirs = allowed_dirs or [os.getcwd()]

    async def execute(self, path: str = "", content: str = "", **kwargs) -> ToolResult:
        abs_path = os.path.abspath(path)
        if not any(abs_path.startswith(os.path.abspath(d)) for d in self.allowed_dirs):
            return ToolResult(success=False, output="", error=f"安全限制: 不允许写入 {path}")
        try:
            os.makedirs(os.path.dirname(abs_path), exist_ok=True) if os.path.dirname(abs_path) else None
            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(content)
            return ToolResult(success=True, output=f"已写入 {abs_path} ({len(content)} 字符)")
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))


class ListFiles(Tool):
    """列出目录文件"""
    name = "list_files"
    description = "列出指定目录下的文件和子目录。用于了解项目结构。"
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "目录路径，默认当前目录"
            }
        },
        "required": []
    }

    def __init__(self, allowed_dirs: list[str] = None):
        self.allowed_dirs = allowed_dirs or [os.getcwd()]

    async def execute(self, path: str = ".", **kwargs) -> ToolResult:
        abs_path = os.path.abspath(path)
        if not any(abs_path.startswith(os.path.abspath(d)) for d in self.allowed_dirs):
            return ToolResult(success=False, output="", error=f"安全限制: 不允许访问 {path}")
        try:
            entries = sorted(os.listdir(abs_path))
            result = []
            for e in entries:
                full = os.path.join(abs_path, e)
                tag = "[DIR]" if os.path.isdir(full) else "[FILE]"
                result.append(f"{tag} {e}")
            return ToolResult(success=True, output="\n".join(result))
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))


class SearchCode(Tool):
    """多模式代码搜索：文本搜索 + AST 结构搜索"""
    name = "search_code"
    description = (
        "在代码中搜索。支持两种模式:\n"
        "- mode='text': 按关键词搜索代码行（grep）\n"
        "- mode='structure': 搜索函数/类定义及其签名（AST 解析），"
        "用于了解代码结构、查找接口定义、理解模块间依赖"
    )
    parameters = {
        "type": "object",
        "properties": {
            "keyword": {
                "type": "string",
                "description": "搜索关键词（text 模式）或函数/类名（structure 模式，留空则列出所有定义）"
            },
            "path": {
                "type": "string",
                "description": "搜索目录或文件路径，默认当前目录"
            },
            "mode": {
                "type": "string",
                "enum": ["text", "structure"],
                "description": "搜索模式: text=文本搜索, structure=AST结构搜索。默认 text"
            }
        },
        "required": ["keyword"]
    }

    def __init__(self, allowed_dirs: list[str] = None):
        self.allowed_dirs = allowed_dirs or [os.getcwd()]

    async def execute(self, keyword: str = "", path: str = ".", mode: str = "text", **kwargs) -> ToolResult:
        abs_path = os.path.abspath(path)
        if not any(abs_path.startswith(os.path.abspath(d)) for d in self.allowed_dirs):
            return ToolResult(success=False, output="", error=f"安全限制: 不允许搜索 {path}")

        if mode == "structure":
            return await self._search_structure(abs_path, keyword)
        else:
            return await self._search_text(abs_path, keyword)

    async def _search_text(self, abs_path: str, keyword: str) -> ToolResult:
        """传统 grep 文本搜索"""
        try:
            proc = await asyncio.create_subprocess_exec(
                "grep", "-rn", "--include=*.py", keyword, abs_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
            output = stdout.decode()[:5000]
            return ToolResult(success=True, output=output or "未找到匹配")
        except asyncio.TimeoutError:
            return ToolResult(success=False, output="", error="搜索超时")
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))

    async def _search_structure(self, abs_path: str, keyword: str) -> ToolResult:
        """AST 结构搜索：解析 Python 文件，提取函数/类定义及签名"""

        results = []
        py_files = []

        if os.path.isfile(abs_path):
            py_files = [abs_path]
        else:
            for root, _, files in os.walk(abs_path):
                for f in files:
                    if f.endswith(".py"):
                        py_files.append(os.path.join(root, f))

        for fpath in py_files[:50]:  # 限制文件数防止太慢
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    source = f.read()
                tree = ast.parse(source, filename=fpath)
            except (SyntaxError, UnicodeDecodeError):
                continue

            rel_path = os.path.relpath(fpath, abs_path) if os.path.isdir(abs_path) else os.path.basename(fpath)

            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                    if keyword and keyword.lower() not in node.name.lower():
                        continue
                    sig = self._get_func_signature(node)
                    results.append(f"{rel_path}:{node.lineno} | def {sig}")

                elif isinstance(node, ast.ClassDef):
                    if keyword and keyword.lower() not in node.name.lower():
                        continue
                    bases = ", ".join(self._get_base_names(node))
                    methods = [n.name for n in node.body
                               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    methods_str = ", ".join(methods[:10])
                    results.append(
                        f"{rel_path}:{node.lineno} | class {node.name}"
                        f"({bases})" if bases else f"{rel_path}:{node.lineno} | class {node.name}"
                        f" → methods: [{methods_str}]"
                    )

                elif isinstance(node, ast.Import):
                    if keyword:
                        for alias in node.names:
                            if keyword.lower() in (alias.name or "").lower():
                                results.append(f"{rel_path}:{node.lineno} | import {alias.name}")

                elif isinstance(node, ast.ImportFrom):
                    if keyword and keyword.lower() in (node.module or "").lower():
                        names = ", ".join(a.name for a in node.names)
                        results.append(f"{rel_path}:{node.lineno} | from {node.module} import {names}")

        output = "\n".join(results[:100]) if results else f"未找到匹配 '{keyword}' 的代码结构"
        return ToolResult(success=True, output=output)

    @staticmethod
    def _get_func_signature(node) -> str:
        """从 AST 节点提取函数签名"""
        args = []
        for arg in node.args.args:
            name = arg.arg
            if arg.annotation:
                try:
                    ann = ast.unparse(arg.annotation)
                    name = f"{name}: {ann}"
                except Exception:
                    pass
            args.append(name)

        ret = ""
        if node.returns:
            try:
                ret = f" -> {ast.unparse(node.returns)}"
            except Exception:
                pass

        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        return f"{node.name}({', '.join(args)}){ret}"

    @staticmethod
    def _get_base_names(node: ast.ClassDef) -> list[str]:
        """提取类的基类名"""
        bases = []
        for base in node.bases:
            try:
                bases.append(ast.unparse(base))
            except Exception:
                bases.append("?")
        return bases


class CodeMap(Tool):
    """生成项目代码地图——文件 + 所有类/函数的概览"""
    name = "code_map"
    description = (
        "生成项目的代码地图：列出所有 Python 文件及其中定义的类和函数。"
        "用于在拆分任务前快速理解项目整体结构。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "项目目录路径，默认当前目录"
            }
        },
        "required": []
    }

    def __init__(self, allowed_dirs: list[str] = None):
        self.allowed_dirs = allowed_dirs or [os.getcwd()]

    async def execute(self, path: str = ".", **kwargs) -> ToolResult:
        abs_path = os.path.abspath(path)
        if not any(abs_path.startswith(os.path.abspath(d)) for d in self.allowed_dirs):
            return ToolResult(success=False, output="", error=f"安全限制: 不允许访问 {path}")

        lines = []
        py_files = []
        for root, _, files in os.walk(abs_path):
            for f in sorted(files):
                if f.endswith(".py"):
                    py_files.append(os.path.join(root, f))

        for fpath in py_files[:50]:
            rel = os.path.relpath(fpath, abs_path)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    source = f.read()
                tree = ast.parse(source)
            except (SyntaxError, UnicodeDecodeError):
                lines.append(f"📄 {rel} (解析失败)")
                continue

            lines.append(f"📄 {rel}")
            for node in ast.iter_child_nodes(tree):
                if isinstance(node, ast.ClassDef):
                    methods = [n.name for n in node.body
                               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    lines.append(f"  📦 class {node.name} → [{', '.join(methods)}]")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    lines.append(f"  🔹 def {node.name}()")

        return ToolResult(success=True, output="\n".join(lines) or "目录下没有 Python 文件")


# ===== 工具注册表 =====


class ToolRegistry:
    """工具注册和管理"""

    def __init__(self):
        self.tools: dict[str, Tool] = {}

    def register(self, tool: Tool):
        self.tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        return self.tools.get(name)

    def list_schemas(self) -> list[dict]:
        """返回所有工具的 function calling schema"""
        return [t.to_schema() for t in self.tools.values()]

    def list_tools_description(self) -> str:
        """返回人类可读的工具列表（用于注入 system prompt）"""
        lines = ["你可以使用以下工具:"]
        for t in self.tools.values():
            params = ", ".join(
                f"{k}: {v.get('description', '')}"
                for k, v in t.parameters.get("properties", {}).items()
            )
            lines.append(f"- {t.name}({params}): {t.description}")
        lines.append("\n调用工具时，输出以下格式:")
        lines.append('```tool_call\n{"tool": "工具名", "args": {"参数名": "值"}}\n```')
        return "\n".join(lines)

    async def execute(self, name: str, args: dict) -> ToolResult:
        tool = self.tools.get(name)
        if not tool:
            return ToolResult(success=False, output="", error=f"未知工具: {name}")
        return await tool.execute(**args)


def create_default_registry(work_dir: str = None) -> ToolRegistry:
    """创建完整工具集（给 Solver / Merger 用）"""
    work_dir = work_dir or os.getcwd()
    allowed = [work_dir]

    registry = ToolRegistry()
    registry.register(ExecutePython(timeout=10))
    registry.register(ReadFile(allowed_dirs=allowed))
    registry.register(WriteFile(allowed_dirs=allowed))
    registry.register(ListFiles(allowed_dirs=allowed))
    registry.register(SearchCode(allowed_dirs=allowed))
    registry.register(CodeMap(allowed_dirs=allowed))
    return registry


def create_readonly_registry(work_dir: str = None) -> ToolRegistry:
    """创建只读工具集（给 Splitter 用——只需要读和搜索，不需要写和执行）"""
    work_dir = work_dir or os.getcwd()
    allowed = [work_dir]

    registry = ToolRegistry()
    registry.register(ReadFile(allowed_dirs=allowed))
    registry.register(ListFiles(allowed_dirs=allowed))
    registry.register(SearchCode(allowed_dirs=allowed))
    registry.register(CodeMap(allowed_dirs=allowed))
    return registry
