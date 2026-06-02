#!/usr/bin/env python3
"""
tui.py —— Swarm of Thought 交互式终端 UI
类似 Claude Code / Codex CLI 的体验:
- 交互式输入任务
- 实时分解树可视化
- 流式状态更新
- 代码高亮输出
"""

import asyncio
import os
import sys
import time
from typing import Optional

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.layout import Layout
from rich.tree import Tree
from rich.text import Text
from rich.table import Table
from rich.syntax import Syntax
from rich.markdown import Markdown
from rich.prompt import Prompt
from rich.progress import SpinnerColumn, TextColumn, Progress
from rich.rule import Rule
from rich import box

from memory import SharedMemory
from orchestrator import Orchestrator
from config import SwarmConfig
from tools import create_default_registry, create_readonly_registry

console = Console()

# ===== 配色 =====
COLORS = {
    "brand":      "bold cyan",
    "success":    "bold green",
    "error":      "bold red",
    "warning":    "bold yellow",
    "info":       "dim",
    "highlight":  "bold white",
    "muted":      "dim white",
    "splitting":  "yellow",
    "solving":    "blue",
    "merging":    "magenta",
    "done":       "green",
    "failed":     "red",
    "pending":    "dim",
}

STATUS_ICONS = {
    "pending":    "○",
    "splitting":  "◉",
    "solving":    "⚙",
    "merging":    "⊕",
    "done":       "✓",
    "failed":     "✗",
}


# ===== 实时 TUI 渲染器 =====


class TUIRenderer:
    """负责将 SharedMemory 的状态实时渲染到终端"""

    def __init__(self, memory: SharedMemory, task: str):
        self.memory = memory
        self.task = task
        self.start_time = time.time()
        self.activity_log: list[str] = []  # 最近的活动日志
        self.max_log_lines = 12
        self.stats = {}

    def build_display(self) -> Group:
        """构建完整的显示内容"""
        parts = []

        # 分解树面板
        tree_panel = self._build_tree_panel()
        if tree_panel:
            parts.append(tree_panel)

        # 活动日志面板
        if self.activity_log:
            parts.append(self._build_log_panel())

        # 底部状态栏
        parts.append(self._build_status_bar())

        return Group(*parts)

    def _build_tree_panel(self) -> Optional[Panel]:
        """构建分解树面板"""
        if not self.memory.nodes:
            return None

        root_node = self.memory.nodes.get("0")
        if not root_node:
            return None

        tree = Tree(
            self._format_node_label("0"),
            guide_style="dim",
        )
        self._add_children_to_tree(tree, "0")

        return Panel(
            tree,
            title="[bold cyan] Decomposition Tree ",
            border_style="cyan",
            padding=(1, 2),
        )

    def _add_children_to_tree(self, parent_tree: Tree, node_id: str):
        """递归构建 rich Tree"""
        node = self.memory.nodes[node_id]
        for child_id in node.children_ids:
            if child_id in self.memory.nodes:
                label = self._format_node_label(child_id)
                child_tree = parent_tree.add(label)
                self._add_children_to_tree(child_tree, child_id)

    def _format_node_label(self, node_id: str) -> Text:
        """格式化节点标签"""
        node = self.memory.nodes[node_id]
        status = node.status
        icon = STATUS_ICONS.get(status, "?")
        color = COLORS.get(status, "white")

        label = Text()
        label.append(f"{icon} ", style=color)
        label.append(f"[{node_id}] ", style="dim")

        # 任务名截断
        task_text = node.task.replace("\n", " ")[:65]
        label.append(task_text, style="white" if status != "done" else "dim")

        # 状态标签
        if status == "done" and (node.solution or node.merged_solution):
            code = node.merged_solution or node.solution
            lines = code.count("\n") + 1
            label.append(f"  ({lines} lines)", style="dim green")
        elif status == "failed":
            err = (node.error or "")[:30]
            label.append(f"  {err}", style="dim red")
        elif status in ("splitting", "solving", "merging"):
            label.append(f"  {status}...", style=f"dim {color}")

        if node.retries > 0:
            label.append(f"  ↻{node.retries}", style="dim yellow")

        return label

    def _build_log_panel(self) -> Panel:
        """构建活动日志面板"""
        log_text = Text()
        # 显示最近 N 条
        recent = self.activity_log[-self.max_log_lines:]
        for line in recent:
            log_text.append(line + "\n")

        return Panel(
            log_text,
            title="[bold white] Activity ",
            border_style="dim",
            padding=(0, 2),
            height=min(len(recent) + 2, self.max_log_lines + 2),
        )

    def _build_status_bar(self) -> Table:
        """构建底部状态栏"""
        elapsed = time.time() - self.start_time

        table = Table(show_header=False, show_edge=False, box=None, padding=(0, 2))
        table.add_column(ratio=1)
        table.add_column(ratio=1)
        table.add_column(ratio=1)
        table.add_column(ratio=1)

        nodes_total = len(self.memory.nodes)
        nodes_done = sum(1 for n in self.memory.nodes.values() if n.status == "done")
        nodes_active = sum(1 for n in self.memory.nodes.values()
                          if n.status in ("splitting", "solving", "merging"))
        nodes_failed = sum(1 for n in self.memory.nodes.values() if n.status == "failed")

        llm_calls = self.stats.get("total_llm_calls", 0)

        table.add_row(
            Text(f"⏱ {elapsed:.0f}s", style="dim"),
            Text(f"✓ {nodes_done}/{nodes_total} nodes", style="green" if nodes_done == nodes_total and nodes_total > 0 else "dim"),
            Text(f"⚙ {nodes_active} active", style="cyan" if nodes_active > 0 else "dim"),
            Text(f"↗ {llm_calls} LLM calls", style="dim"),
        )

        if nodes_failed:
            table.add_row(
                Text(f"✗ {nodes_failed} failed", style="red"),
                Text(""), Text(""), Text(""),
            )

        return table

    def log(self, msg: str):
        """添加一条活动日志"""
        elapsed = time.time() - self.start_time
        self.activity_log.append(f"[dim]{elapsed:>6.1f}s[/dim]  {msg}")


