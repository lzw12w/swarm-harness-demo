#!/usr/bin/env python3
"""
cli.py —— Swarm of Thought 命令行接口

用法:
  # 直接运行任务（swarm 模式）
  python cli.py run "实现一个LRU缓存"

  # 从文件读取任务描述
  python cli.py run -f task.txt

  # 对比实验：单 Agent vs Swarm
  python cli.py compare "实现一个 Markdown 转 HTML 转换器"

  # 查看上一次运行的分解树
  python cli.py tree

  # 查看事件日志
  python cli.py log

  # 在已有项目目录上工作（开启工具）
  python cli.py run "给这个项目加上日志模块" --work-dir ./myproject --tools
"""

import argparse
import asyncio
import json
import os
import sys
import time

from agent import Agent
from memory import SharedMemory
from orchestrator import Orchestrator
from config import SwarmConfig
from tools import create_default_registry, create_readonly_registry


# ===== 核心功能 =====


def get_agent_kwargs(args) -> dict:
    return {
        "model": args.model,
        "base_url": args.base_url,
        "api_key": args.api_key,
    }


def get_config(args) -> SwarmConfig:
    # 仅传入用户显式提供的字段，None 字段回落到 SwarmConfig 的 dataclass 默认值
    overrides = {
        "max_depth": args.max_depth,
        "max_concurrent": args.max_concurrent,
        "max_retries": args.max_retries,
        "timeout_per_call": args.timeout,
        "persist_path": args.state_file,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}
    overrides["verbose"] = not args.quiet
    overrides["persist_to_file"] = True
    return SwarmConfig(**overrides)


def read_task(args) -> str:
    """从参数或文件读取任务描述"""
    if args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            return f.read().strip()
    if args.task:
        return args.task
    print("错误: 请提供任务描述（直接输入或用 -f 指定文件）", file=sys.stderr)
    sys.exit(1)


async def cmd_run(args):
    """运行 Swarm 分治求解"""
    task = read_task(args)
    agent_kwargs = get_agent_kwargs(args)
    config = get_config(args)

    memory = SharedMemory(config=config)
    wd = os.path.abspath(args.work_dir)

    tools = create_default_registry(wd) if args.tools else None
    readonly_tools = create_readonly_registry(wd) if args.tools else None
    orchestrator = Orchestrator(
        memory=memory, config=config, agent_kwargs=agent_kwargs,
        tools=tools, readonly_tools=readonly_tools,
    )

    print(f"🤖 模型: {args.model}")
    print(f"🔧 工具: {'开启' if args.tools else '关闭'}")
    print(f"📂 工作目录: {wd}")
    print(f"📋 任务: {task[:120]}{'...' if len(task) > 120 else ''}")
    print()

    t0 = time.time()
    result = await orchestrator.run(task)
    elapsed = time.time() - t0

    stats = orchestrator.get_stats()

    if not args.quiet:
        print("\n" + memory.get_tree_summary())

    # 输出结果
    output_path = args.output or "result_swarm.py"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(result)

    print(f"\n✅ 完成 ({elapsed:.1f}s)")
    print(f"📏 代码: {result.count(chr(10))+1} 行, {len(result)} 字符")
    print(f"📊 LLM调用: {stats['total_llm_calls']}次, "
          f"节点: {stats['total_nodes']}, "
          f"深度: {stats['max_depth_reached']}, "
          f"重试: {stats['retries']}, "
          f"失败: {stats['failures']}")
    print(f"💾 代码 → {output_path}")
    print(f"💾 状态 → {config.persist_path}")


