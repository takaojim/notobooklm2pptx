"""
Ollama 本地掛載 Provider：透過 Ollama API 呼叫本地部署的 LLM / VLM 模型。

支援能力依掛載的模型而定：
- 純文字模型 (llama3, qwen2) → TEXT_INFERENCE
- 視覺模型 (llava, bakllava) → VISION_ANALYSIS + TEXT_INFERENCE
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig

logger = logging.getLogger(__name__)

# 已知具備視覺能力的 Ollama 模型前綴 (排除純文字模型如 gemma, glm)
_VISION_MODEL_PREFIXES = ('llava', 'bakllava', 'moondream', 'cogvlm', 'minicpm-v', 'qwen2-vl', 'llama3.2-vision')


class OllamaProvider(BaseProvider):
    """
    Ollama 本地 LLM/VLM Provider。

    透過 Ollama REST API (預設 http://localhost:11434) 進行推論。
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="ollama",
                model_name="llama3",
                base_url="http://localhost:11434",
            )
        if not config.base_url:
            config.base_url = "http://localhost:11434"
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        caps = [ProviderCapability.TEXT_INFERENCE]
        model_lower = self.config.model_name.lower()
        if any(model_lower.startswith(p) for p in _VISION_MODEL_PREFIXES):
            caps.append(ProviderCapability.VISION_ANALYSIS)
        return caps

    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """透過 Ollama /api/generate 進行文字推論。"""
        import requests
        url = f"{self.config.base_url}/api/generate"
        payload = {
            "model": self.config.model_name,
            "prompt": prompt,
            "stream": False,
        }
        try:
            resp = requests.post(url, json=payload, timeout=120)
            resp.raise_for_status()
            return resp.json().get("response", "")
        except Exception as e:
            self.log(f"Ollama 文字推論失敗: {e}", level="error")
            return None

    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """透過 Ollama /api/generate 配合 images 參數進行視覺分析。"""
        import base64
        import io
        import requests

        if not self.supports(ProviderCapability.VISION_ANALYSIS):
            self.log(
                f"模型 {self.config.model_name} 不支援視覺分析，"
                f"請使用 llava/bakllava 等 VLM 模型",
                level="error"
            )
            return None

        # 將圖片轉為 base64
        buf = io.BytesIO()
        image.convert('RGB').save(buf, format='PNG')
        img_b64 = base64.b64encode(buf.getvalue()).decode('utf-8')

        url = f"{self.config.base_url}/api/generate"
        payload = {
            "model": self.config.model_name,
            "prompt": prompt,
            "images": [img_b64],
            "stream": False,
        }
        try:
            resp = requests.post(url, json=payload, timeout=120)
            resp.raise_for_status()
            return resp.json().get("response", "")
        except Exception as e:
            self.log(f"Ollama 視覺分析失敗: {e}", level="error")
            return None

    def verify_connection(self) -> tuple[bool, str]:
        """精確測試 Ollama 伺服器與指定模型是否存在。"""
        import requests
        try:
            resp = requests.get(f"{self.config.base_url}/api/tags", timeout=5)
            if resp.status_code != 200:
                return False, f"Ollama 伺服器回應異常 (HTTP {resp.status_code})"

            models_data = resp.json().get("models", [])
            installed_models = [m.get("name", "") for m in models_data]

            target = self.config.model_name.strip()
            if not target:
                return True, f"Ollama 伺服器連線正常 (現有模型: {installed_models})"

            # 檢查模型是否存在 (支援相符判斷如 llava vs llava:latest)
            target_lower = target.lower()
            found = False
            for m in installed_models:
                m_lower = m.lower()
                m_base = m_lower.split(":")[0]
                t_base = target_lower.split(":")[0]
                if m_lower == target_lower or m_base == t_base or m_lower.startswith(target_lower):
                    found = True
                    break

            if not found:
                short_list = [m for m in installed_models[:3]]
                return False, f"未找到模型 '{target}' (已安裝模型: {short_list})"

            return True, f"Ollama 模型 '{target}' 連線就緒"

        except Exception as e:
            return False, f"無法連線至 Ollama ({self.config.base_url}): {e}"

    def list_models(self) -> List[str]:
        """列出 Ollama 伺服器上已安裝的模型。"""
        import requests
        try:
            resp = requests.get(f"{self.config.base_url}/api/tags", timeout=5)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            return [m.get("name", "") for m in models]
        except Exception as e:
            self.log(f"列出 Ollama 模型失敗: {e}", level="warning")
            return []
