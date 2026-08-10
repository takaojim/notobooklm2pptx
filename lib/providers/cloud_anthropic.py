"""
Anthropic 雲端 API Provider。

使用者需提供自有的 Anthropic API Key (BYOK)。
支援 Claude 3.5 Sonnet / Claude 3 Opus 等模型。
"""

from __future__ import annotations

import base64
import io
import logging
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig

logger = logging.getLogger(__name__)


class AnthropicProvider(BaseProvider):
    """
    Anthropic API Provider (Claude)。

    能力：TEXT_INFERENCE, VISION_ANALYSIS
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="anthropic",
                model_name="claude-sonnet-4-20250514",
            )
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        return [
            ProviderCapability.TEXT_INFERENCE,
            ProviderCapability.VISION_ANALYSIS,
        ]

    def _get_client(self):
        """取得 Anthropic 客戶端。"""
        import anthropic
        return anthropic.Anthropic(api_key=self.config.api_key)

    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """透過 Claude API 進行文字推論。"""
        try:
            client = self._get_client()
            message = client.messages.create(
                model=self.config.model_name,
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )
            return message.content[0].text if message.content else None
        except Exception as e:
            self.log(f"Anthropic 文字推論失敗: {e}", level="error")
            return None

    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """透過 Claude API 進行視覺分析。"""
        try:
            buf = io.BytesIO()
            image.convert('RGB').save(buf, format='PNG')
            img_b64 = base64.b64encode(buf.getvalue()).decode('utf-8')

            client = self._get_client()
            message = client.messages.create(
                model=self.config.model_name,
                max_tokens=4096,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": img_b64,
                        }},
                        {"type": "text", "text": prompt},
                    ],
                }],
            )
            return message.content[0].text if message.content else None
        except Exception as e:
            self.log(f"Anthropic 視覺分析失敗: {e}", level="error")
            return None

    def verify_connection(self) -> tuple[bool, str]:
        if not self.config.api_key:
            return False, "缺少 Anthropic API Key"
        try:
            client = self._get_client()
            client.messages.create(
                model=self.config.model_name,
                max_tokens=10,
                messages=[{"role": "user", "content": "ping"}],
            )
            return True, "Anthropic API Key 驗證成功"
        except Exception as e:
            return False, f"Anthropic API 驗證失敗: {e}"
