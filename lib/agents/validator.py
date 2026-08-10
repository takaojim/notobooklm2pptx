"""
Validator Agent：對本輪 Executor 的產出進行品質驗證，
決定是否通過驗收，或回傳修正提示 (retry_hints) 要求重試。

評估三個維度：

1. 背景殘影分數 (residual_score, 0~1)
   - 比較清理後背景與原圖在文字遮罩區域的差異。
   - 若差異過小（清理前後幾乎一樣）代表 Lama 沒有有效填補，殘影嚴重。
   - 邏輯：殘影 = 清理後影像在遮罩區域的「高對比像素比例」
     （仍有許多深色邊緣像素 → 文字殘留）。

2. 版面符合度分數 (layout_score, 0~1)
   - 計算所有文字區塊中，字體大小超出框高（溢出比例）的平均值。
   - 溢出越多代表文字過大，版面越差。

3. 文字品質分數 (text_quality_score, 0~1) [資訊性指標，不觸發 retry]
   - 綜合評估文字區塊的「碎片化程度」與「異常內容」：
     a. 異常短片段率：合併後仍有 1~2 字的孤立碎塊比例
     b. 雜訊偵測率：含連續特殊符號或非語言字元的區塊比例
     c. 過度斷行率：單一文字框內含多餘換行的比例
     d. 低合併率懲罰：合併效率過低（碎塊幾乎沒有被縮減）時給予懲罰
   - 越高代表品質越差，但此分數僅供使用者參考，不觸發 retry。

若殘影或版面分數超過閾值，則回傳修正提示：
- 殘影嚴重 → 建議放大 expand_pixels（最多 +5 per loop）
- 字體溢出 → 建議縮小 font_scale（每次 * 0.90）
"""

from __future__ import annotations

import logging
from typing import List, Dict, Any

import numpy as np
from PIL import Image

from lib.agents.base import BaseAgent, SlideState, ValidationResult
from lib.image_cleaner_lama import create_text_mask_from_ocr
from lib import config

logger = logging.getLogger(__name__)

# 驗收閾值（可調整）
RESIDUAL_SCORE_THRESHOLD = 0.25   # 殘留邊緣比例超過 25% → 不合格
LAYOUT_SCORE_THRESHOLD = 0.15     # 字體溢出比例超過此值 → 不合格
MAX_EXPAND_PIXELS = 30            # expand_pixels 上限，避免遮罩過大
MIN_FONT_SCALE = 0.60             # font_scale 下限，避免字體縮到看不清

# 文字品質閾值（資訊性，不觸發 retry）
TEXT_QUALITY_THRESHOLD = 0.30     # 文字品質分數超過此值時，日誌中警告使用者