# ===== Orchestrator 适配器 =====


class TUIOrchestrator(Orchestrator):
    """重写日志方法，把输出接入 TUI 渲染器"""

    def __init__(self, renderer: TUIRenderer, live: Live, **kwargs):
        super().__init__(**kwargs)
        self.renderer = renderer
        self.live = live

    def _log(self, msg: str):
        self.renderer.log(msg)
        self.renderer.stats = self.get_stats()
        self.live.update(self.renderer.build_display())


# ===== 交互式主循环 =====


def print_banner():
    banner = """
[bold cyan]  ╔═══════════════════════════════════════════════════╗
  ║         Swarm of Thought  v0.1                  ║
  ║         Recursive Divide & Conquer Agents       ║
  ╚═══════════════════════════════════════════════════╝[/]

  [dim]多个弱 Agent 递归分解 → 并行求解 → 自底向上合并
  用分治的力量，让简单涌现复杂。[/]
"""
    console.print(banner)


def print_config_summary(model: str, use_tools: bool, work_dir: str, config: SwarmConfig):
    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 2))
    table.add_column(style="dim", width=14)
    table.add_column()
    table.add_row("Model", f"[bold]{model}[/]")
    table.add_row("Tools", f"[green]enabled[/]" if use_tools else "[dim]disabled[/]")
    table.add_row("Work Dir", work_dir)
    table.add_row("Max Depth", str(config.max_depth))
    table.add_row("Concurrency", str(config.max_concurrent))
    table.add_row("Retries", str(config.max_retries))
    table.add_row("Timeout", f"{config.timeout_per_call:.0f}s")
    console.print(Panel(table, title="[bold] Config ", border_style="dim", width=50))


def display_result(code: str, elapsed: float, stats: dict):
    """显示最终结果"""
    console.print()
    console.print(Rule("[bold green] Result ", style="green"))
    console.print()

    # 代码高亮
    syntax = Syntax(
        code,
        "python",
        theme="monokai",
        line_numbers=True,
        word_wrap=True,
    )
    console.print(Panel(
        syntax,
        title="[bold] Generated Code ",
        border_style="green",
        padding=(1, 1),
    ))

    # 统计摘要
    table = Table(show_header=False, box=box.ROUNDED, border_style="dim")
    table.add_column(style="dim", width=16)
    table.add_column(style="bold")
    table.add_row("Time", f"{elapsed:.1f}s")
    table.add_row("Lines", str(code.count("\n") + 1))
    table.add_row("LLM Calls", str(stats.get("total_llm_calls", 0)))
    table.add_row("Nodes", str(stats.get("total_nodes", 0)))
    table.add_row("Max Depth", str(stats.get("max_depth_reached", 0)))
    table.add_row("Retries", str(stats.get("retries", 0)))
    table.add_row("Failures", str(stats.get("failures", 0)))
    console.print(table)


async def run_task(task: str, model: str, base_url: str, api_key: str,
                   use_tools: bool, work_dir: str, config: SwarmConfig):
    """执行一个任务，带实时 TUI"""

    agent_kwargs = {"model": model, "base_url": base_url, "api_key": api_key}
    memory = SharedMemory(config=config)
    wd = os.path.abspath(work_dir)
    tools = create_default_registry(wd) if use_tools else None
    readonly_tools = create_readonly_registry(wd) if use_tools else None

    renderer = TUIRenderer(memory=memory, task=task)

    console.print()
    console.print(Rule("[bold cyan] Running ", style="cyan"))
    console.print()

    with Live(renderer.build_display(), console=console, refresh_per_second=4, transient=False) as live:
        orchestrator = TUIOrchestrator(
            renderer=renderer,
            live=live,
            memory=memory,
            config=config,
            agent_kwargs=agent_kwargs,
            tools=tools,
            readonly_tools=readonly_tools,
        )

        t0 = time.time()
        result = await orchestrator.run(task)
        elapsed = time.time() - t0
        stats = orchestrator.get_stats()

        # 最终刷新一次
        renderer.stats = stats
        live.update(renderer.build_display())

    # 持久化
    if config.persist_to_file:
        memory.save()

    # 展示结果
    display_result(result, elapsed, stats)

    # 保存文件
    output_path = "result_swarm.py"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(result)
    console.print(f"\n  [dim]Code saved to [bold]{output_path}[/bold][/]")
    console.print(f"  [dim]State saved to [bold]{config.persist_path}[/bold][/]")

    return result


