"""
config.py —— 全局配置，集中管理所有可调参数。
"""

from dataclasses import dataclass


@dataclass
class SwarmConfig:
    """框架配置"""

    # 分解控制
    max_depth: int = 8                  # 最大递归深度
    # 不限制子任务数量，由模型自由拆分，并发控制兜底资源

    # 容错控制
    max_retries: int = 2                # 每个 Agent 调用最大重试次数
    timeout_per_call: float = 60000.0      # 单次 LLM 调用超时（秒）

    # 并发控制
    max_concurrent: int = 5             # 最大并发 LLM 调用数（避免打爆 API）

    # Token 预算
    max_context_chars: int = 30000000000       # 传给 Agent 的 context 最大字符数

    # 持久化
    persist_to_file: bool = True        # 是否将分解树持久化到 JSON 文件
    persist_path: str = "swarm_state.json"

    # 日志
    verbose: bool = True                # 是否打印详细日志