class ValidatorAgent(BaseAgent):
    """
    Validator Agent：驗證背景影像品質與文字版面，並輸出是否通過與修正建議。
    """

    def __init__(self,
                 residual_threshold: float = RESIDUAL_SCORE_THRESHOLD,
                 layout_threshold: float = LAYOUT_SCORE_THRESHOLD):
        super().__init__("Validator")
        self.residual_threshold = residual_threshold
        self.layout_threshold = layout_threshold

    def run(self, state: SlideState) -> SlideState:
        loop_tag = f"[迴圈 {state.loop_count + 1}]"
        self.log(f"第 {state.page_index} 頁 {loop_tag} — 開始驗證")

        issues: List[str] = []
        retry_hints: Dict[str, Any] = {}

        # --- 1. 殘影評估 ---
        residual_score = self._evaluate_residual(state)
        self.log(f"殘影分數: {residual_score:.3f} (閾值: {self.residual_threshold})")

        if residual_score > self.residual_threshold:
            issues.append(
                f"背景殘影過多（score={residual_score:.3f} > {self.residual_threshold}）"
            )
            # 建議放大遮罩
            new_expand = min(
                state.current_expand_pixels + 5,
                MAX_EXPAND_PIXELS
            )
            retry_hints['expand_pixels'] = new_expand
            self.log(
                f"建議放大遮罩：expand_pixels {state.current_expand_pixels} -> {new_expand}"
            )

        # --- 2. 版面評估 ---
        layout_score = self._evaluate_layout(state)
        self.log(f"版面分數: {layout_score:.3f} (閾值: {self.layout_threshold})")

        if layout_score > self.layout_threshold:
            issues.append(
                f"文字版面溢出（score={layout_score:.3f} > {self.layout_threshold}）"
            )
            # 建議縮小字體
            prev_scale = float(
                state.validation_result.retry_hints.get('font_scale', 1.0)
                if state.validation_result else 1.0
            )
            new_scale = max(prev_scale * 0.90, MIN_FONT_SCALE)
            retry_hints['font_scale'] = round(new_scale, 3)
            self.log(
                f"建議縮小字體：font_scale {prev_scale:.3f} -> {new_scale:.3f}"
            )

        # --- 3. 文字品質評估（資訊性，不觸發 retry）---
        text_quality_score = self._evaluate_text_quality(state)
        self.log(
            f"文字品質分數: {text_quality_score:.3f} "
            f"(參考閾值: {TEXT_QUALITY_THRESHOLD}，不觸發重試)"
        )
        if text_quality_score > TEXT_QUALITY_THRESHOLD:
            self.log(
                f"文字品質偏低（score={text_quality_score:.3f}），建議人工檢查合併結果",
                level="warning"
            )

        passed = len(issues) == 0

        result = ValidationResult(
            passed=passed,
            residual_score=residual_score,
            layout_score=layout_score,
            text_quality_score=text_quality_score,
            issues=issues,
            retry_hints=retry_hints,
        )
        state.validation_result = result

        if passed:
            self.log("驗證通過")
        else:
            self.log(f"驗證不通過 — 問題: {'; '.join(issues)}", level="warning")

        return state

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------

    def _evaluate_residual(self, state: SlideState) -> float:
        """
        評估背景影像的殘影分數。

        方法：
        1. 取得清理後的背景影像 (state.background_image) 與原始影像 (state.original_image)。
        2. 計算遮罩區域內清理後的 Canny 邊緣數 vs. 清理前的 Canny 邊緣數。
        3. 比值 = bg_edges / orig_edges。比值越高代表殘留邊緣越多（殘影嚴重）。
        """
        if state.background_image is None or state.original_image is None:
            return 0.0

        try:
            import cv2

            # 讀取清理後的背景影像
            bg_img = state.background_image
            if hasattr(bg_img, 'read'):
                bg_img.seek(0)
                pil_bg = Image.open(bg_img).convert('RGB')
                bg_img.seek(0)
            elif isinstance(bg_img, Image.Image):
                pil_bg = bg_img.convert('RGB')
            else:
                return 0.0

            # 讀取原始影像
            pil_orig = state.original_image.convert('RGB')

            # 取得文字遮罩區域（優先使用 raw_ocr_snapshot）
            text_blocks = self._get_text_blocks(state)
            if not text_blocks:
                return 0.0

            mask = create_text_mask_from_ocr(pil_bg, text_blocks, expand_pixels=0)
            mask_np = np.array(mask)

            if mask_np.sum() == 0:
                return 0.0

            mask_area = mask_np > 0

            # 計算原始影像的 Canny 邊緣
            orig_gray = cv2.cvtColor(np.array(pil_orig), cv2.COLOR_RGB2GRAY)
            orig_edges = cv2.Canny(orig_gray, threshold1=50, threshold2=150)
            orig_edge_pixels = float(orig_edges[mask_area].sum() / 255.0)

            # 若原始影像在遮罩區內幾乎沒有邊緣，代表可能本身就是純色背景，無殘影問題
            if orig_edge_pixels < 10.0:
                return 0.0

            # 計算清理後背景影像的 Canny 邊緣
            bg_gray = cv2.cvtColor(np.array(pil_bg), cv2.COLOR_RGB2GRAY)
            bg_edges = cv2.Canny(bg_gray, threshold1=50, threshold2=150)
            bg_edge_pixels = float(bg_edges[mask_area].sum() / 255.0)

            # 殘影分數 = 清理後殘留邊緣比例
            score = bg_edge_pixels / orig_edge_pixels

            # --- 二次 OCR 殘留文字檢測（捕捉遮罩漏蓋或未擦乾淨的背景文字）---
            bg_residual_count = 0
            try:
                from lib.ocr_opensource import extract_text_opensource
                bg_residual_blocks = extract_text_opensource(
                    pil_bg, engine='easyocr', min_confidence=0.15
                )
                bg_residual_count = len(bg_residual_blocks) if bg_residual_blocks else 0
            except Exception as e:
                self.log(f"二次 OCR 檢測警示: {e}", level="warning")

            if bg_residual_count > 0:
                residual_sample = [b.get('text', '') for b in bg_residual_blocks[:3]]
                self.log(
                    f"二次 OCR 警報 — 背景仍讀出 {bg_residual_count} 個文字區塊: {residual_sample}",
                    level="warning"
                )
                # 若二次 OCR 還能讀出文字，殘影分數強制提升至至少 0.85
                score = max(score, 0.85)

            self.log(
                f"殘影細項 — 原始邊緣:{orig_edge_pixels:.0f}, "
                f"殘留邊緣:{bg_edge_pixels:.0f}, 二次殘留字數:{bg_residual_count}, 綜合分數:{score:.3f}"
            )
            return min(score, 1.0)

        except Exception as e:
            self.log(f"殘影評估失敗: {e}", level="warning")
            return 0.0

    def _evaluate_layout(self, state: SlideState) -> float:
        """
        評估文字版面符合度分數。

        方法：
        計算各文字區塊中，字體大小（Pt）超過框高（Pt）的比例之平均。
        比例 = max(0, (font_size - box_height_pt) / box_height_pt)
        """
        if not state.text_blocks:
            return 0.0

        slide_w_in, slide_h_in = config.get_slide_dimensions(*state.page_size)
        slide_h_pt = slide_h_in * 72.0

        overflow_ratios = []
        for block in state.text_blocks:
            ymin, _, ymax, _ = block.get('box_2d', [0, 0, 0, 0])
            box_height_pt = ((ymax - ymin) / 1000.0) * slide_h_pt
            if box_height_pt <= 0:
                continue

            font_size = float(block.get('font_size_pt', 12.0))
            overflow = max(0.0, (font_size - box_height_pt) / box_height_pt)
            overflow_ratios.append(overflow)

        if not overflow_ratios:
            return 0.0

        return min(float(sum(overflow_ratios) / len(overflow_ratios)), 1.0)

    def _evaluate_text_quality(self, state: SlideState) -> float:
        """
        評估合併後文字區塊的品質分數（規則式，純本地執行）。

        評分項目（各項 0~1，最終取加權平均）：
        a. 異常短片段率：合併後文字長度 <= 2 字元的區塊佔比
        b. 雜訊偵測率：含三個以上連續特殊符號的區塊佔比
        c. 過度斷行率：文字框內含 \n 的區塊佔比
        d. 低合併率懲罰：(最終區塊數 / 原始碎塊數) 若 > 0.80 給予懲罰，
           代表合併幾乎沒有作用，文字仍高度碎片化。

        回傳值越高 = 品質越差（0.0 = 完美，1.0 = 極差）。
        """
        import re as _re

        merged_blocks = state.text_blocks

        # 優先使用 raw_ocr_snapshot 忠實呈現的原始區塊數
        if state.raw_ocr_snapshot and state.raw_ocr_snapshot.block_count > 0:
            orig_count = state.raw_ocr_snapshot.block_count
            snapshot_source = "OCR快照"
        elif state.layout_plan and state.layout_plan.text_blocks:
            orig_count = len(state.layout_plan.text_blocks)
            snapshot_source = "LayoutPlan"
        else:
            orig_count = 0
            snapshot_source = "無基準"

        if not merged_blocks:
            return 0.0

        total = len(merged_blocks)

        # a. 異常短片段率
        short_count = sum(
            1 for b in merged_blocks
            if len(b.get('text', '').strip()) <= 2
        )
        short_ratio = short_count / total

        # b. 雜訊偵測率（含 3 個以上連續特殊符號）
        noise_pattern = _re.compile(r'[!@#$%^&*()_+=\[\]{};:\'",.<>?/\\|`~]{3,}')
        noise_count = sum(
            1 for b in merged_blocks
            if noise_pattern.search(b.get('text', ''))
        )
        noise_ratio = noise_count / total

        # c. 過度斷行率（文字框內含換行字元）
        newline_count = sum(
            1 for b in merged_blocks
            if '\n' in b.get('text', '')
        )
        newline_ratio = newline_count / total

        # d. 低合併率懲罰
        if orig_count > 0:
            merge_efficiency = len(merged_blocks) / orig_count
            # 若合併後數量仍超過原始的 80%，代表碎片化嚴重
            low_merge_penalty = max(0.0, merge_efficiency - 0.80) / 0.20
        else:
            low_merge_penalty = 0.0

        # 加權平均（短片段與低合併率較重要）
        score = (
            short_ratio     * 0.35 +
            noise_ratio     * 0.20 +
            newline_ratio   * 0.15 +
            low_merge_penalty * 0.30
        )

        self.log(
            f"文字品質細項 (基準:{snapshot_source}) — 短片段={short_ratio:.2f} 雜訊={noise_ratio:.2f} "
            f"斷行={newline_ratio:.2f} 低合併={low_merge_penalty:.2f}"
        )
        return min(score, 1.0)

    def _get_text_blocks(self, state: SlideState):
        if state.raw_ocr_snapshot and state.raw_ocr_snapshot.blocks:
            return state.raw_ocr_snapshot.blocks
        if state.layout_plan and state.layout_plan.text_blocks:
            return state.layout_plan.text_blocks
        return state.text_blocks or []