async def cmd_compare(args):
    """对比实验: 单 Agent vs Swarm"""
    task = read_task(args)
    agent_kwargs = get_agent_kwargs(args)
    config = get_config(args)

    print("=" * 60)
    print("🧪 对比实验: 单 Agent vs 递归分治 Swarm")
    print("=" * 60)
    print(f"📋 任务: {task[:120]}{'...' if len(task) > 120 else ''}")
    print(f"🤖 模型: {args.model}")
    print()

    # A. Baseline
    print("━" * 60)
    print("🅰️  Baseline: 单 Agent 直接生成")
    print("━" * 60)

    baseline_prompt = ("你是一个 Python 编程专家。请直接实现用户描述的编程任务。\n"
                       "输出完整的、可运行的 Python 代码。只输出一个 python 代码块。")
    baseline_agent = Agent(role="baseline", system_prompt=baseline_prompt, **agent_kwargs)

    t0 = time.time()
    raw = await baseline_agent.call(task)
    baseline_time = time.time() - t0

    if "```python" in raw:
        baseline_code = raw.split("```python")[1].split("```")[0].strip()
    elif "```" in raw:
        baseline_code = raw.split("```")[1].split("```")[0].strip()
    else:
        baseline_code = raw.strip()

    print(f"⏱️  耗时: {baseline_time:.1f}s")
    print(f"📏 代码: {baseline_code.count(chr(10))+1} 行")
    print()

    # B. Swarm
    print("━" * 60)
    print("🅱️  Swarm: 递归分治多 Agent")
    print("━" * 60)

    memory = SharedMemory(config=config)
    wd = os.path.abspath(args.work_dir)
    tools = create_default_registry(wd) if args.tools else None
    readonly_tools = create_readonly_registry(wd) if args.tools else None
    orchestrator = Orchestrator(
        memory=memory, config=config, agent_kwargs=agent_kwargs,
        tools=tools, readonly_tools=readonly_tools,
    )

    t0 = time.time()
    swarm_code = await orchestrator.run(task)
    swarm_time = time.time() - t0
    stats = orchestrator.get_stats()

    if not args.quiet:
        print("\n" + memory.get_tree_summary())

    print(f"\n⏱️  耗时: {swarm_time:.1f}s")
    print(f"📏 代码: {swarm_code.count(chr(10))+1} 行")
    print()

    # 保存
    with open("result_baseline.py", "w") as f:
        f.write(baseline_code)
    with open("result_swarm.py", "w") as f:
        f.write(swarm_code)

    # 对比表
    bl = baseline_code.count(chr(10)) + 1
    sl = swarm_code.count(chr(10)) + 1
    print("━" * 60)
    print("📝 结果对比")
    print("━" * 60)
    rows = [
        ("耗时(秒)", f"{baseline_time:.1f}", f"{swarm_time:.1f}"),
        ("代码行数", str(bl), str(sl)),
        ("LLM 调用", "1", str(stats["total_llm_calls"])),
        ("节点数", "1", str(stats["total_nodes"])),
        ("最大深度", "0", str(stats["max_depth_reached"])),
        ("重试", "0", str(stats["retries"])),
        ("失败", "0", str(stats["failures"])),
    ]
    print(f"  {'指标':<14} {'Baseline':>12} {'Swarm':>12}")
    print(f"  {'─'*14} {'─'*12} {'─'*12}")
    for label, b, s in rows:
        print(f"  {label:<14} {b:>12} {s:>12}")
    print()
    print("💾 result_baseline.py / result_swarm.py")


def cmd_tree(args):
    """查看分解树"""
    path = args.state_file
    if not os.path.exists(path):
        print(f"未找到状态文件: {path}", file=sys.stderr)
        sys.exit(1)

    memory = SharedMemory.load(path)
    print(memory.get_tree_summary())

    if args.detail:
        # 展开每个节点的解
        print()
        for nid in sorted(memory.nodes.keys(), key=lambda x: [int(p) for p in x.split(".")]):
            node = memory.nodes[nid]
            code = node.merged_solution or node.solution
            if code:
                print(f"── [{nid}] {node.task[:60]} ──")
                # 只显示前 20 行
                lines = code.split("\n")
                for line in lines[:20]:
                    print(f"  {line}")
                if len(lines) > 20:
                    print(f"  ... ({len(lines) - 20} more lines)")
                print()


