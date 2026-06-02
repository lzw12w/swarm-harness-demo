import asyncio
import json
import tempfile
import unittest
from unittest.mock import AsyncMock

from swarm.agent import Agent
from swarm.config import SwarmConfig
from swarm.contracts import SolveResult
from swarm.memory import SharedMemory
from swarm.merger import Merger
from swarm.orchestrator import Orchestrator
from swarm.solver import Solver
from swarm.splitter import Splitter
from swarm.tools import Tool, ToolRegistry, ToolResult


class EchoTool(Tool):
    name = "echo"
    description = "echo input"
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}}

    async def execute(self, text="", **kwargs):
        return ToolResult(success=True, output=text.upper())


class TestAgent(unittest.IsolatedAsyncioTestCase):
    def test_parse_tool_calls_ignores_invalid_blocks(self):
        agent = Agent(role="r", system_prompt="s")
        text = (
            "```tool_call\n"
            '{"tool": "echo", "args": {"text": "hello"}}\n'
            "```\n"
            "```tool_call\n"
            "not json\n"
            "```"
        )

        self.assertEqual(agent._parse_tool_calls(text), [{"tool": "echo", "args": {"text": "hello"}}])

    async def test_call_json_extracts_json_code_block(self):
        agent = Agent(role="r", system_prompt="s")
        agent.call = AsyncMock(return_value='```json\n{"atomic": true, "reason": "small"}\n```')

        result = await agent.call_json("prompt")

        self.assertEqual(result, {"atomic": True, "reason": "small"})

    async def test_call_executes_tool_then_returns_final_answer(self):
        registry = ToolRegistry()
        registry.register(EchoTool())
        agent = Agent(role="r", system_prompt="s", tools=registry, max_tool_rounds=2)
        agent._raw_call = AsyncMock(
            side_effect=[
                '```tool_call\n{"tool": "echo", "args": {"text": "hello"}}\n```',
                "final answer",
            ]
        )

        result = await agent.call("prompt")

        self.assertEqual(result, "final answer")
        self.assertEqual(agent._raw_call.call_count, 2)
        second_messages = agent._raw_call.call_args_list[1].args[0]
        self.assertIn("HELLO", second_messages[-1]["content"])


class TestSplitterSolverMerger(unittest.IsolatedAsyncioTestCase):
    async def test_splitter_returns_atomic_at_max_depth_without_agent_call(self):
        splitter = Splitter()
        splitter.agent.call_json = AsyncMock()

        result = await splitter.split("task", depth=4, max_depth=4)

        self.assertEqual(result, {"atomic": True, "reason": "已达最大分解深度 4"})
        splitter.agent.call_json.assert_not_called()

    async def test_solver_extracts_python_code_block(self):
        solver = Solver()
        solver.agent.call = AsyncMock(return_value="```python\ndef answer():\n    return 42\n```")

        code = await solver.solve("task")

        self.assertEqual(code, "def answer():\n    return 42")

    async def test_merger_extracts_last_python_code_block(self):
        merger = Merger()
        merger.agent.call = AsyncMock(return_value="notes\n```python\nprint('merged')\n```")

        code = await merger.merge("parent", [{"task": "child", "code": "print(1)"}])

        self.assertEqual(code, "print('merged')")


class TestOrchestrator(unittest.IsolatedAsyncioTestCase):
    def make_orchestrator(self, config=None):
        memory = SharedMemory(config=config or SwarmConfig(verbose=False, persist_to_file=False))
        return Orchestrator(memory=memory, config=memory.config)

    async def test_call_with_retry_retries_json_errors_then_succeeds(self):
        orchestrator = self.make_orchestrator(SwarmConfig(max_retries=1, verbose=False, persist_to_file=False))
        orchestrator.memory.create_root("task")
        calls = 0

        async def produce():
            nonlocal calls
            calls += 1
            if calls == 1:
                return "not json"
            return "def ok():\n    return 1"

        result = await orchestrator._call_with_retry(
            node_id="0",
            call_type="solve",
            coroutine_fn=produce,
            parse_fn=lambda raw: json.loads(raw) if raw == "not json" else SolveResult(code=raw).validate(),
            fallback_fn=lambda error: SolveResult(code="", success=False, error=error),
        )

        self.assertTrue(result.success)
        self.assertEqual(orchestrator.stats["retries"], 1)
        self.assertEqual(orchestrator.memory.get_node("0").retries, 1)

    async def test_run_atomic_task_persists_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = f"{tmp}/state.json"
            config = SwarmConfig(verbose=False, persist_to_file=True, persist_path=state_path)
            orchestrator = self.make_orchestrator(config)
            orchestrator.splitter.split = AsyncMock(return_value={"atomic": True, "reason": "small"})
            orchestrator.solver.solve = AsyncMock(return_value="def answer():\n    return 42")

            result = await orchestrator.run("make answer")

            self.assertEqual(result, "def answer():\n    return 42")
            self.assertEqual(orchestrator.memory.get_node("0").status, "done")
            with open(state_path, "r", encoding="utf-8") as f:
                persisted = json.load(f)
            self.assertIn("0", persisted["nodes"])

    async def test_process_node_safe_records_uncaught_exception(self):
        orchestrator = self.make_orchestrator()
        orchestrator.memory.create_root("root")
        orchestrator.memory.add_children("0", ["child"])
        orchestrator._process_node = AsyncMock(side_effect=RuntimeError("boom"))

        await orchestrator._process_node_safe("0.0")

        child = orchestrator.memory.get_node("0.0")
        self.assertEqual(child.status, "failed")
        self.assertEqual(child.error, "boom")
        self.assertEqual(orchestrator.stats["failures"], 1)


if __name__ == "__main__":
    unittest.main()
