"""只读环境变量配置。

约定（与订单统一技术约定一致）：
- 配置与密钥只从环境变量读取，代码内不写死任何密钥；
- 本工程不引入向境外发送数据的第三方 SDK，网关地址为空时只走本地接口桩。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: 模板与配置文件的相对路径，可用环境变量覆盖。
DEFAULT_TEMPLATE_REL = "prompts/ops/copy_xiaohongshu/v1.md"
DEFAULT_POOL_REL = "configs/hashtag_pool.yaml"


@dataclass(frozen=True)
class Settings:
    """运行时配置快照；所有字段都来自环境变量或工程内默认路径。"""

    feature_code: str = "ops.copy.xiaohongshu"
    template_path: Path = field(
        default_factory=lambda: PROJECT_ROOT
        / os.environ.get("OPS_XHS_TEMPLATE", DEFAULT_TEMPLATE_REL)
    )
    hashtag_pool_path: Path = field(
        default_factory=lambda: PROJECT_ROOT
        / os.environ.get("OPS_XHS_HASHTAG_POOL", DEFAULT_POOL_REL)
    )
    samples_dir: Path = field(
        default_factory=lambda: PROJECT_ROOT
        / os.environ.get("OPS_XHS_SAMPLES_DIR", "samples")
    )
    #: S5-GW 模型网关；为空表示使用本地接口桩，不会发起外部请求。
    gateway_base_url: str = field(
        default_factory=lambda: os.environ.get("MODEL_GATEWAY_BASE_URL", "")
    )
    gateway_api_key: str = field(
        default_factory=lambda: os.environ.get("MODEL_GATEWAY_API_KEY", "")
    )
    gateway_model: str = field(
        default_factory=lambda: os.environ.get("MODEL_GATEWAY_MODEL", "stub-writer-v1")
    )
    #: 后置检查器判定 L2 草稿的固定等级。
    review_level: str = "L2"

    @property
    def gateway_enabled(self) -> bool:
        """只有配置了网关地址才认为外部网关可用，否则走本地桩。"""
        return bool(self.gateway_base_url.strip())


def load_settings() -> Settings:
    """从当前进程环境变量构建配置快照（只读，不写回环境）。"""
    return Settings()
