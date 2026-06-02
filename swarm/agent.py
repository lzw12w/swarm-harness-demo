"""
基础 Agent 类 —— 增强版
支持两种工具调用模式:
1. OpenAI function calling（模型原生支持时）
2. 文本指令解析（弱模型不支持 function calling 时的降级方案）
"""

import os
import json
import re
import httpx
from typing import Optional
from .tools import ToolRegistry, ToolResult


class Agent:
    """最小 Agent：system prompt + user prompt + 可选工具 → LLM 响应"""

    def __init__(
        self,
        role: str,
        system_prompt: str,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: float = 0.7,
        tools: Optional[ToolRegistry] = None,
        max_tool_rounds: int = 3,
    ):
        self.role = role
        self.system_prompt = system_prompt
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "")
        self.temperature = temperature
        self.tools = tools
        self.max_tool_rounds = max_tool_rounds  # 防止无限工具调用循环

    async def call(self, user_prompt: str, context: str = "") -> str:
        """调用 LLM，如果有工具则支持多轮工具调用"""
        system = self.system_prompt
        if self.tools:
            system += "\n\n" + self.tools.list_tools_description()

        messages = [{"role": "system", "content": system}]
        if context:
            messages.append({"role": "user", "content": f"[上下文]\n{context}"})
        messages.append({"role": "user", "content": user_prompt})

        # 多轮工具调用循环
        for round_i in range(self.max_tool_rounds + 1):
            response_text = await self._raw_call(messages)

            if not self.tools:
                return response_text

            # 检查是否包含工具调用
            tool_calls = self._parse_tool_calls(response_text)
            if not tool_calls:
                # 没有工具调用，返回最终结果
                return response_text

            if round_i >= self.max_tool_rounds:
                # 达到最大轮次，强制返回
                return response_text

            # 执行工具调用，把结果追加到对话中
            messages.append({"role": "assistant", "content": response_text})

            tool_results = []
            for tc in tool_calls:
                result = await self.tools.execute(tc["tool"], tc["args"])
                tool_results.append(
                    f"[工具 {tc['tool']}] {'成功' if result.success else '失败'}\n"
                    f"输出: {result.output[:2000]}\n"
                    f"{'错误: ' + result.error if result.error else ''}"
                )

            messages.append({
                "role": "user",
                "content": "工具执行结果:\n\n" + "\n---\n".join(tool_results)
                           + "\n\n请根据工具结果继续。如果代码有问题请修复。"
            })

        return response_text

    async def call_json(self, user_prompt: str, context: str = "") -> dict:
        """调用 LLM 并解析 JSON 响应"""
        raw = await self.call(user_prompt, context)
        # 尝试从 markdown code block 中提取 JSON
        if "```json" in raw:
            raw = raw.split("```json")[1].split("```")[0]
        elif "```" in raw:
            # 可能是没标 json 的 code block
            candidate = raw.split("```")[1].split("```")[0].strip()
            if candidate.startswith("{") or candidate.startswith("["):
                raw = candidate
        return json.loads(raw.strip())

    async def _raw_call(self, messages: list[dict]) -> str:
        """底层 LLM API 调用"""
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "messages": messages,
                    "temperature": self.temperature,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    def _parse_tool_calls(self, text: str) -> list[dict]:
        """
        从 LLM 输出的文本中解析工具调用。
        支持格式:
        ```tool_call
        {"tool": "execute_python", "args": {"code": "print(1+1)"}}
        ```
        """
        calls = []
        pattern = r"```tool_call\s*\n(.*?)\n\s*```"
        matches = re.findall(pattern, text, re.DOTALL)
        for match in matches:
            try:
                parsed = json.loads(match.strip())
                if "tool" in parsed and "args" in parsed:
                    calls.append(parsed)
            except json.JSONDecodeError:
                continue
        return calls

    def __repr__(self):
        tool_names = list(self.tools.tools.keys()) if self.tools else []
        return f"Agent(role={self.role}, model={self.model}, tools={tool_names})"