async def interactive_loop():
    """交互式主循环"""
    print_banner()

    # 从环境变量或默认值读取配置
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    api_key = os.getenv("LLM_API_KEY", "")
    use_tools = os.getenv("USE_TOOLS", "true").lower() in ("true", "1", "yes")
    work_dir = os.getenv("WORK_DIR", ".")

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
    config = SwarmConfig(verbose=False, **cfg_overrides)  # TUI 模式下用渲染器代替 print

    if not api_key:
        console.print("[bold red]  Error:[/] LLM_API_KEY 环境变量未设置")
        console.print("[dim]  export LLM_API_KEY=your-api-key[/]")
        return

    print_config_summary(model, use_tools, os.path.abspath(work_dir), config)
    console.print()

    # REPL 循环
    while True:
        try:
            console.print()
            task = Prompt.ask("[bold cyan]swarm[/] [dim]>[/]")
            task = task.strip()

            if not task:
                continue

            # 内置命令
            if task.lower() in ("exit", "quit", "q"):
                console.print("[dim]  Bye![/]")
                break

            if task.lower() == "help":
                print_help()
                continue

            if task.lower() == "tree":
                show_tree()
                continue

            if task.lower() == "config":
                print_config_summary(model, use_tools, os.path.abspath(work_dir), config)
                continue

            if task.lower().startswith("set "):
                model, use_tools, work_dir, config = handle_set(
                    task, model, base_url, api_key, use_tools, work_dir, config
                )
                continue

            if task.lower() == "tools on":
                use_tools = True
                console.print("  [green]Tools enabled[/]")
                continue

            if task.lower() == "tools off":
                use_tools = False
                console.print("  [dim]Tools disabled[/]")
                continue

            # 正常任务
            await run_task(task, model, base_url, api_key, use_tools, work_dir, config)

        except KeyboardInterrupt:
            console.print("\n[dim]  (Ctrl+C — 输入 exit 退出)[/]")
            continue
        except EOFError:
            console.print("\n[dim]  Bye![/]")
            break


def print_help():
    help_text = """
  [bold]Commands:[/]
    [cyan]<task>[/]          输入任务描述，开始分治求解
    [cyan]tree[/]            查看上一次的分解树
    [cyan]config[/]          查看当前配置
    [cyan]tools on/off[/]    开启/关闭工具
    [cyan]set <key> <val>[/] 修改配置 (model, depth, concurrent, workdir)
    [cyan]help[/]            显示帮助
    [cyan]exit[/]            退出

  [bold]Examples:[/]
    [dim]> 实现一个带 LRU 缓存的 HTTP 代理服务器
    > set model gpt-3.5-turbo
    > set depth 5
    > tools on
    > set workdir ./myproject[/]
"""
    console.print(help_text)


def handle_set(cmd: str, model, base_url, api_key, use_tools, work_dir, config):
    """处理 set 命令"""
    parts = cmd.split(None, 2)
    if len(parts) < 3:
        console.print("  [red]用法: set <key> <value>[/]")
        return model, use_tools, work_dir, config

    key, val = parts[1].lower(), parts[2]

    if key == "model":
        model = val
        console.print(f"  [green]model = {val}[/]")
    elif key == "depth":
        config.max_depth = int(val)
        console.print(f"  [green]max_depth = {val}[/]")
    elif key == "concurrent":
        config.max_concurrent = int(val)
        console.print(f"  [green]max_concurrent = {val}[/]")
    elif key == "retries":
        config.max_retries = int(val)
        console.print(f"  [green]max_retries = {val}[/]")
    elif key == "timeout":
        config.timeout_per_call = float(val)
        console.print(f"  [green]timeout = {val}s[/]")
    elif key in ("workdir", "work_dir", "dir"):
        work_dir = val
        console.print(f"  [green]work_dir = {os.path.abspath(val)}[/]")
    else:
        console.print(f"  [red]未知配置项: {key}[/]")
        console.print("  [dim]可用: model, depth, concurrent, retries, timeout, workdir[/]")

    return model, use_tools, work_dir, config


def show_tree():
    """显示上一次运行的分解树"""
    state_file = "swarm_state.json"
    if not os.path.exists(state_file):
        console.print("  [dim]暂无运行记录[/]")
        return

    memory = SharedMemory.load(state_file)
    if not memory.nodes:
        console.print("  [dim]分解树为空[/]")
        return

    renderer = TUIRenderer(memory=memory, task="")
    panel = renderer._build_tree_panel()
    if panel:
        console.print(panel)


# ===== 入口 =====


def main():
    asyncio.run(interactive_loop())


if __name__ == "__main__":
    main()
