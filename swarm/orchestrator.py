"""
Orchestrator —— 增强版递归编排器
新增: 重试机制、超时控制、并发信号量、单节点失败不阻塞全局、持久化快照。
"""

import asyncio
import json
from .memory import SharedMemory, MemoryNode
from .splitter import Splitter
from .solver import Solver
from .merger import Merger
from .contracts import SplitResult, SolveResult, MergeResult
from .config import SwarmConfig
from .tools import ToolRegistry, create_default_registry, create_readonly_registry
from typing import Optional


class Orchestrator:

    def __init__(self, memory: SharedMemory, config: SwarmConfig = None,
                 agent_kwargs: dict = None, tools: Optional[ToolRegistry] = None,
                 readonly_tools: Optional[ToolRegistry] = None):
        self.memory = memory
        self.config = config or SwarmConfig()
        agent_kwargs = agent_kwargs or {}
        self.tools = tools
        self.readonly_tools = readonly_tools

        # Splitter 用只读工具（读代码、看结构，不执行不写入）
        self.splitter = Splitter(tools=self.readonly_tools, **agent_kwargs)
        # Solver 和 Merger 用完整工具（读写执行都能做）
        self.solver = Solver(tools=self.tools, **agent_kwargs)
        self.merger = Merger(tools=self.tools, **agent_kwargs)

        # 并发控制：限制同时进行的 LLM 调用数
        self._semaphore = asyncio.Semaphore(self.config.max_concurrent)

        # 统计
        self.stats = {
            "total_llm_calls": 0,
            "split_calls": 0,
            "solve_calls": 0,
            "merge_calls": 0,
            "retries": 0,
            "failures": 0,
            "max_depth_reached": 0,
        }

    async def run(self, task: str) -> str:
        """入口"""
        root = self.memory.create_root(task)
        await self._process_node(root.node_id)

        # 持久化
        if self.config.persist_to_file:
            self.memory.save()

        root = self.memory.get_node("0")
        return root.merged_solution or root.solution or "Error: 未能生成解决方案"

    async def _process_node(self, node_id: str):
        """递归处理一个节点，带完整的容错链"""
        node = self.memory.get_node(node_id)
        context = self.memory.get_context_for_node(node_id)

        # ==== Step 1: Split（带重试 + 契约校验） ====
        node.status = "splitting"
        split_result = await self._call_with_retry(
            node_id=node_id,
            call_type="split",
            coroutine_fn=lambda: self.splitter.split(
                task=node.task, context=context,
                depth=node.depth, max_depth=self.config.max_depth,
            ),
            parse_fn=lambda raw: SplitResult.from_dict(raw),
            fallback_fn=lambda e: SplitResult.fallback_atomic(f"Split 失败: {e}"),
        )

        # ==== Step 2a: 原子任务 → Solve ====
        if split_result.atomic:
            node.is_leaf = True
            node.status = "solving"

            solve_result = await self._call_with_retry(
                node_id=node_id,
                call_type="solve",
                coroutine_fn=lambda: self.solver.solve(task=node.task, context=context),
                parse_fn=lambda raw: SolveResult(code=raw).validate(),
                fallback_fn=lambda e: SolveResult(code=f"# Error: {e}", success=False, error=str(e)),
            )

            node.solution = solve_result.code
            if solve_result.success:
                node.status = "done"
                self.stats["max_depth_reached"] = max(self.stats["max_depth_reached"], node.depth)
                self._log(f"✅ [{node.node_id}] 已解决 (depth={node.depth}): {node.task[:50]}")
            else:
                node.status = "failed"
                node.error = solve_result.error
                self.stats["failures"] += 1
                self._log(f"❌ [{node.node_id}] 求解失败: {solve_result.error}")
            return

        # ==== Step 2b: 拆分 → 递归 ====
        descriptions = [st.to_prompt() if hasattr(st, 'to_prompt') else str(st) for st in split_result.sub_tasks]
        children = self.memory.add_children(node_id, descriptions)
        self._log(f"🔀 [{node.node_id}] 拆分为 {len(children)} 个子任务 (depth={node.depth})")

        # ==== Step 3: 并行递归，单个失败不阻塞其他 ====
        results = await asyncio.gather(
            *[self._process_node_safe(child.node_id) for child in children],
            return_exceptions=False,
        )

        # ==== Step 4: Merge（只合并成功的子任务） ====
        node.status = "merging"
        sub_solutions = []
        for child in self.memory.get_children(node_id):
            code = child.merged_solution or child.solution
            if code and child.status != "failed":
                sub_solutions.append({"task": child.task, "code": code})
            else:
                # 失败的子任务：记录但不阻塞合并
                sub_solutions.append({
                    "task": child.task,
                    "code": f"# TODO: 此子任务未能自动完成\n# 任务描述: {child.task}\n# 错误: {child.error or '未知'}",
                })
                self.memory.log_event(node_id, "partial_merge", f"子任务 {child.node_id} 失败，用占位符替代")

        merge_result = await self._call_with_retry(
            node_id=node_id,
            call_type="merge",
            coroutine_fn=lambda: self.merger.merge(
                parent_task=node.task,
                sub_solutions=sub_solutions,
                context=context,
            ),
            parse_fn=lambda raw: MergeResult(code=raw).validate(len(sub_solutions)),
            fallback_fn=lambda e: MergeResult(
                code="\n\n".join(s["code"] for s in sub_solutions),
                success=False,
                error=f"Merge 失败({e})，直接拼接子任务代码",
            ),
        )

        node.merged_solution = merge_result.code
        node.status = "done" if merge_result.success else "failed"
        if not merge_result.success:
            node.error = merge_result.error
        self._log(f"🔗 [{node.node_id}] 合并{'完成' if merge_result.success else '降级'} (depth={node.depth})")

    async def _process_node_safe(self, node_id: str):
        """包装 _process_node，捕获异常防止 gather 崩溃"""
        try:
            await self._process_node(node_id)
        except Exception as e:
            node = self.memory.get_node(node_id)
            node.status = "failed"
            node.error = str(e)
            self.stats["failures"] += 1
            self.memory.log_event(node_id, "error", f"未捕获异常: {e}")
            self._log(f"💥 [{node_id}] 未捕获异常: {e}")

    async def _call_with_retry(self, node_id: str, call_type: str,
                                coroutine_fn, parse_fn, fallback_fn):
        """
        带重试 + 超时 + 并发控制的 LLM 调用包装器。

        coroutine_fn: 产生 LLM 原始输出的协程工厂
        parse_fn:     将原始输出解析为契约对象
        fallback_fn:  所有重试失败后的降级处理
        """
        last_error = None

        for attempt in range(self.config.max_retries + 1):
            try:
                async with self._semaphore:  # 并发控制
                    self.stats["total_llm_calls"] += 1
                    self.stats[f"{call_type}_calls"] = self.stats.get(f"{call_type}_calls", 0) + 1

                    # 超时控制
                    raw = await asyncio.wait_for(
                        coroutine_fn(),
                        timeout=self.config.timeout_per_call,
                    )
                    result = parse_fn(raw)
                    return result

            except asyncio.TimeoutError:
                last_error = f"超时({self.config.timeout_per_call}s)"
                self.memory.log_event(node_id, "retry", f"{call_type} 第{attempt+1}次超时")
            except json.JSONDecodeError as e:
                last_error = f"JSON 解析失败: {e}"
                self.memory.log_event(node_id, "retry", f"{call_type} 第{attempt+1}次 JSON 解析失败")
            except Exception as e:
                last_error = str(e)
                self.memory.log_event(node_id, "retry", f"{call_type} 第{attempt+1}次异常: {e}")

            if attempt < self.config.max_retries:
                self.stats["retries"] += 1
                node = self.memory.get_node(node_id)
                node.retries += 1
                self._log(f"🔄 [{node_id}] {call_type} 重试 {attempt+2}/{self.config.max_retries+1}: {last_error}")

        # 所有重试耗尽 → fallback
        self.memory.log_event(node_id, "fallback", f"{call_type} 全部失败，降级处理: {last_error}")
        self._log(f"⚠️ [{node_id}] {call_type} 降级: {last_error}")
        return fallback_fn(last_error)

    def _log(self, msg: str):
        if self.config.verbose:
            print(msg)

    def get_stats(self) -> dict:
        return {**self.stats, "total_nodes": len(self.memory.nodes)}
