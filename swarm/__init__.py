"""Swarm of Thought —— 递归分治多 Agent 编程框架。"""

from .agent import Agent
from .config import SwarmConfig
from .contracts import MergeResult, SolveResult, SplitResult, SubTaskSpec
from .memory import MemoryNode, SharedMemory
from .merger import Merger
from .orchestrator import Orchestrator
from .solver import Solver
from .splitter import Splitter
from .tools import (
    Tool,
    ToolRegistry,
    ToolResult,
    create_default_registry,
    create_readonly_registry,
)

__all__ = [
    "Agent",
    "SwarmConfig",
    "MergeResult",
    "SolveResult",
    "SplitResult",
    "SubTaskSpec",
    "MemoryNode",
    "SharedMemory",
    "Merger",
    "Orchestrator",
    "Solver",
    "Splitter",
    "Tool",
    "ToolRegistry",
    "ToolResult",
    "create_default_registry",
    "create_readonly_registry",
]
