"""
PDCA 品質迴圈的基礎資料結構與抽象介面。

定義了在多個 Agent 之間傳遞的共用狀態 (SlideState)、
驗證結果 (ValidationResult) 以及所有 Agent 的抽象基底類別 (BaseAgent)。
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 資料結構
# ---------------------------------------------------------------------------

@dataclass
class PipelineStrategy:
    """
    PlannerAgent 制定的全局處理戰略。
    根據使用者選擇的 AI 引擎（Vision, Layout, QA）能力強弱，
    動態決定各階段的執行策略。
    """
    # 決定自校正迴圈的最大重試次數 (安全降級為 3，強大模型可設 10)
    max_loop: int = 10
    
    # Vision 階段：若為強大 LLM，是否啟用更積極的語意推理修復
    vision_advanced_inference: bool = True
    
    # QA 階段：若無 LLM 或是本地小模型，設為 False 僅比對殘影；若有大模型可設 True 啟用版面重疊檢查
    qa_strict_layout_check: bool = False
    
    # 策略決策說明（方便印出給使用者看）
    rationale: str = "使用預設安全硬編碼策略 (Fallback)"

@dataclass
class RawOcrSnapshot:
    """
    OCR 原始快照：忠實記錄 OCR 引擎的第一手輸出，不作任何加工。

    此物件在 PlannerAgent 執行 OCR 後立即建立，整個 PDCA 迴圈期間
    僅供讀取，絕不修改。作為後續各驗證階段的比對基準。

    Attributes:
        blocks:      OCR 引擎回傳的原始區塊列表（每個 dict 完整保留引擎欄位）
        block_count: 原始區塊總數（便於快速存取，避免重複 len()）
        engine:      使用的 OCR 引擎名稱（例如 'easyocr'）
    """
    blocks: List[Dict[str, Any]] = field(default_factory=list)
    block_count: int = 0
    engine: str = 'easyocr'


@dataclass
class LayoutPlan:
    """
    Planner Agent 的排版計畫：
    記錄從原始 PDF 擷取的文字區塊資訊，以及建議的字體大小。
    """
    text_blocks: List[Dict[str, Any]] = field(default_factory=list)
    # 每個 block 建議的字體大小 (Pt)，index 對應 text_blocks
    suggested_font_sizes: List[float] = field(default_factory=list)
    # 投影片尺寸 (width_pt, height_pt)
    page_size: Tuple[float, float] = (720.0, 540.0)


@dataclass
class ValidationResult:
    """
    Validator Agent 的驗證結果。

    Attributes:
        passed:              是否通過驗收（True = 品質合格）
        residual_score:      背景殘影分數（0.0 = 無殘影，1.0 = 嚴重殘影）
        layout_score:        版面符合度分數（0.0 = 完全符合，1.0 = 嚴重偏差）
        text_quality_score:  文字品質分數（0.0 = 文字完整通順，1.0 = 嚴重碎片/雜訊）
                             此分數為資訊性指標，不觸發 retry。
        issues:              問題描述清單
        retry_hints:         給 Executor 的修正提示（例如 expand_pixels 建議值）
    """
    passed: bool = False
    residual_score: float = 0.0
    layout_score: float = 0.0
    text_quality_score: float = 0.0
    issues: List[str] = field(default_factory=list)
    retry_hints: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SlideState:
    """
    PDCA Loop 中單一投影片頁的完整狀態容器。

    在 Planner -> Executor -> Validator 之間傳遞，
    每次迴圈都會更新此物件的欄位。
    """
    # 原始頁面影像（從 PDF 或圖片轉換而來）
    original_image: Optional[Image.Image] = None
    # 投影片尺寸 (width_pt, height_pt)
    page_size: Tuple[float, float] = (720.0, 540.0)
    # 頁碼（1-indexed，方便日誌辨識）
    page_index: int = 0

    # Planner 產出的原始 OCR 快照（不可變，僅供讀取）
    raw_ocr_snapshot: Optional[RawOcrSnapshot] = None

    # Planner 產出的排版計畫
    layout_plan: Optional[LayoutPlan] = None

    # Executor 產出：去除文字後的背景影像
    background_image: Optional[Any] = None  # PIL.Image or BytesIO
    # Executor 產出：將寫入 PPTX 的文字區塊（含精確字體大小）
    text_blocks: List[Dict[str, Any]] = field(default_factory=list)

    # Validator 最近一次的驗證結果
    validation_result: Optional[ValidationResult] = None

    # 目前已執行的迴圈次數（從 0 開始計）
    loop_count: int = 0

    # 當前動態調整的遮罩擴展像素數（可隨迴圈由 Validator 的 retry_hints 調整）
    current_expand_pixels: int = 5


# ---------------------------------------------------------------------------
# 抽象基底類別
# ---------------------------------------------------------------------------

class BaseAgent(ABC):
    """所有 PDCA Agent 的抽象基底類別。"""

    def __init__(self, name: str):
        self.name = name
        self.logger = logging.getLogger(f"agents.{name}")

    @abstractmethod
    def run(self, state: SlideState) -> SlideState:
        """
        執行 Agent 的主要邏輯，接收並回傳更新後的 SlideState。
        子類別必須實作此方法。
        """
        ...

    def log(self, msg: str, level: str = "info") -> None:
        """統一格式的日誌輸出。"""
        prefix = f"[{self.name}]"
        getattr(self.logger, level)(f"{prefix} {msg}")
        print(f"  {prefix} {msg}")
        if _log_callback:
            try:
                _log_callback(f"{prefix} {msg}", level)
            except Exception:
                pass


_log_callback = None

def set_log_callback(cb):
    """設定全域日誌回呼，供 GUI 重導向使用。"""
    global _log_callback
    _log_callback = cb
