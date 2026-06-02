"""
共享 Memory —— 增强版
新增: 持久化、token 预算控制、事件日志、快照/恢复。
"""

import json
from dataclasses import dataclass, field, asdict
from typing import Optional
from datetime import datetime
from .config import SwarmConfig


@dataclass
class MemoryNode:
    """分解树中的一个节点"""
    node_id: str
    task: str
    parent_id: Optional[str] = None
    children_ids: list[str] = field(default_factory=list)

    is_leaf: bool = False
    sub_tasks: list[str] = field(default_factory=list)

    solution: Optional[str] = None
    merged_solution: Optional[str] = None

    depth: int = 0
    status: str = "pending"
    retries: int = 0
    error: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class Event:
    """事件日志条目"""
    timestamp: str
    node_id: str
    event_type: str   # split | solve | merge | retry | error | fallback
    detail: str

    def to_dict(self) -> dict:
        return {"ts": self.timestamp, "node": self.node_id, "type": self.event_type, "detail": self.detail}


class SharedMemory:
    """
    全局共享存储。
    - 维护分解树
    - 提供带 token 预算的上下文生成
    - 记录事件日志
    - 支持持久化到 JSON 文件
    """

    def __init__(self, config: SwarmConfig = None):
        self.config = config or SwarmConfig()
        self.nodes: dict[str, MemoryNode] = {}
        self.events: list[Event] = []

    # ---- 节点管理 ----

    def create_root(self, task: str) -> MemoryNode:
        node = MemoryNode(node_id="0", task=task, depth=0)
        self.nodes["0"] = node
        self.log_event("0", "create", f"根节点创建: {task[:80]}")
        return node

    def add_children(self, parent_id: str, sub_tasks: list[str]) -> list[MemoryNode]:
        parent = self.nodes[parent_id]
        children = []
        for i, sub_task in enumerate(sub_tasks):
            child_id = f"{parent_id}.{i}"
            child = MemoryNode(
                node_id=child_id, task=sub_task,
                parent_id=parent_id, depth=parent.depth + 1,
            )
            self.nodes[child_id] = child
            parent.children_ids.append(child_id)
            children.append(child)
        parent.sub_tasks = sub_tasks
        self.log_event(parent_id, "split", f"拆分为 {len(sub_tasks)} 个子任务")
        return children

    def get_node(self, node_id: str) -> MemoryNode:
        return self.nodes[node_id]

    def get_children(self, node_id: str) -> list[MemoryNode]:
        node = self.nodes[node_id]
        return [self.nodes[cid] for cid in node.children_ids]

    # ---- 上下文生成（带 token 预算） ----

    def get_context_for_node(self, node_id: str) -> str:
        """
        生成节点上下文，严格控制在 max_context_chars 以内。
        优先级: 路径 > 兄弟解 > 截断
        """
        budget = self.config.max_context_chars
        node = self.nodes[node_id]
        lines = []

        # 1. 从根到当前节点的路径（高优先级，必须保留）
        path = self._get_path_to_root(node_id)
        path_section = ["=== 任务分解路径 ==="]
        for n in path:
            indent = "  " * n.depth
            path_section.append(f"{indent}[{n.node_id}] {n.task[:100]} ({n.status})")
        path_text = "\n".join(path_section)
        lines.append(path_text)
        budget -= len(path_text)

        if budget <= 200:
            return "\n".join(lines)

        # 2. 兄弟节点的解（中优先级，按剩余预算截断）
        if node.parent_id is not None:
            siblings = self.get_children(node.parent_id)
            solved = [s for s in siblings if s.solution and s.node_id != node_id]
            if solved:
                sibling_lines = ["\n=== 同级已完成 ==="]
                for s in solved:
                    entry = f"[{s.node_id}] {s.task[:60]}: {(s.solution or '')[:200]}"
                    if budget - len(entry) < 100:
                        break  # 预算不够了，停止添加
                    sibling_lines.append(entry)
                    budget -= len(entry)
                lines.extend(sibling_lines)

        return "\n".join(lines)

    def _get_path_to_root(self, node_id: str) -> list[MemoryNode]:
        path = []
        current_id = node_id
        while current_id is not None:
            path.append(self.nodes[current_id])
            current_id = self.nodes[current_id].parent_id
        path.reverse()
        return path

    # ---- 事件日志 ----

    def log_event(self, node_id: str, event_type: str, detail: str):
        event = Event(
            timestamp=datetime.now().isoformat(),
            node_id=node_id,
            event_type=event_type,
            detail=detail,
        )
        self.events.append(event)

    # ---- 持久化 ----

    def save(self, path: str = None):
        """保存分解树和事件日志到 JSON 文件"""
        path = path or self.config.persist_path
        data = {
            "nodes": {nid: asdict(node) for nid, node in self.nodes.items()},
            "events": [e.to_dict() for e in self.events],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str, config: SwarmConfig = None) -> "SharedMemory":
        """从 JSON 文件恢复"""
        mem = cls(config=config)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for nid, ndata in data.get("nodes", {}).items():
            mem.nodes[nid] = MemoryNode(**ndata)
        return mem

    # ---- 可视化 ----

    def get_tree_summary(self) -> str:
        lines = ["=== 分解树概览 ==="]
        for nid in sorted(self.nodes.keys(), key=lambda x: [int(p) for p in x.split(".")]):
            node = self.nodes[nid]
            indent = "  " * node.depth
            icon = {"pending": "⏳", "splitting": "🔀", "solving": "🔧",
                    "merging": "🔗", "done": "✅", "failed": "❌"}.get(node.status, "?")
            has = "有解" if (node.solution or node.merged_solution) else "无解"
            retry = f" (重试{node.retries}次)" if node.retries > 0 else ""
            error = f" ⚠️{node.error[:40]}" if node.error else ""
            lines.append(f"{indent}{icon} [{nid}] {node.task[:60]} ({has}){retry}{error}")
        return "\n".join(lines)

    def get_event_log(self) -> str:
        lines = ["=== 事件日志 ==="]
        for e in self.events:
            lines.append(f"[{e.timestamp}] {e.event_type:>8} | {e.node_id:>8} | {e.detail[:80]}")
        return "\n".join(lines)
