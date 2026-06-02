# Swarm of Thought

一个**递归分治式**的多 Agent 编程框架——把复杂的编程任务自动拆解成树形子任务，分别求解后再向上合并，最终拼出一份完整代码。

> 灵感来自软件工程里的"分而治之"：把一个大需求拆成模块，模块再拆成函数，每层只解决一个明确的小问题，最后再像搭积木一样组装回完整系统。

---

## ✨ 核心特性

- 🌳 **递归分治**：Splitter / Solver / Merger 三角色协作，按需向下分解任务
- 🔁 **容错可控**：内置重试、超时、并发信号量，单节点失败不阻塞全局
- 🛠️ **工具调用**：Solver / Merger 可执行 Python、读写文件、`grep` / `code_map` 浏览代码
- 💾 **可持久化**：分解树和事件日志写入 `swarm_state.json`，支持事后回放
- 📊 **对比实验**：内置 Baseline（单 Agent 直答）vs Swarm 的 A/B 评测
- 🎨 **多种交互**：CLI、Rich TUI、Demo 脚本任选

---

## 🏗️ 架构

```
                ┌────────────┐
                │Orchestrator│   ←  并发 / 重试 / 持久化
                └─────┬──────┘
            split / solve / merge
            ┌─────────┼─────────┐
            ▼         ▼         ▼
       ┌────────┐ ┌────────┐ ┌────────┐
       │Splitter│ │ Solver │ │ Merger │
       └────────┘ └────────┘ └────────┘
            │         │         │
            └─────────┼─────────┘
                      ▼
              ┌──────────────┐
              │ SharedMemory │  ←  分解树 + 事件日志
              └──────────────┘
                      │
                      ▼
              ┌──────────────┐
              │ ToolRegistry │  ←  exec / read / write / grep
              └──────────────┘
```

| 角色 | 输入 | 输出 | 职责 |
| --- | --- | --- | --- |
| Splitter | 任务描述 | `atomic` 或子任务列表 | 判断是否原子，需要拆分时输出子任务 |
| Solver | 子任务 + 上下文 | Python 代码片段 | 实现单个原子任务 |
| Merger | 子方案集合 | 整合后的代码 | 合并兄弟节点的产出 |

---

## 🚀 快速开始

### 1. 安装依赖

```bash
git clone https://github.com/lzw12w/swarm-harness-demo.git
cd swarm-harness-demo
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置 LLM

复制 `.env.example` 为 `.env`，填入任意 OpenAI 兼容服务的 Key（OpenAI / DeepSeek / SiliconFlow / Ollama / 火山方舟……）。

```bash
export LLM_API_KEY=sk-xxxx
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini
```

### 3. 跑起来

```bash
# 交互式 TUI（推荐）
python tui.py

# 命令行直接跑一个任务
python cli.py run "实现一个支持过期时间的 LRU 缓存"

# 在已有项目目录上工作（开启工具调用）
python cli.py run "为这个项目补齐单元测试" --work-dir ./my_proj --tools

# 单 Agent vs Swarm 对比实验
python cli.py compare "实现命令行版 Markdown → HTML 转换器"

# Demo（main.py 内置任务）
python main.py
```

---

## 🧰 CLI 速查

| 子命令 | 用途 |
| --- | --- |
| `run` | 用 Swarm 求解一个任务并把结果写入 `result_swarm.py` |
| `compare` | Baseline vs Swarm 同任务对比，输出耗时 / 行数 / 调用次数表 |
| `tree` | 查看上一次运行的分解树（`-d` 展开每节点代码） |
| `log` | 查看持久化事件日志（`-t split/solve/merge/retry/error/fallback` 过滤） |

常用全局参数：`--model` / `--base-url` / `--api-key` / `--state-file` / `-q`。

`run` / `compare` 额外参数：

- `-f task.txt` 从文件读任务描述
- `-w ./project` 指定工作目录（开启 `--tools` 时 Agent 在此目录读写文件）
- `--no-tools` 关闭工具调用（默认开启）
- `--max-depth / --max-concurrent / --max-retries / --timeout` 覆盖 `SwarmConfig` 默认值

---

## ⚙️ 配置

所有可调参数集中在 [config.py](./config.py) 的 `SwarmConfig`：

```python
SwarmConfig(
    max_depth=8,           # 最大递归深度
    max_concurrent=5,      # 最大并发 LLM 调用
    max_retries=2,         # 单节点最大重试
    timeout_per_call=60,   # 单次 LLM 超时（秒）
    persist_to_file=True,  # 持久化到 swarm_state.json
    verbose=True,
)
```

---

## 🧪 测试

```bash
pytest tests/ -q
```

覆盖了 contracts 校验、memory 持久化、CLI 参数解析、tools 工具调用、orchestrator 编排等。

---

## 📁 文件结构

```
.
├── swarm/                # 核心库
│   ├── __init__.py       # 对外统一入口
│   ├── agent.py          # 基础 Agent 类（OpenAI 兼容 + 文本工具调用）
│   ├── config.py         # SwarmConfig 全局配置
│   ├── contracts.py      # Splitter / Solver / Merger 之间的强类型契约
│   ├── memory.py         # SharedMemory：分解树 + 事件日志
│   ├── tools.py          # 工具系统（exec / read / write / search 等）
│   ├── splitter.py       # Splitter 角色
│   ├── solver.py         # Solver 角色
│   ├── merger.py         # Merger 角色
│   └── orchestrator.py   # 调度器：并发 / 重试 / 持久化
│
├── tests/                # 单元测试
│   ├── conftest.py
│   ├── test_agent_orchestration.py
│   ├── test_cli.py
│   ├── test_contracts.py
│   ├── test_memory.py
│   └── test_tools.py
│
├── cli.py                # 命令行入口（run / compare / tree / log）
├── tui.py                # Rich 实时 TUI
├── demo.py               # Baseline vs Swarm 演示脚本
│
├── requirements.txt
├── .env.example
├── LICENSE
└── README.md
```

---

## 📜 License

[MIT](./LICENSE)
