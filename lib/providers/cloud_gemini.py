import base64
import io
import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.providers.base import BaseProvider, ProviderCapability, ProviderConfig

logger = logging.getLogger(__name__)


class GeminiProvider(BaseProvider):
    """
    Google Gemini 雲端 API Provider (零依賴原生 REST API 實作)。

    能力：TEXT_INFERENCE, VISION_ANALYSIS
    支援 Gemini 2.0 Flash, Gemini 1.5 Flash, Gemini 1.5 Pro 等模型。
    """

    def __init__(self, config: ProviderConfig = None):
        if config is None:
            config = ProviderConfig(
                provider_type="gemini",
                model_name="gemini-2.0-flash",
            )
        super().__init__(config)

    @property
    def capabilities(self) -> List[ProviderCapability]:
        return [
            ProviderCapability.TEXT_INFERENCE,
            ProviderCapability.VISION_ANALYSIS,
        ]

    def _normalize_model_name(self, model: str) -> str:
        model = (model or "gemini-2.0-flash").strip()
        if model.startswith("models/"):
            model = model.replace("models/", "")
        
        # 修正無效或舊版別名，連線至官方可用之最新模型
        alias_map = {
            "gemini-1.5-pro": "gemini-pro-latest",
            "gemini-1.5-flash": "gemini-flash-latest",
            "gemini-1.5-pro-latest": "gemini-pro-latest",
            "gemini-1.5-flash-latest": "gemini-flash-latest",
        }
        return alias_map.get(model, model)

    def _call_api_with_retry(self, url: str, payload: dict, max_retries: int = 2) -> Optional[dict]:
        """帶有 HTTP 429 限速等待重試的 HTTP POST 請求。"""
        req_data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}

        for attempt in range(max_retries + 1):
            try:
                req = urllib.request.Request(url, data=req_data, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                err_body = ""
                try:
                    err_body = e.read().decode("utf-8")
                except Exception:
                    pass

                if e.code == 429 and attempt < max_retries:
                    self.log(f"⚠️ 觸發 Google 免費 API 限速 (429 Rate Limit)，等待 5 秒後進行第 {attempt + 1} 次重試...", level="warning")
                    time.sleep(5)
                    continue
                else:
                    raise Exception(f"HTTP {e.code}: {err_body if err_body else str(e)}")
            except Exception as e:
                if attempt < max_retries:
                    time.sleep(2)
                    continue
                raise e
        return None

    def _get_api_key(self) -> str:
        """取得並清理 API Key 字串 (自動移除換行、空白與引號)。"""
        raw_key = self.config.api_key or ""
        return raw_key.strip().strip('"').strip("'")

    def text_inference(self, prompt: str, **kwargs) -> Optional[str]:
        """透過 Google Gemini REST API 進行純文字推論。"""
        api_key = self._get_api_key()
        if not api_key:
            self.log("缺少 Gemini API Key", level="error")
            return None

        model = self._normalize_model_name(self.config.model_name)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt}
                    ]
                }
            ]
        }

        try:
            result = self._call_api_with_retry(url, payload)
            if result:
                candidates = result.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        return parts[0]["text"]
            return None
        except Exception as e:
            self.log(f"Gemini API 文字推論失敗 ({model}): {e}", level="error")
            return None

    def vision_analysis(self, image: Image.Image, prompt: str, **kwargs) -> Optional[str]:
        """透過 Google Gemini REST API 進行視覺與圖片分析。"""
        api_key = self._get_api_key()
        if not api_key:
            self.log("缺少 Gemini API Key", level="error")
            return None

        model = self._normalize_model_name(self.config.model_name)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

        buffered = io.BytesIO()
        image_format = image.format if image.format else "JPEG"
        mime_type = f"image/{image_format.lower()}"
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"

        image.save(buffered, format=image_format if image.format else "JPEG")
        img_b64 = base64.b64encode(buffered.getvalue()).decode("utf-8")

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": img_b64
                            }
                        }
                    ]
                }
            ]
        }

        try:
            result = self._call_api_with_retry(url, payload)
            if result:
                candidates = result.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        return parts[0]["text"]
            return None
        except Exception as e:
            self.log(f"Gemini API 視覺推論失敗 ({model}): {e}", level="error")
            return None

    def verify_connection(self) -> tuple[bool, str]:
        api_key = self._get_api_key()
        if not api_key:
            return False, "缺少 Gemini API Key"

        model = self._normalize_model_name(self.config.model_name)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        payload = {"contents": [{"parts": [{"text": "ping"}]}]}

        try:
            result = self._call_api_with_retry(url, payload, max_retries=0)
            if result:
                return True, f"Gemini API ({model}) 驗證成功！"
            return False, "無回應內容"
        except Exception as e:
            err_msg = str(e)
            if "API_KEY_INVALID" in err_msg or "API key not valid" in err_msg:
                return False, "Gemini API Key 無效 (API_KEY_INVALID)，請檢查 Key 是否完整貼上或已過期。"
            if "RESOURCE_EXHAUSTED" in err_msg or "429" in err_msg:
                return False, "觸發免費版 API 頻率限制 (429 Rate Limit)，請稍候 15 秒再測試。"
            if "not found" in err_msg:
                return False, f"模型名稱無效 ({model})，請切換為 gemini-2.0-flash。"
            return False, f"Gemini API 驗證失敗: {err_msg}"
