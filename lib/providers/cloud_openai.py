"""
OpenAI 雲端 API Provider。

使用者需提供自有的 OpenAI API Key (BYOK)。
支援 GPT-4o (視覺+文字) 與 GPT-4-turbo 等模型。
"""

from __future__ import annotations

import base64
import io
import logging
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig

logger = logging.getLogger(__name__)


class OpenAIProvider(BaseProvider):
    """
    OpenAI API Provider。

    能力：TEXT_INFERENCE, VISION_ANALYSIS (GPT-4o 以上)
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="openai",
                model_name="gpt-4o",
            )
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        return [
            ProviderCapability.TEXT_INFERENCE,
            ProviderCapability.VISION_ANALYSIS,
        ]

    def _get_client(self):
        """取得 OpenAI 客戶端。"""
        from openai import OpenAI
        return OpenAI(api_key=self.config.api_key)

    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """透過 OpenAI API 進行文字推論。"""
        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self.config.model_name,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.choices[0].message.content
        except Exception as e:
            self.log(f"OpenAI 文字推論失敗: {e}", level="error")
            return None

    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """透過 OpenAI API 進行視覺分析。"""
        try:
            buf = io.BytesIO()
            image.convert('RGB').save(buf, format='PNG')
            img_b64 = base64.b64encode(buf.getvalue()).decode('utf-8')

            client = self._get_client()
            response = client.chat.completions.create(
                model=self.config.model_name,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {
                            "url": f"data:image/png;base64,{img_b64}"
                        }},
                    ],
                }],
            )
            return response.choices[0].message.content
        except Exception as e:
            self.log(f"OpenAI 視覺分析失敗: {e}", level="error")
            return None

    def verify_connection(self) -> tuple[bool, str]:
        if not self.config.api_key:
            return False, "缺少 OpenAI API Key"
        try:
            client = self._get_client()
            client.models.list()
            return True, "OpenAI API Key 驗證成功"
        except Exception as e:
            return False, f"OpenAI API 驗證失敗: {e}"
