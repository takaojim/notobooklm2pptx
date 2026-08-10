"""
Provider 註冊中心與統一管理。

管理五大 Agent 角色各自的 Provider 綁定：
- pro_provider:     Pro Agent (Architect) 的推論引擎
- flash_provider:   Flash Agent (Vision/OCR) 的視覺引擎
- sonnet_provider:  Sonnet Agent (Executor) 的擦除/組裝引擎
- opus_provider:    Opus Agent (QA) 的驗證引擎
- coordinator_provider: Coordinator 的決策引擎

預設全部使用地端免費方案 (LocalNativeProvider)。
使用者可透過 GUI 切換為 Ollama / Gemini / OpenAI / Anthropic。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Optional

from lib.providers.base import BaseProvider, ProviderConfig
from lib.providers.local_native import LocalNativeProvider

logger = logging.getLogger(__name__)

# 設定檔儲存位置
_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".notebooklm2pptx")
_CONFIG_FILE = os.path.join(_CONFIG_DIR, "provider_config.json")


def _create_provider(config: ProviderConfig) -> BaseProvider:
    """根據 ProviderConfig 建立對應的 Provider 實例。"""
    ptype = config.provider_type.lower()

    if ptype == "local":
        return LocalNativeProvider(config)
    elif ptype == "ollama":
        from lib.providers.ollama_provider import OllamaProvider
        return OllamaProvider(config)
    elif ptype == "universal_openai" or ptype == "openai-compatible" or ptype == "universal":
        from lib.providers.universal_openai import UniversalOpenAIProvider
        return UniversalOpenAIProvider(config)
    elif ptype == "gemini":
        from lib.providers.cloud_gemini import GeminiProvider
        return GeminiProvider(config)
    elif ptype == "openai":
        from lib.providers.cloud_openai import OpenAIProvider
        return OpenAIProvider(config)
    elif ptype == "anthropic":
        from lib.providers.cloud_anthropic import AnthropicProvider
        return AnthropicProvider(config)
    else:
        logger.warning(f"未知的 provider_type: {ptype}，使用地端免費方案")
        return LocalNativeProvider(config)


class ProviderRegistry:
    """
    Provider 註冊中心。

    管理五大 Agent 角色各自綁定的 AI Provider。
    提供載入/儲存設定、切換 Provider、連線測試等功能。
    """

    # 五大角色的 slot 名稱
    ROLES = ('planner', 'vision', 'layout', 'qa', 'coordinator')

    def __init__(self):
        # 預設全部使用地端免費方案
        self._providers: Dict[str, BaseProvider] = {}
        self._configs: Dict[str, ProviderConfig] = {}

        for role in self.ROLES:
            default_config = ProviderConfig(
                provider_type="local",
                model_name="native",
            )
            self._configs[role] = default_config
            self._providers[role] = LocalNativeProvider(default_config)

    def get(self, role: str) -> BaseProvider:
        """取得指定角色的 Provider。"""
        if role not in self._providers:
            raise ValueError(f"未知的角色: {role}，可用角色: {self.ROLES}")
        return self._providers[role]

    def set(self, role: str, config: ProviderConfig) -> BaseProvider:
        """設定指定角色的 Provider。"""
        if role not in self.ROLES:
            raise ValueError(f"未知的角色: {role}，可用角色: {self.ROLES}")

        provider = _create_provider(config)
        self._configs[role] = config
        self._providers[role] = provider
        logger.info(f"角色 [{role}] 已切換至 [{config.provider_type}/{config.model_name}]")
        return provider

    def get_config(self, role: str) -> ProviderConfig:
        """取得指定角色的 ProviderConfig。"""
        return self._configs.get(role, ProviderConfig())

    def get_all_configs(self) -> Dict[str, Dict[str, Any]]:
        """取得所有角色的設定 (可序列化)。"""
        result = {}
        for role in self.ROLES:
            cfg = self._configs.get(role)
            if cfg:
                result[role] = {
                    'provider_type': cfg.provider_type,
                    'model_name': cfg.model_name,
                    'api_key': cfg.api_key,
                    'base_url': cfg.base_url,
                    'extra': cfg.extra,
                }
        return result

    def verify_connection(self, role: str) -> tuple[bool, str]:
        """詳細測試指定角色的 Provider 連線與模型真實存在狀態。"""
        provider = self.get(role)
        return provider.verify_connection()

    def test_connection(self, role: str) -> bool:
        """測試指定角色的 Provider 是否可連線。"""
        ok, _ = self.verify_connection(role)
        return ok

    # --- 設定檔持久化 ---

    def save_to_file(self, path: str = None) -> None:
        """將所有角色設定儲存至 JSON 檔案。"""
        if path is None:
            path = _CONFIG_FILE
        os.makedirs(os.path.dirname(path), exist_ok=True)

        data = self.get_all_configs()
        # 不儲存 API Key 的明文 (安全考量)
        for role_data in data.values():
            if role_data.get('api_key'):
                role_data['api_key'] = '***REDACTED***'

        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Provider 設定已儲存至: {path}")

    def load_from_file(self, path: str = None) -> None:
        """從 JSON 檔案載入角色設定。"""
        if path is None:
            path = _CONFIG_FILE
        if not os.path.exists(path):
            logger.info("未找到 Provider 設定檔，使用預設值")
            return

        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            for role, role_data in data.items():
                if role in self.ROLES:
                    config = ProviderConfig(
                        provider_type=role_data.get('provider_type', 'local'),
                        model_name=role_data.get('model_name', 'native'),
                        api_key=role_data.get('api_key', ''),
                        base_url=role_data.get('base_url', ''),
                        extra=role_data.get('extra', {}),
                    )
                    # 跳過被遮蔽的 API Key
                    if config.api_key == '***REDACTED***':
                        config.api_key = ''
                    self.set(role, config)

            logger.info(f"Provider 設定已從 {path} 載入")
        except Exception as e:
            logger.warning(f"載入 Provider 設定檔失敗: {e}")


# 全域單例
_registry: Optional[ProviderRegistry] = None


def get_registry() -> ProviderRegistry:
    """取得全域 ProviderRegistry 單例。"""
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
        _registry.load_from_file()
    return _registry
