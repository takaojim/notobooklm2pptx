"""
Executor Agent（排版處理）：根據 Planner 的排版計畫，
產出精確字體大小的文字區塊列表，供 pptx_generator 使用。

職責：
1. 從 layout_plan 取得文字區塊與建議字體大小。
2. 若 Validator 的 retry_hints 包含字體大小修正係數 (font_scale)，套用之。
3. 對每個區塊執行「文字內容清理」（去除多餘換行、全角半角標準化）。
4. 將最終文字區塊列表寫入 SlideState.text_blocks。

注意：此 Agent 不產生 PPTX 檔案，只負責準備寫入 PPTX 所需的資料結構。
      實際組裝 PPTX 仍由主流程呼叫 pptx_generator.create_pptx() 完成。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from lib.agents.base import BaseAgent, SlideState


class LayoutExecutorAgent(BaseAgent):
    """
    Executor Agent（排版處理子任務）。

    主要流程：
      1. 讀取 state.layout_plan.text_blocks 與 suggested_font_sizes。
      2. 套用 retry_hints 中的 font_scale 修正係數（預設 1.0）。
      3. 清理文字內容（合併不必要的換行）。
      4. 寫入 state.text_blocks，讓後續 PPTX 組裝使用精確的字體大小。
    """

    def __init__(self):
        super().__init__("LayoutExecutor")

    def run(self, state: SlideState) -> SlideState:
        loop_tag = f"[迴圈 {state.loop_count + 1}]"
        self.log(f"第 {state.page_index} 頁 {loop_tag} — 開始排版處理")

        if state.layout_plan is None or not state.layout_plan.text_blocks:
            self.log("layout_plan 為空，略過排版", level="warning")
            return state

        # 取得 Validator 的字體縮放建議（預設 1.0 = 不調整）
        hints = (
            state.validation_result.retry_hints
            if state.validation_result else {}
        )
        font_scale: float = float(hints.get('font_scale', 1.0))
        if abs(font_scale - 1.0) > 0.01:
            self.log(f"採用 Validator 建議：font_scale = {font_scale:.2f}")

        plan = state.layout_plan

        # 先將每個原始區塊連同其建議字體大小組合，方便合併時一併處理
        annotated: List[Tuple[Dict[str, Any], float]] = []
        for i, block in enumerate(plan.text_blocks):
            try:
                base_size = plan.suggested_font_sizes[i]
            except IndexError:
                base_size = 12.0
            annotated.append((block, base_size))

        # 同行合併：遮罩繼續使用原始碎塊（ImageExecutor 不受影響）
        # 合併閾值可由 Validator 的 retry_hints 覆蓋（保留擴充彈性）
        merge_x_thresh: int = int(hints.get('merge_x_thresh', 150))
        merge_y_thresh: int = int(hints.get('merge_y_thresh', 30))
        merged_annotated = self._merge_blocks(
            annotated,
            x_thresh=merge_x_thresh,
            y_thresh=merge_y_thresh,
        )

        processed_blocks: List[Dict[str, Any]] = []
        for block, base_size in merged_annotated:
            final_size = max(8.0, min(120.0, base_size * font_scale))

            raw_text = block.get('text', '')
            cleaned_text = self._clean_text(raw_text)

            new_block: Dict[str, Any] = {
                **block,
                'text': cleaned_text,
                'font_size_pt': round(final_size, 1),
            }
            processed_blocks.append(new_block)

        state.text_blocks = processed_blocks
        orig_count = len(plan.text_blocks)
        merged_count = len(processed_blocks)
        self.log(
            f"排版處理完成 — 原始 {orig_count} 個區塊合併為 {merged_count} 個，"
            f"font_scale={font_scale:.2f}"
        )
        return state

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------

    def _merge_blocks(
        self,
        annotated: List[Tuple[Dict[str, Any], float]],
        x_thresh: int = 150,
        y_thresh: int = 30,
    ) -> List[Tuple[Dict[str, Any], float]]:
        """
        將同一行內相鄰的文字區塊合併為單一文字框。

        Args:
            annotated:  (block_dict, font_size) 的串列
            x_thresh:   同行區塊之間 X 軸最大間距（0-1000 座標系，預設 150）
            y_thresh:   判斷是否同行的 Y 軸中心偏差容許值（0-1000 座標系，預設 30）
        Returns:
            合併後的 (block_dict, font_size) 串列
        """
        if not annotated:
            return []

        def center_y(block: Dict[str, Any]) -> float:
            ymin, _, ymax, _ = block.get('box_2d', [0, 0, 0, 0])
            return (ymin + ymax) / 2.0

        # 依 Y 中心排序（由上而下），同行再依 X 左端排序
        sorted_items = sorted(
            annotated,
            key=lambda item: (center_y(item[0]), item[0].get('box_2d', [0, 0, 0, 0])[1])
        )

        merged: List[Tuple[Dict[str, Any], float]] = []
        for block, size in sorted_items:
            if not merged:
                merged.append(([block], [size]))
                continue

            last_group_blocks, last_group_sizes = merged[-1]
            last_block = last_group_blocks[-1]

            last_cy = center_y(last_block)
            curr_cy = center_y(block)

            # 取最後一個區塊的右端
            _, _, _, last_xmax = last_block.get('box_2d', [0, 0, 0, 0])
            # 取當前區塊的左端
            _, curr_xmin, _, _ = block.get('box_2d', [0, 0, 0, 0])

            same_row = abs(curr_cy - last_cy) < y_thresh
            close_enough = (curr_xmin - last_xmax) < x_thresh

            if same_row and close_enough:
                last_group_blocks.append(block)
                last_group_sizes.append(size)
            else:
                merged.append(([block], [size]))

        # 將每個群組合併為單一區塊
        result: List[Tuple[Dict[str, Any], float]] = []
        for group_blocks, group_sizes in merged:
            if len(group_blocks) == 1:
                result.append((group_blocks[0], group_sizes[0]))
                continue

            # 合併文字（中文不加空格，英文加空格）
            texts = [b.get('text', '') for b in group_blocks]
            merged_text = self._smart_join(texts)

            # 合併 bounding box（取極值）
            all_boxes = [b.get('box_2d', [0, 0, 0, 0]) for b in group_blocks]
            ymin = min(b[0] for b in all_boxes)
            xmin = min(b[1] for b in all_boxes)
            ymax = max(b[2] for b in all_boxes)
            xmax = max(b[3] for b in all_boxes)

            # 取群組中主要文字區塊的最大字體大小，避免被符號/小碎塊拉低字號
            max_size = max(group_sizes)

            # 以第一個區塊為基礎，更新合併後的欄位
            merged_block = {
                **group_blocks[0],
                'text': merged_text,
                'box_2d': [ymin, xmin, ymax, xmax],
            }
            result.append((merged_block, max_size))

        return result

    def _smart_join(self, texts: List[str]) -> str:
        """
        依據相鄰兩個文字片段的語言來決定是否插入空格：
        - 中文字結尾或開頭 → 不插入空格
        - 純英文 / 數字交接 → 插入空格
        """
        if not texts:
            return ''
        result = texts[0]
        for t in texts[1:]:
            if not t:
                continue
            prev_end = result[-1] if result else ''
            curr_start = t[0]
            # 若前後任一為中文字元，直接相連
            is_cjk = lambda c: '\u4e00' <= c <= '\u9fff' or '\u3000' <= c <= '\u303f'
            if is_cjk(prev_end) or is_cjk(curr_start):
                result += t
            else:
                result += ' ' + t
        return result

    def _clean_text(self, text: str) -> str:
        """
        清理文字內容：
        - 將 3 個以上的連續換行壓縮為 2 個（保留段落分隔感）
        - 移除行首行尾多餘的空白
        """
        if not text:
            return text
        lines = [line.strip() for line in text.splitlines()]
        result = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines))
        return result.strip()
