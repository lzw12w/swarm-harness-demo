"""
main.py —— 入口 + 对比实验（增强版）
"""

import asyncio
import time
import os
from agent import Agent
from memory import SharedMemory
from orchestrator import Orchestrator
from config import SwarmConfig
from tools import create_default_registry, create_readonly_registry


# ===== Baseline =====

BASELINE_SYSTEM_PROMPT = """你是一个 Python 编程专家。请直接实现用户描述的编程任务。
输出完整的、可运行的 Python 代码。只输出一个 python 代码块。"""


async def baseline_solve(task: str, agent_kwargs: dict) -> tuple[str, float]:
    agent = Agent(role="baseline", system_prompt=BASELINE_SYSTEM_PROMPT, **agent_kwargs)
    t0 = time.time()
    raw = await agent.call(task)
    elapsed = time.time() - t0

    if "```python" in raw:
        code = raw.split("```python")[1].split("```")[0].strip()
    elif "```" in raw:
        code = raw.split("```")[1].split("```")[0].strip()
    else:
        code = raw.strip()
    return code, elapsed


# ===== Swarm =====

async def swarm_solve(task: str, agent_kwargs: dict, config: SwarmConfig = None,
                      use_tools: bool = False, work_dir: str = None) -> tuple[str, float, dict]:
    config = config or SwarmConfig()
    memory = SharedMemory(config=config)

    # 工具注入
    wd = work_dir or os.getcwd()
    tools = create_default_registry(wd) if use_tools else None                # Solver / Merger 用
    readonly_tools = create_readonly_registry(wd) if use_tools else None      # Splitter 用
    orchestrator = Orchestrator(memory=memory, config=config, agent_kwargs=agent_kwargs,
                                tools=tools, readonly_tools=readonly_tools)

    t0 = time.time()
    result = await orchestrator.run(task)
    elapsed = time.time() - t0

    print("\n" + memory.get_tree_summary())
    print("\n" + memory.get_event_log())
    return result, elapsed, orchestrator.get_stats()


# ===== Demo Task =====

DEMO_TASK = """实现一个命令行版的 Markdown 转 HTML 转换器。
要求:
1. 支持标题（# ~ ######）
2. 支持粗体（**text**）和斜体（*text*）
3. 支持无序列表（- item）和有序列表（1. item）
4. 支持代码块（```code```）
5. 支持链接（[text](url)）
6. 提供命令行接口，读取 .md 文件并输出 .html 文件
"""


async def main():
    agent_kwargs = {
        "model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
        "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        "api_key": os.getenv("LLM_API_KEY", ""),
    }

    # 环境变量未设置时回落到 SwarmConfig 的 dataclass 默认值
    cfg_overrides = {}
    if os.getenv("MAX_DEPTH"):
        cfg_overrides["max_depth"] = int(os.environ["MAX_DEPTH"])
    if os.getenv("MAX_CONCURRENT"):
        cfg_overrides["max_concurrent"] = int(os.environ["MAX_CONCURRENT"])
    if os.getenv("MAX_RETRIES"):
        cfg_overrides["max_retries"] = int(os.environ["MAX_RETRIES"])
    if os.getenv("TIMEOUT"):
        cfg_overrides["timeout_per_call"] = float(os.environ["TIMEOUT"])
    config = SwarmConfig(verbose=True, **cfg_overrides)

    task = os.getenv("TASK", DEMO_TASK)

    use_tools = os.getenv("USE_TOOLS", "false").lower() in ("true", "1", "yes")

    print("=" * 60)
    print("🧪 实验: 单 Agent vs 递归分治多 Agent")
    print("=" * 60)
    print(f"📋 任务: {task[:100]}...")
    print(f"🤖 模型: {agent_kwargs['model']}")
    print(f"🔧 工具: {'开启' if use_tools else '关闭'} (USE_TOOLS={use_tools})")
    print(f"⚙️  配置: depth={config.max_depth}, concurrent={config.max_concurrent}, "
          f"retries={config.max_retries}, timeout={config.timeout_per_call}s")
    print()

    # ----- A. Baseline -----
    print("━" * 60)
    print("🅰️  Baseline: 单 Agent 直接生成")
    print("━" * 60)
    baseline_code, baseline_time = await baseline_solve(task, agent_kwargs)
    print(f"⏱️  耗时: {baseline_time:.1f}s")
    print(f"📏 代码长度: {len(baseline_code)} 字符, {baseline_code.count(chr(10))+1} 行")
    print()

    # ----- B. Swarm -----
    print("━" * 60)
    print("🅱️  Swarm: 递归分治多 Agent")
    print("━" * 60)
    swarm_code, swarm_time, stats = await swarm_solve(task, agent_kwargs, config, use_tools=use_tools)
    print(f"\n⏱️  耗时: {swarm_time:.1f}s")
    print(f"📏 代码长度: {len(swarm_code)} 字符, {swarm_code.count(chr(10))+1} 行")
    print(f"📊 统计: {stats}")
    print()

    # ----- 保存结果 -----
    with open("result_baseline.py", "w") as f:
        f.write(f'"""\nBaseline 单 Agent 输出\n任务: {task[:100]}\n耗时: {baseline_time:.1f}s\n"""\n\n')
        f.write(baseline_code)

    with open("result_swarm.py", "w") as f:
        f.write(f'"""\nSwarm 递归分治输出\n任务: {task[:100]}\n耗时: {swarm_time:.1f}s\n统计: {stats}\n"""\n\n')
        f.write(swarm_code)

    # ----- 对比表 -----
    print("━" * 60)
    print("📝 结果对比")
    print("━" * 60)
    bl = baseline_code.count(chr(10)) + 1
    sl = swarm_code.count(chr(10)) + 1
    print(f"{'指标':<20} {'Baseline':<20} {'Swarm':<20}")
    print(f"{'─'*20} {'─'*20} {'─'*20}")
    print(f"{'耗时(秒)':<18} {baseline_time:<20.1f} {swarm_time:<20.1f}")
    print(f"{'代码行数':<18} {bl:<20} {sl:<20}")
    print(f"{'LLM 调用次数':<16} {1:<20} {stats['total_llm_calls']:<20}")
    print(f"{'分解节点数':<18} {1:<20} {stats['total_nodes']:<20}")
    print(f"{'最大深度':<18} {0:<20} {stats['max_depth_reached']:<20}")
    print(f"{'重试次数':<18} {0:<20} {stats['retries']:<20}")
    print(f"{'失败节点':<18} {0:<20} {stats['failures']:<20}")
    print()
    print("✅ 结果已保存到 result_baseline.py 和 result_swarm.py")
    print("📊 分解树已保存到 swarm_state.json")


if __name__ == "__main__":
    asyncio.run(main())
