"""
Merger —— 自底向上合并 Agent（增强版）
有工具时：合并代码 → 执行验证 → 修复接口不兼容 → 返回可运行的完整程序
"""

from .agent import Agent
from .tools import ToolRegistry
from typing import Optional

MERGER_SYSTEM_PROMPT = """你是一个代码集成专家。你的职责是把多个独立的代码片段合并成一个完整的、可运行的程序。

## 规则
1. 分析每个代码片段的接口（输入/输出/依赖）
2. 处理重复的 import 语句（合并去重）
3. 确保各模块之间的调用关系正确
4. 如果有接口不匹配的地方，编写胶水代码来适配
5. 合并完成后，用 execute_python 工具验证代码能否运行
6. 如果有错误，修复后再次验证

## 输出格式
最终确认可运行后，输出:
```python
# 合并后的完整代码
```"""

MERGER_SYSTEM_PROMPT_NO_TOOLS = """你是一个代码集成专家。你的职责是把多个独立的代码片段合并成一个完整的、可运行的程序。

## 规则
1. 分析每个代码片段的接口（输入/输出/依赖）
2. 处理重复的 import 语句（合并去重）
3. 确保各模块之间的调用关系正确
4. 如果有接口不匹配的地方，编写胶水代码来适配
5. 添加必要的主函数或入口点
6. 保持代码结构清晰，用注释标注各部分来源

## 输出格式
```python
# 合并后的完整代码
```

只输出一个 python 代码块，不要输出其他内容。"""


class Merger:

    def __init__(self, tools: Optional[ToolRegistry] = None, **agent_kwargs):
        prompt = MERGER_SYSTEM_PROMPT if tools else MERGER_SYSTEM_PROMPT_NO_TOOLS
        self.agent = Agent(
            role="merger",
            system_prompt=prompt,
            tools=tools,
            **agent_kwargs,
        )

    async def merge(self, parent_task: str, sub_solutions: list[dict], context: str = "") -> str:
        parts = [f"## 父任务\n{parent_task}\n"]
        parts.append("## 需要合并的子任务代码\n")

        for i, sub in enumerate(sub_solutions):
            parts.append(f"### 子任务 {i+1}: {sub['task']}")
            parts.append(f"```python\n{sub['code']}\n```\n")

        prompt = "\n".join(parts)
        prompt += "\n请将以上代码片段合并成一个完整的、可运行的 Python 程序。"

        raw = await self.agent.call(prompt, context=context)

        if "```python" in raw:
            code = raw.split("```python")[-1].split("```")[0].strip()
        elif "```" in raw:
            code = raw.split("```")[1].split("```")[0].strip()
        else:
            code = raw.strip()

        return code
