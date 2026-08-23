"""从 .env 或进程环境读取单一 OpenAI 兼容端点配置。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from dotenv import dotenv_values

from .errors import ConfigurationError


TIMEOUT_PATTERN = re.compile(r"^(?P<value>\d+(?:\.\d+)?)(?P<unit>s|min)?$", re.IGNORECASE)


@dataclass(frozen=True)
class LLMConfig:
    api_key: str
    base_url: str
    model: str
    timeout_seconds: float = 30.0

    @classmethod
    def load(
        cls,
        env_path: str | Path | None = None,
        *,
        environ: Mapping[str, str] | None = None,
    ) -> "LLMConfig":
        values: dict[str, str] = {}
        if env_path is not None:
            path = Path(env_path)
            if path.exists():
                loaded = dotenv_values(path)
                values.update(
                    {key: value for key, value in loaded.items() if value is not None}
                )
        values.update(dict(os.environ if environ is None else environ))

        api_key = values.get("LLM_API_KEY", "").strip()
        base_url = values.get("LLM_BASE_URL", "").strip().rstrip("/")
        model = values.get("LLM_MODEL", "").strip()
        timeout_text = values.get("LLM_TIMEOUT_SECONDS", "30").strip()
        if not api_key:
            raise ConfigurationError("缺少 LLM_API_KEY，未调用云端模型。")
        if not base_url:
            raise ConfigurationError("缺少 LLM_BASE_URL，未调用云端模型。")
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ConfigurationError("LLM_BASE_URL 必须是无内嵌凭据的 HTTPS 地址。")
        if not model or any(character.isspace() for character in model):
            raise ConfigurationError("LLM_MODEL 缺失或格式无效。")
        matched_timeout = TIMEOUT_PATTERN.fullmatch(timeout_text)
        if matched_timeout is None:
            raise ConfigurationError(
                "LLM_TIMEOUT_SECONDS 必须是数字秒数，或使用 30s、1min 格式。"
            )
        timeout = float(matched_timeout.group("value"))
        if (matched_timeout.group("unit") or "").lower() == "min":
            timeout *= 60
        if not 1 <= timeout <= 120:
            raise ConfigurationError("LLM_TIMEOUT_SECONDS 必须在 1 到 120 秒之间。")
        return cls(api_key=api_key, base_url=base_url, model=model, timeout_seconds=timeout)

    def public_summary(self) -> dict[str, object]:
        return {
            "api_key_configured": bool(self.api_key),
            "base_url": self.base_url,
            "model": self.model,
            "timeout_seconds": self.timeout_seconds,
        }
