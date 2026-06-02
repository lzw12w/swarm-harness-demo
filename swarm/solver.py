"""
Solver —— 叶子节点求解 Agent（增强版）
有工具时：写代码 → 执行验证 → 修复 → 返回可运行的代码
无工具时：直接生成代码（原行为）
"""

from .agent import Agent
from .tools import ToolRegistry
from typing import Optional

SOLVER_SYSTEM_PROMPT = """你是一个精准的代码实现者。你只负责实现一个小型、明确的编程任务。

## 规则
1. 先输出代码
2. 然后用 execute_python 工具验证代码是否能运行
3. 如果运行失败，根据错误信息修复代码
4. 代码必须是完整的、可直接运行的函数或类
5. 包含必要的 import 语句
6. 包含简洁的 docstring 和类型注解

## 输出格式
最终确认代码可以运行后，输出:
```python
# 你的最终代码
```"""

SOLVER_SYSTEM_PROMPT_NO_TOOLS = """你是一个精准的代码实现者。你只负责实现一个小型、明确的编程任务。

## 规则
1. 只输出代码，不要解释
2. 代码必须是完整的、可直接运行的函数或类
3. 包含必要的 import 语句
4. 包含简洁的 docstring 和类型注解
5. 代码应该是防御性的：处理边界情况，有合理的默认值

## 输出格式
```python
# 你的代码
```

只输出一个 python 代码块，不要输出其他内容。"""


class Solver:

    def __init__(self, tools: Optional[ToolRegistry] = None, **agent_kwargs):
        prompt = SOLVER_SYSTEM_PROMPT if tools else SOLVER_SYSTEM_PROMPT_NO_TOOLS
        self.agent = Agent(
            role="solver",
            system_prompt=prompt,
            tools=tools,
            **agent_kwargs,
        )

    async def solve(self, task: str, context: str = "") -> str:
        prompt = f"请实现以下编程任务：\n\n{task}"
        raw = await self.agent.call(prompt, context=context)

        # 提取代码块
        if "```python" in raw:
            code = raw.split("```python")[-1].split("```")[0].strip()
        elif "```" in raw:
            code = raw.split("```")[1].split("```")[0].strip()
        else:
            code = raw.strip()

        return code
