"""
contracts.py —— 通信契约
定义 Agent 之间传递的数据结构，强制校验，避免弱模型输出格式漂移导致崩溃。
"""

from dataclasses import dataclass, field
from typing import Optional


# ===== Splitter 的输出契约 =====

@dataclass
class SubTaskSpec:
    """一个子任务的完整规格"""
    name: str
    description: str
    inputs: str = ""
    outputs: str = ""

    def to_prompt(self) -> str:
        """转成 Solver 能理解的 prompt"""
        parts = [self.description]
        if self.inputs:
            parts.append(f"输入: {self.inputs}")
        if self.outputs:
            parts.append(f"输出: {self.outputs}")
        return "\n".join(parts)


@dataclass
class SplitResult:
    """Splitter 的标准输出"""
    atomic: bool
    reason: str = ""
    sub_tasks: list[SubTaskSpec] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "SplitResult":
        """从 LLM 返回的 dict 解析，带容错"""
        atomic = data.get("atomic", False)
        reason = data.get("reason", "")

        sub_tasks = []
        for st in data.get("sub_tasks", []):
            if isinstance(st, str):
                # 弱模型有时只返回字符串列表
                sub_tasks.append(SubTaskSpec(name=st[:30], description=st))
            elif isinstance(st, dict):
                sub_tasks.append(SubTaskSpec(
                    name=st.get("name", st.get("description", "unnamed")[:30]),
                    description=st.get("description", st.get("name", "")),
                    inputs=st.get("inputs", st.get("input", "")),
                    outputs=st.get("outputs", st.get("output", "")),
                ))

        # 校验逻辑：只兜底明显无效的情况，不限制子任务数量
        if not atomic and len(sub_tasks) < 2:
            # 说不是原子任务但又没给出有效拆分 → 强制原子
            atomic = True
            reason = f"拆分结果无效(子任务数={len(sub_tasks)})，强制作为原子任务"

        # 不截断子任务数量——拆多少由模型决定，
        # 并发控制和深度限制已经兜底了资源问题

        return cls(atomic=atomic, reason=reason, sub_tasks=sub_tasks)

    @classmethod
    def fallback_atomic(cls, reason: str = "解析失败，降级为原子任务") -> "SplitResult":
        """当解析 LLM 输出完全失败时的兜底"""
        return cls(atomic=True, reason=reason)


# ===== Solver 的输出契约 =====

@dataclass
class SolveResult:
    """Solver 的标准输出"""
    code: str
    success: bool = True
    error: str = ""

    def validate(self) -> "SolveResult":
        """基本校验"""
        if not self.code.strip():
            self.success = False
            self.error = "生成的代码为空"
        # 检查是否至少包含一个函数/类定义或有实际逻辑
        if self.code.strip() and not any(kw in self.code for kw in ["def ", "class ", "import ", "=", "print"]):
            self.success = False
            self.error = "输出不像有效的 Python 代码"
        return self


# ===== Merger 的输出契约 =====

@dataclass
class MergeResult:
    """Merger 的标准输出"""
    code: str
    success: bool = True
    error: str = ""
    components_used: int = 0  # 成功整合了多少个子组件

    def validate(self, expected_components: int) -> "MergeResult":
        """校验合并质量"""
        self.components_used = expected_components  # 默认信任 Merger
        if not self.code.strip():
            self.success = False
            self.error = "合并结果为空"
        return self
