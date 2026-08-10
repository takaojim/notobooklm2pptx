"""
Executor Agent（影像處理）：對原始頁面影像進行去文字清理，產出乾淨背景圖。

職責：
1. 從 SlideState.layout_plan 取得文字區塊座標（遮罩來源）。
2. 根據 SlideState.current_expand_pixels（可由 Validator retry_hints 調整）建立遮罩。
3. 呼叫 Lama Cleaner 進行 Inpainting，產出去除文字的背景影像。
4. 將結果存入 SlideState.background_image (BytesIO)。

若 Validator 在上一輪回傳 retry_hints['expand_pixels']，本 Agent 會採用該值，
實現「根據反饋放大遮罩以消除殘影」的修正邏輯。
"""

from __future__ import annotations

import io
from typing import Any, Dict, List

from PIL import Image

from lib.agents.base import BaseAgent, SlideState
from lib.image_cleaner_lama import (
    clean_image_with_lama,
    create_text_mask_from_ocr,
)


class ImageExecutorAgent(BaseAgent):
    """
    Executor Agent（影像處理子任務）。

    主要流程：
      1. 取得文字區塊（優先使用 layout_plan，fallback 到 state.text_blocks）。
      2. 套用 current_expand_pixels 建立遮罩。
      3. 使用 Lama Cleaner 修復影像。
      4. 將清理後的影像以 BytesIO 儲存到 state.background_image。
    """

    def __init__(self, model_name: str = 'lama'):
        super().__init__("ImageExecutor")
        self.model_name = model_name

    def run(self, state: SlideState) -> SlideState:
        loop_tag = f"[迴圈 {state.loop_count + 1}]"
        self.log(f"第 {state.page_index} 頁 {loop_tag} — 開始影像清理")

        # 套用 Validator 上一輪的修正建議
        hints = (
            state.validation_result.retry_hints
            if state.validation_result else {}
        )
        if 'expand_pixels' in hints:
            new_expand = int(hints['expand_pixels'])
            if new_expand != state.current_expand_pixels:
                self.log(
                    f"採用 Validator 建議：expand_pixels "
                    f"{state.current_expand_pixels} -> {new_expand}"
                )
                state.current_expand_pixels = new_expand

        # 取得用於建立遮罩的文字區塊
        text_blocks = self._get_text_blocks(state)
        if not text_blocks:
            self.log("無文字區塊可建立遮罩，跳過清理", level="warning")
            return state

        if state.original_image is None:
            self.log("原始影像為 None，無法清理", level="error")
            return state

        pil_image = state.original_image.convert('RGB')

        # 建立遮罩
        self.log(
            f"建立遮罩（expand_pixels={state.current_expand_pixels}，"
            f"共 {len(text_blocks)} 個區塊）"
        )
        mask = create_text_mask_from_ocr(
            pil_image,
            text_blocks,
            expand_pixels=state.current_expand_pixels,
        )

        # Lama Inpainting
        self.log(f"執行 Lama Cleaner（模型: {self.model_name}）...")
        cleaned = clean_image_with_lama(pil_image, mask, model_name=self.model_name)

        if cleaned is None:
            self.log("Lama Cleaner 失敗，背景保持不變", level="warning")
            return state

        # 轉換為 BytesIO 以符合現有 pptx_generator 介面
        bg_stream = io.BytesIO()
        cleaned.save(bg_stream, format='PNG')
        bg_stream.seek(0)
        state.background_image = bg_stream

        self.log("影像清理完成")
        return state

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------

    def _get_text_blocks(self, state: SlideState) -> List[Dict[str, Any]]:
        """優先使用包含全圖文字的 raw_ocr_snapshot；若無則備援 layout_plan。"""
        if state.raw_ocr_snapshot and state.raw_ocr_snapshot.blocks:
            return state.raw_ocr_snapshot.blocks
        if state.layout_plan and state.layout_plan.text_blocks:
            return state.layout_plan.text_blocks
        if state.text_blocks:
            return state.text_blocks
        return []
