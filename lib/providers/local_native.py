"""
地端免費 Provider：使用 EasyOCR / Tesseract / LaMa Cleaner 等本地開源模型。

不需要網路連線、不需要 API Key，完全離線運行。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig


class LocalNativeProvider(BaseProvider):
    """
    完全地端免費方案。

    能力：
    - OCR (EasyOCR / Tesseract)
    - IMAGE_INPAINTING (LaMa Cleaner / OpenCV)
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="local",
                model_name="native",
            )
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        return [
            ProviderCapability.OCR,
            ProviderCapability.IMAGE_INPAINTING,
        ]

    def ocr_detect(self, image: Image.Image, min_confidence: float = 0.25,
                   engine: str = 'easyocr', **kwargs) -> List[Dict[str, Any]]:
        """使用本地 EasyOCR 或 Tesseract 進行文字偵測。"""
        from lib.ocr_opensource import extract_text_opensource
        blocks = extract_text_opensource(
            image, engine=engine, min_confidence=min_confidence
        )
        return blocks if blocks else []

    def image_inpainting(self, image: Image.Image, mask: Image.Image,
                         model_name: str = 'lama', **kwargs) -> Optional[Image.Image]:
        """使用本地 LaMa Cleaner 或 OpenCV 進行圖像修復。"""
        from lib.image_cleaner_lama import clean_image_with_lama
        return clean_image_with_lama(image, mask, model_name=model_name)

    def test_connection(self) -> bool:
        """地端方案永遠可用。"""
        return True
