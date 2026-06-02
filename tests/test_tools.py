import asyncio
import os
import tempfile
import textwrap
import unittest

from swarm.tools import (
    CodeMap,
    ExecutePython,
    ListFiles,
    ReadFile,
    SearchCode,
    Tool,
    ToolRegistry,
    ToolResult,
    WriteFile,
    create_default_registry,
    create_readonly_registry,
)


def run(coro):
    return asyncio.run(coro)


class FakeTool(Tool):
    name = "fake"
    description = "fake tool"
    parameters = {"type": "object", "properties": {"value": {"description": "input"}}}

    async def execute(self, value="", **kwargs):
        return ToolResult(success=True, output=f"ok:{value}")


class TestTools(unittest.TestCase):
    def test_tool_schema_wraps_function_metadata(self):
        schema = FakeTool().to_schema()

        self.assertEqual(schema["type"], "function")
        self.assertEqual(schema["function"]["name"], "fake")
        self.assertEqual(schema["function"]["parameters"], FakeTool.parameters)

    def test_execute_python_returns_stdout_and_errors(self):
        success = run(ExecutePython().execute("print(2 + 3)"))
        failure = run(ExecutePython().execute("raise RuntimeError('boom')"))

        self.assertTrue(success.success)
        self.assertEqual(success.output.strip(), "5")
        self.assertFalse(failure.success)
        self.assertIn("RuntimeError", failure.error)

    def test_read_write_and_list_files_enforce_allowed_directory(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            writer = WriteFile(allowed_dirs=[tmp])
            reader = ReadFile(allowed_dirs=[tmp])
            lister = ListFiles(allowed_dirs=[tmp])

            write_result = run(writer.execute(path=os.path.join(tmp, "nested", "file.txt"), content="hello"))
            read_result = run(reader.execute(path=os.path.join(tmp, "nested", "file.txt")))
            list_result = run(lister.execute(path=tmp))
            denied = run(reader.execute(path=os.path.join(outside, "file.txt")))

            self.assertTrue(write_result.success)
            self.assertEqual(read_result.output, "hello")
            self.assertIn("[DIR] nested", list_result.output)
            self.assertFalse(denied.success)
            self.assertIn("安全限制", denied.error)

    def test_search_code_finds_text_and_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = textwrap.dedent(
                """
                class Example(Base):
                    def target(self, value: int) -> int:
                        return value + 1
                """
            )
            path = os.path.join(tmp, "sample.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)

            search = SearchCode(allowed_dirs=[tmp])
            text = run(search.execute(keyword="return value", path=tmp, mode="text"))
            structure = run(search.execute(keyword="target", path=tmp, mode="structure"))

            self.assertTrue(text.success)
            self.assertIn("return value + 1", text.output)
            self.assertTrue(structure.success)
            self.assertIn("def target(self, value: int) -> int", structure.output)

    def test_code_map_lists_top_level_defs(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "sample.py"), "w", encoding="utf-8") as f:
                f.write("def top():\n    return 1\n\nclass Box:\n    def open(self):\n        return 2\n")

            result = run(CodeMap(allowed_dirs=[tmp]).execute(tmp))

            self.assertTrue(result.success)
            self.assertIn("sample.py", result.output)
            self.assertIn("def top()", result.output)
            self.assertIn("class Box", result.output)

    def test_tool_registry_executes_known_tools_and_reports_unknown(self):
        registry = ToolRegistry()
        registry.register(FakeTool())

        known = run(registry.execute("fake", {"value": "x"}))
        unknown = run(registry.execute("missing", {}))

        self.assertEqual(registry.get("fake").name, "fake")
        self.assertEqual(known.output, "ok:x")
        self.assertFalse(unknown.success)
        self.assertIn("未知工具", unknown.error)

    def test_default_and_readonly_registries_include_expected_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            default = create_default_registry(tmp)
            readonly = create_readonly_registry(tmp)

            self.assertIsNotNone(default.get("write_file"))
            self.assertIsNotNone(default.get("execute_python"))
            self.assertIsNone(readonly.get("write_file"))
            self.assertIsNotNone(readonly.get("read_file"))


if __name__ == "__main__":
    unittest.main()
