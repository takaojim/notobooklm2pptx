"""
通用 OpenAI 相容 API Provider。

支援自訂 base_url 與 api_key。
可用於對接 LM Studio, llama.cpp, vLLM, agy.cli 以及 OpenAI 官方 API。
"""

from __future__ import annotations

import base64
import io
import logging
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig

logger = logging.getLogger(__name__)


class UniversalOpenAIProvider(BaseProvider):
    """
    通用 OpenAI 相容 Provider。

    能力：TEXT_INFERENCE, VISION_ANALYSIS
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="universal_openai",
                model_name="qwen2.5-coder",
                base_url="http://localhost:1234/v1",
            )
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        return [
            ProviderCapability.TEXT_INFERENCE,
            ProviderCapability.VISION_ANALYSIS,
        ]

    def _get_client(self):
        """取得 OpenAI 客戶端，並套用自訂的 base_url。"""
        from openai import OpenAI
        # 若為本地端，可省略 api_key，但 openai client 初始化需要，因此補上 dummy key
        api_key = self.config.api_key or "sk-dummy"
        base_url = self.config.base_url or "http://localhost:1234/v1"
        return OpenAI(api_key=api_key, base_url=base_url)

    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """進行文字推論。"""
        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self.config.model_name,
                messages=[{"role": "user", "content": prompt}],
                timeout=60,
            )
            return response.choices[0].message.content
        except Exception as e:
            self.log(f"通用 OpenAI 文字推論失敗: {e}", level="error")
            return None

    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """進行視覺分析。"""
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
                timeout=60,
            )
            return response.choices[0].message.content
        except Exception as e:
            self.log(f"通用 OpenAI 視覺分析失敗: {e}", level="error")
            return None

    def verify_connection(self) -> tuple[bool, str]:
        try:
            client = self._get_client()
            # 獲取模型列表以驗證連線
            models = client.models.list()
            model_names = [m.id for m in models.data]
            
            # 若有指定模型，檢查是否存在
            if self.config.model_name:
                # 做模糊比對
                matched = [m for m in model_names if self.config.model_name.lower() in m.lower()]
                if not matched:
                    return False, f"連線成功，但未找到模型 '{self.config.model_name}'。可用模型: {model_names}"
            return True, f"連線成功！可用模型: {model_names[:5]}..."
        except Exception as e:
            return False, f"連線失敗: {e}"
