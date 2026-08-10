"""
AI 模型 Provider 抽象基底層。

定義所有 Provider 必須實作的介面：
- 文字推論 (text inference)
- 視覺分析 (vision analysis)
- 圖像修復 (image inpainting)

每個 Provider (Local/Ollama/Cloud) 只需實作自身支援的能力即可，
不支援的方法回傳 None 或拋出 NotImplementedError。
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from PIL import Image

logger = logging.getLogger(__name__)


class ProviderCapability(Enum):
    """Provider 支援的能力類型。"""
    TEXT_INFERENCE = "text_inference"      # 文字推論 (Pro/Opus/Coordinator)
    VISION_ANALYSIS = "vision_analysis"    # 視覺辨識 (Flash)
    IMAGE_INPAINTING = "image_inpainting"  # 圖像修復 (Sonnet/LaMa)
    OCR = "ocr"                           # 文字偵測 (EasyOCR/Tesseract)


@dataclass
class ProviderConfig:
    """Provider 連線與模型設定。"""
    provider_type: str = "local"          # "local" | "ollama" | "gemini" | "openai" | "anthropic"
    model_name: str = ""                  # 模型名稱 (如 "llava", "gemini-2.0-flash", "gpt-4o")
    api_key: str = ""                     # 雲端 API Key (BYOK)
    base_url: str = ""                    # Ollama 或自訂 API 的 URL
    extra: Dict[str, Any] = field(default_factory=dict)  # 額外參數


class BaseProvider(ABC):
    """
    所有 AI Provider 的抽象基底類別。

    子類別實作 text_inference / vision_analysis / image_inpainting 等方法。
    不支援的能力可保留預設 (回傳 None 或拋出 NotImplementedError)。
    """

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.logger = logging.getLogger(f"provider.{config.provider_type}")

    @property
    @abstractmethod
    def capabilities(self) -> List[ProviderCapability]:
        """回傳此 Provider 支援的能力清單。"""
        ...

    def supports(self, cap: ProviderCapability) -> bool:
        """檢查是否支援指定的能力。"""
        return cap in self.capabilities

    # --- 文字推論 ---
    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """
        純文字推論：給定 prompt，回傳模型的文字回覆。
        用於 Pro (架構分析)、Opus (QA 驗證) 與 Coordinator (品質決策)。
        """
        raise NotImplementedError(f"{self.config.provider_type} 不支援 text_inference")

    # --- 視覺分析 ---
    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """
        視覺分析：給定圖片與提示詞，回傳圖片分析結果文字 (JSON/文字)。
        用於 Flash Agent 的圖文提取。
        """
        raise NotImplementedError(f"{self.config.provider_type} 不支援 vision_analysis")

    # --- OCR 偵測 ---
    def ocr_detect(self, image: Image.Image, min_confidence: float = 0.25,
                   **kwargs) -> List[Dict[str, Any]]:
        """
        OCR 文字偵測：回傳文字區塊列表 (box_2d, text, confidence)。
        用於 Flash Agent 的文字座標定位。
        """
        raise NotImplementedError(f"{self.config.provider_type} 不支援 ocr_detect")

    # --- 圖像修復 ---
    def image_inpainting(self, image: Image.Image, mask: Image.Image,
                         **kwargs) -> Optional[Image.Image]:
        """
        圖像修復：給定原圖與遮罩，回傳修復後的影像。
        用於 Sonnet Agent 的背景文字擦除。
        """
        raise NotImplementedError(f"{self.config.provider_type} 不支援 image_inpainting")

    # --- 連線測試 ---
    def verify_connection(self) -> Tuple[bool, str]:
        """
        詳細連線與模型可用性測試。
        Returns:
            (is_ok: bool, message: str)
        """
        return True, "地端方案連線正常"

    def test_connection(self) -> bool:
        """測試 Provider 是否可正常連線。"""
        ok, _ = self.verify_connection()
        return ok

    def log(self, msg: str, level: str = "info") -> None:
        prefix = f"[{self.config.provider_type}/{self.config.model_name}]"
        getattr(self.logger, level)(f"{prefix} {msg}")
