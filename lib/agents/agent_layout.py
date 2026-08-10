"""
Sonnet Agent (Decomposer & Builder Executor)：PDF 内容拆解與 PPTX 重建組裝。

職責：
1. 根據 Flash 提供的文字座標，建立遮罩並呼叫 LaMa 深度學習模型擦除背景文字。
2. 將 Flash 分析出的文字、顏色與邊界精確填入 PPTX 文字區塊。
3. 處理 Validator retry_hints（expand_pixels 放大、font_scale 縮放）。

對應原本的 ImageExecutorAgent + LayoutExecutorAgent 的合併升級版。
"""

from __future__ import annotations

import io
import re
import logging
from typing import Any, Dict, List, Tuple

from PIL import Image

from lib.agents.base import BaseAgent, SlideState
from lib.providers.base import BaseProvider, ProviderCapability
from lib.providers.registry import get_registry
from lib.image_cleaner_lama import create_text_mask_from_ocr
from lib import config

logger = logging.getLogger(__name__)


class LayoutAgent(BaseAgent):
    """
    Layout Agent：PDF 内容拆解器與 PPTX 建造者。

    主要流程：
    Phase A (影像拆解)：
      1. 取得文字區塊座標（優先使用 raw_ocr_snapshot）。
      2. 套用 expand_pixels 建立遮罩。
      3. 呼叫 Provider 或本地 LaMa 進行圖像修復。
      4. 將清理後的影像存入 state.background_image。

    Phase B (文字組裝)：
      1. 讀取 layout_plan 的文字區塊與建議字體。
      2. 套用 font_scale 修正係數。
      3. 合併同行文字、清理內容。
      4. 寫入 state.text_blocks。
    """

    def __init__(self, provider: BaseProvider = None,
                 lama_model: str = 'lama'):
        super().__init__("Layout")
        self.provider = provider or get_registry().get('layout')
        self.lama_model = lama_model

    def run(self, state: SlideState) -> SlideState:
        loop_tag = f"[迴圈 {state.loop_count + 1}]"

        # Phase A：影像拆解（擦除背景文字）
        self.log(f"第 {state.page_index} 頁 {loop_tag} -- Phase A: 影像拆解")
        state = self._phase_image_cleanup(state)

        # Phase B：文字組裝（填入 PPTX 文字框）
        self.log(f"第 {state.page_index} 頁 {loop_tag} -- Phase B: 文字組裝")
        state = self._phase_layout_assembly(state)

        return state

    # ------------------------------------------------------------------
    # Phase A：影像拆解
    # ------------------------------------------------------------------

    def _phase_image_cleanup(self, state: SlideState) -> SlideState:
        """擦除背景文字，產出乾淨的背景影像。"""

        # 套用 Validator / Opus 每一輪的修正建議
        hints = (
            state.validation_result.retry_hints
            if state.validation_result else {}
        )
        if 'expand_pixels' in hints:
            suggested_expand = int(hints['expand_pixels'])
            state.current_expand_pixels = max(state.current_expand_pixels, suggested_expand)

        # 隨著迴圈次數增加，主動進行動態擴張補強 (嚴格限制上限 15px，防止過度擴張毀壞背景圖片與白色卡片外框)
        loop_bonus = min(state.loop_count * 2, 4)
        active_expand = min(state.current_expand_pixels + loop_bonus, 15)

        # 取得用於建立遮罩的文字區塊
        text_blocks = self._get_mask_blocks(state)
        if not text_blocks:
            self.log("無文字區塊可建立遮罩，跳過清理", level="warning")
            return state

        if state.original_image is None:
            self.log("原始影像為 None，無法清理", level="error")
            return state

        pil_image = state.original_image.convert('RGB')

        # 建立遮罩
        self.log(
            f"建立遮罩（動態擴張 active_expand={active_expand}px [基礎:{state.current_expand_pixels}+迴圈加成:{loop_bonus}]，"
            f"共 {len(text_blocks)} 個區塊）"
        )
        mask = create_text_mask_from_ocr(
            pil_image, text_blocks,
            expand_pixels=active_expand,
        )

        # 嘗試使用 Provider 的 image_inpainting 能力
        cleaned = None
        if self.provider.supports(ProviderCapability.IMAGE_INPAINTING):
            try:
                cleaned = self.provider.image_inpainting(
                    pil_image, mask, model_name=self.lama_model
                )
            except Exception as e:
                self.log(f"Provider inpainting 失敗，嘗試備援: {e}", level="warning")

        # 備援：直接呼叫本地 LaMa
        if cleaned is None:
            from lib.image_cleaner_lama import clean_image_with_lama
            self.log(f"執行本地 LaMa Cleaner（模型: {self.lama_model}）...")
            cleaned = clean_image_with_lama(pil_image, mask, model_name=self.lama_model)

        if cleaned is None:
            self.log("影像清理失敗，背景保持不變", level="warning")
            return state

        bg_stream = io.BytesIO()
        cleaned.save(bg_stream, format='PNG')
        bg_stream.seek(0)
        state.background_image = bg_stream
        self.log("影像清理完成")
        return state

    # ------------------------------------------------------------------
    # Phase B：文字組裝
    # ------------------------------------------------------------------

    def _phase_layout_assembly(self, state: SlideState) -> SlideState:
        """根據排版計畫產出精確字體大小與語系隔離的文字區塊列表。"""

        if state.layout_plan is None or not state.layout_plan.text_blocks:
            self.log("layout_plan 為空，略過排版", level="warning")
            return state

        hints = (
            state.validation_result.retry_hints
            if state.validation_result else {}
        )
        font_scale: float = float(hints.get('font_scale', 1.0))

        blocks = state.layout_plan.text_blocks
        sizes = state.layout_plan.suggested_font_sizes

        # 語意與語言感知的中英文獨立合併
        annotated = list(zip(blocks, sizes))
        merged = self._merge_blocks(annotated)

        result_blocks: List[Dict[str, Any]] = []
        for block, size in merged:
            final_size = round(size * font_scale, 1)
            final_size = max(8.0, min(120.0, final_size))

            clean_text = self._clean_text(block.get('text', ''))
            if not clean_text.strip():
                continue

            out_block = {
                **block,
                'text': clean_text,
                'font_size_pt': final_size,
            }
            result_blocks.append(out_block)

        state.text_blocks = result_blocks
        self.log(f"Phase B 文字組裝完成 -- 共裝配 {len(result_blocks)} 個高品質文字區塊")
        self.log(
            f"排版處理完成 -- 從 {len(blocks)} 個區塊中英文語系隔離合併為 "
            f"{len(result_blocks)} 個獨立段落，font_scale={font_scale:.2f}"
        )
        return state

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_lang(text: str) -> str:
        """判斷文字的主要語系 (ZH = 中文/CJK, EN = 英文/拉丁, NUM = 數字符號)。"""
        if not text:
            return "NUM"
        zh_chars = re.findall(r'[\u4e00-\u9fff]', text)
        en_chars = re.findall(r'[a-zA-Z]', text)
        if len(zh_chars) > 0:
            return "ZH"
        if len(en_chars) > 0:
            return "EN"
        return "NUM"

    def _get_mask_blocks(self, state: SlideState) -> List[Dict[str, Any]]:
        """優先使用 raw_ocr_snapshot 的完整遮罩區塊。"""
        if state.raw_ocr_snapshot and state.raw_ocr_snapshot.blocks:
            return state.raw_ocr_snapshot.blocks
        if state.layout_plan and state.layout_plan.text_blocks:
            return state.layout_plan.text_blocks
        return state.text_blocks or []

    def _merge_blocks(
        self, annotated: List[Tuple[Dict[str, Any], float]],
        y_thresh: float = 30.0,
        x_thresh: float = 80.0,
    ) -> List[Tuple[Dict[str, Any], float]]:
        """
        中英文語系隔離之同行相鄰文字區塊合併。
        絕對不把中文標題與英文說明強行混在同一句！
        """

        if not annotated:
            return []

        def center_y(block: Dict[str, Any]) -> float:
            ymin, _, ymax, _ = block.get('box_2d', [0, 0, 0, 0])
            return (ymin + ymax) / 2.0

        sorted_items = sorted(
            annotated,
            key=lambda item: (center_y(item[0]), item[0].get('box_2d', [0, 0, 0, 0])[1])
        )

        merged: List = []
        for block, size in sorted_items:
            curr_text = block.get('text', '')
            curr_lang = self._detect_lang(curr_text)

            if not merged:
                merged.append(([block], [size], curr_lang))
                continue

            last_group_blocks, last_group_sizes, last_lang = merged[-1]
            last_block = last_group_blocks[-1]

            last_cy = center_y(last_block)
            curr_cy = center_y(block)

            _, _, _, last_xmax = last_block.get('box_2d', [0, 0, 0, 0])
            _, curr_xmin, _, _ = block.get('box_2d', [0, 0, 0, 0])

            same_row = abs(curr_cy - last_cy) < y_thresh
            close_enough = (curr_xmin - last_xmax) < x_thresh

            # 核心規則：唯有同在一行、距離相近、且語系一致 (如皆為中文，或皆為英文) 才允許合併！
            same_language = (last_lang == curr_lang) or (last_lang == "NUM") or (curr_lang == "NUM")

            if same_row and close_enough and same_language:
                last_group_blocks.append(block)
                last_group_sizes.append(size)
                if last_lang == "NUM":
                    merged[-1] = (last_group_blocks, last_group_sizes, curr_lang)
            else:
                merged.append(([block], [size], curr_lang))

        result: List[Tuple[Dict[str, Any], float]] = []
        for group_blocks, group_sizes, _ in merged:
            if len(group_blocks) == 1:
                result.append((group_blocks[0], group_sizes[0]))
                continue

            texts = [b.get('text', '') for b in group_blocks]
            merged_text = self._smart_join(texts)

            all_boxes = [b.get('box_2d', [0, 0, 0, 0]) for b in group_blocks]
            ymin = min(b[0] for b in all_boxes)
            xmin = min(b[1] for b in all_boxes)
            ymax = max(b[2] for b in all_boxes)
            xmax = max(b[3] for b in all_boxes)

            max_size = max(group_sizes)

            merged_block = {
                **group_blocks[0],
                'text': merged_text,
                'box_2d': [ymin, xmin, ymax, xmax],
            }
            result.append((merged_block, max_size))

        return result

    def _smart_join(self, texts: List[str]) -> str:
        """智慧合併文字片段（中文不加空格，英文加空格）。"""
        if not texts:
            return ""

        result = texts[0]
        for i in range(1, len(texts)):
            prev_char = result[-1] if result else ''
            next_char = texts[i][0] if texts[i] else ''

            is_prev_cjk = '\u4e00' <= prev_char <= '\u9fff' if prev_char else False
            is_next_cjk = '\u4e00' <= next_char <= '\u9fff' if next_char else False

            if is_prev_cjk or is_next_cjk:
                result += texts[i]
            else:
                result += ' ' + texts[i]

        return result

    @staticmethod
    def _clean_text(text: str) -> str:
        """清理文字內容（去除多餘換行、空白標準化）。"""
        if not text:
            return ""
        text = re.sub(r'\n+', ' ', text)
        text = re.sub(r'\s{2,}', ' ', text)
        return text.strip()