def cmd_log(args):
    """查看事件日志"""
    path = args.state_file
    if not os.path.exists(path):
        print(f"未找到状态文件: {path}", file=sys.stderr)
        sys.exit(1)

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    events = data.get("events", [])
    if not events:
        print("暂无事件记录")
        return

    # 可选过滤
    event_type = args.type
    for e in events:
        if event_type and e.get("type") != event_type:
            continue
        print(f"[{e.get('ts', '?')[:19]}] {e.get('type', '?'):>10} | {e.get('node', '?'):>8} | {e.get('detail', '')[:80]}")


# ===== CLI 定义 =====


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="swarm",
        description="Swarm of Thought — 递归分治多 Agent 编程框架",
    )

    # 全局参数
    parser.add_argument("--model", default=os.getenv("LLM_MODEL", "gpt-4o-mini"),
                        help="LLM 模型名 (默认: gpt-4o-mini)")
    parser.add_argument("--base-url", default=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
                        help="LLM API base URL")
    parser.add_argument("--api-key", default=os.getenv("LLM_API_KEY", ""),
                        help="LLM API key (建议用环境变量 LLM_API_KEY)")
    parser.add_argument("--state-file", default="swarm_state.json",
                        help="分解树状态文件路径 (默认: swarm_state.json)")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="安静模式，减少输出")

    sub = parser.add_subparsers(dest="command", help="可用命令")

    # ---- run ----
    p_run = sub.add_parser("run", help="运行 Swarm 求解任务")
    p_run.add_argument("task", nargs="?", default=None, help="任务描述")
    p_run.add_argument("-f", "--file", help="从文件读取任务描述")
    p_run.add_argument("-o", "--output", default="result_swarm.py", help="输出文件路径")
    p_run.add_argument("-w", "--work-dir", default=".", help="工作目录（Agent 在此目录下读写文件）")
    p_run.add_argument("--tools", action=argparse.BooleanOptionalAction, default=True, help="开启工具（代码执行/文件读写/搜索），默认开启；用 --no-tools 关闭")
    p_run.add_argument("--max-depth", type=int, default=None, help="最大分解深度（默认走 SwarmConfig）")
    p_run.add_argument("--max-concurrent", type=int, default=None, help="最大并发数（默认走 SwarmConfig）")
    p_run.add_argument("--max-retries", type=int, default=None, help="最大重试次数（默认走 SwarmConfig）")
    p_run.add_argument("--timeout", type=float, default=None, help="单次调用超时秒数（默认走 SwarmConfig）")

    # ---- compare ----
    p_cmp = sub.add_parser("compare", help="对比实验: 单 Agent vs Swarm")
    p_cmp.add_argument("task", nargs="?", default=None, help="任务描述")
    p_cmp.add_argument("-f", "--file", help="从文件读取任务描述")
    p_cmp.add_argument("-w", "--work-dir", default=".", help="工作目录")
    p_cmp.add_argument("--tools", action=argparse.BooleanOptionalAction, default=True, help="开启工具，默认开启；用 --no-tools 关闭")
    p_cmp.add_argument("--max-depth", type=int, default=None)
    p_cmp.add_argument("--max-concurrent", type=int, default=None)
    p_cmp.add_argument("--max-retries", type=int, default=None)
    p_cmp.add_argument("--timeout", type=float, default=None)

    # ---- tree ----
    p_tree = sub.add_parser("tree", help="查看分解树")
    p_tree.add_argument("-d", "--detail", action="store_true", help="展开每个节点的代码")

    # ---- log ----
    p_log = sub.add_parser("log", help="查看事件日志")
    p_log.add_argument("-t", "--type", help="按事件类型过滤 (split/solve/merge/retry/error/fallback)")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    if args.command == "run":
        asyncio.run(cmd_run(args))
    elif args.command == "compare":
        asyncio.run(cmd_compare(args))
    elif args.command == "tree":
        cmd_tree(args)
    elif args.command == "log":
        cmd_log(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
