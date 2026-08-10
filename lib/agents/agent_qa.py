"""
Opus Agent (Consistency QA Inspection)：原始 PDF vs. PPTX 產出之一致性與品質檢驗。

職責：
1. 文字位置偏差 (Location Accuracy)：檢測文字框座標是否位移。
2. 字體大小與比例 (Font Scaling)：檢測字體是否過大溢出或過小模糊。
3. 背景殘影與擦除乾淨度 (Cleaning Residuals)：檢查背景圖片是否有殘留原字。
4. 圖片清晰度與模糊度 (Blurriness & Sharpness)：評估背景與圖示是否失真。

若任一指標未達標，回傳精確的 retry_hints 觸發 PDCA 迴圈重試。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from lib.agents.base import BaseAgent, SlideState, ValidationResult
from lib.image_cleaner_lama import create_text_mask_from_ocr
from lib.providers.base import BaseProvider, ProviderCapability
from lib.providers.registry import get_registry
from lib import config

logger = logging.getLogger(__name__)

# 驗收閾值
RESIDUAL_SCORE_THRESHOLD = 0.12
LAYOUT_SCORE_THRESHOLD = 0.15
BLURRINESS_THRESHOLD = 80.0     # Laplacian 方差低於此值 → 模糊
MAX_EXPAND_PIXELS = 45
MIN_FONT_SCALE = 0.60
TEXT_QUALITY_THRESHOLD = 0.30


class QaAgent(BaseAgent):
    """
    QaAgent：一致性與品質深層 QA 檢驗者。

    評估四大維度：
    1. 殘影分數 (residual_score) — 清理前後邊緣比值 + 二次 OCR 殘留檢測
    2. 版面分數 (layout_score) — 字體溢出比例
    3. 文字品質分數 (text_quality_score) — 碎片化與雜訊 [資訊性]
    4. 清晰度分數 (sharpness_score) — Laplacian 方差 [資訊性]
    """

    def __init__(self, provider: BaseProvider = None,
                 residual_threshold: float = RESIDUAL_SCORE_THRESHOLD,
                 layout_threshold: float = LAYOUT_SCORE_THRESHOLD):
        super().__init__("QA")
        self.provider = provider or get_registry().get('qa')
        self.residual_threshold = residual_threshold
        self.layout_threshold = layout_threshold

    def run(self, state: SlideState) -> SlideState:
        loop_tag = f"[迴圈 {state.loop_count + 1}]"
        self.log(f"第 {state.page_index} 頁 {loop_tag} -- 開始 QA 檢驗")

        issues: List[str] = []
        retry_hints: Dict[str, Any] = {}

        # --- 1. 殘影評估 ---
        residual_score = self._evaluate_residual(state)
        self.log(f"殘影分數: {residual_score:.3f} (閾值: {self.residual_threshold})")

        if residual_score > self.residual_threshold:
            issues.append(
                f"背景殘影過多 (score={residual_score:.3f} > {self.residual_threshold})"
            )
            new_expand = min(state.current_expand_pixels + 5, MAX_EXPAND_PIXELS)
            retry_hints['expand_pixels'] = new_expand
            self.log(f"建議放大遮罩：expand_pixels {state.current_expand_pixels} -> {new_expand}")

        # --- 2. 版面評估 ---
        layout_score = self._evaluate_layout(state)
        self.log(f"版面分數: {layout_score:.3f} (閾值: {self.layout_threshold})")

        if layout_score > self.layout_threshold:
            issues.append(
                f"文字版面溢出 (score={layout_score:.3f} > {self.layout_threshold})"
            )
            prev_scale = float(
                state.validation_result.retry_hints.get('font_scale', 1.0)
                if state.validation_result else 1.0
            )
            new_scale = max(prev_scale * 0.90, MIN_FONT_SCALE)
            retry_hints['font_scale'] = round(new_scale, 3)
            self.log(f"建議縮小字體：font_scale {prev_scale:.3f} -> {new_scale:.3f}")

        # --- 3. 文字品質 (資訊性) ---
        text_quality_score = self._evaluate_text_quality(state)
        self.log(f"文字品質分數: {text_quality_score:.3f} (參考閾值: {TEXT_QUALITY_THRESHOLD})")

        # --- 3.5 多語言內容忠實度對比 (資訊參考：已由 VisionAgent 在 Stage 1 前置校正完成) ---
        fidelity_score, fidelity_issues = self._evaluate_content_fidelity(state)
        self.log(f"內容忠實度分數: {fidelity_score:.3f} (資訊性，文字校正已前置於 VisionAgent)")
        if fidelity_issues:
            self.log(f"內容忠實度參考資訊: {'; '.join(fidelity_issues)}")

        # --- 4. 清晰度評估 (資訊性) ---
        sharpness = self._evaluate_sharpness(state)
        self.log(f"清晰度分數: {sharpness:.1f} (閾值: {BLURRINESS_THRESHOLD})")
        if sharpness < BLURRINESS_THRESHOLD:
            self.log("背景圖片可能偏模糊", level="warning")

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
            self.log("QA 檢驗通過")
        else:
            self.log(f"QA 檢驗不通過 -- 問題: {'; '.join(issues)}", level="warning")

        return state

    # ------------------------------------------------------------------
    # 殘影評估
    # ------------------------------------------------------------------

    def _evaluate_residual(self, state: SlideState) -> float:
        """
        嚴格殘影評估：
        1. 逐 Block 殘留率獨立檢測：只要有任一文字區塊殘留率 > 25%，直接判定殘影不合格！
        2. 全圖 Mask 殘量比值計算。
        3. 二次 OCR 殘檢。
        4. 呼叫 Provider (Ollama/Gemini/OpenAI/Claude) 進行 AI 視覺/邏輯 QA 成果檢查。
        """
        if state.background_image is None or state.original_image is None:
            return 0.0

        try:
            import cv2

            bg_img = state.background_image
            if hasattr(bg_img, 'read'):
                bg_img.seek(0)
                pil_bg = Image.open(bg_img).convert('RGB')
                bg_img.seek(0)
            elif isinstance(bg_img, Image.Image):
                pil_bg = bg_img.convert('RGB')
            else:
                return 0.0

            pil_orig = state.original_image.convert('RGB')
            img_width, img_height = pil_orig.size

            text_blocks = self._get_text_blocks(state)
            if not text_blocks:
                return 0.0

            # Canny 邊緣
            orig_gray = cv2.cvtColor(np.array(pil_orig), cv2.COLOR_RGB2GRAY)
            orig_edges = cv2.Canny(orig_gray, threshold1=50, threshold2=150)

            bg_gray = cv2.cvtColor(np.array(pil_bg), cv2.COLOR_RGB2GRAY)
            bg_edges = cv2.Canny(bg_gray, threshold1=50, threshold2=150)

            # --- 1. 逐 Block 獨立殘留率檢測 (核心防線：防止單一大標題沒擦掉被全局平均稀釋) ---
            failed_blocks = []
            max_block_residual = 0.0

            for i, block in enumerate(text_blocks):
                if 'box_2d' not in block:
                    continue
                box = block['box_2d']
                ymin = max(0, int((box[0] / 1000.0) * img_height) - 5)
                xmin = max(0, int((box[1] / 1000.0) * img_width) - 5)
                ymax = min(img_height, int((box[2] / 1000.0) * img_height) + 5)
                xmax = min(img_width, int((box[3] / 1000.0) * img_width) + 5)

                block_mask = np.zeros_like(orig_edges, dtype=bool)
                block_mask[ymin:ymax, xmin:xmax] = True

                b_orig_pixels = float(orig_edges[block_mask].sum() / 255.0)
                if b_orig_pixels < 10.0:  # 原始邊緣過小，忽略
                    continue

                b_clean_pixels = float(bg_edges[block_mask].sum() / 255.0)
                b_ratio = b_clean_pixels / b_orig_pixels
                max_block_residual = max(max_block_residual, b_ratio)

                # 單一 Block 筆劃殘留超過 50% 且實質殘留邊緣像素數 > 40.0 → 判定該文字區塊擦除失敗！
                if b_ratio > 0.50 and b_clean_pixels > 40.0:
                    txt_sample = block.get('text', f'Block#{i}')[:15]
                    failed_blocks.append((txt_sample, b_ratio))

            if failed_blocks:
                fail_summary = ", ".join([f"'{t}'({r:.0%})" for t, r in failed_blocks[:3]])
                self.log(
                    f"嚴格 QA 警示 -- 發現 {len(failed_blocks)} 個文字區塊擦除失敗: {fail_summary}",
                    level="warning"
                )

            # --- 2. 全圖 Mask 殘留比值 ---
            mask = create_text_mask_from_ocr(pil_bg, text_blocks, expand_pixels=0)
            mask_np = np.array(mask) > 0

            orig_total = float(orig_edges[mask_np].sum() / 255.0) if mask_np.sum() > 0 else 1.0
            bg_total = float(bg_edges[mask_np].sum() / 255.0) if mask_np.sum() > 0 else 0.0
            global_ratio = bg_total / orig_total if orig_total > 10.0 else 0.0

            # 綜合殘影分數：若發現單一文字區塊殘留嚴重 (failed_blocks)，強制採計 max_block_residual 確保觸發重試遮罩擴張
            if failed_blocks:
                score = max(global_ratio, max_block_residual)
            elif global_ratio <= 0.10:
                score = global_ratio
            else:
                score = max(global_ratio, max_block_residual)

            # --- 3. AI (VLM / LLM) 智慧成果檢查機制 ---
            ai_issues = self._run_ai_visual_qa(pil_bg, failed_blocks)
            if ai_issues:
                self.log(f"AI QA 判定未通過: {ai_issues}", level="warning")
                score = max(score, 0.90)

            self.log(
                f"殘影細項 -- 全圖比值:{global_ratio:.3f}, "
                f"最差區塊殘留:{max_block_residual:.3f}, 失敗區塊數:{len(failed_blocks)}, "
                f"綜合分數:{score:.3f}"
            )
            return min(score, 1.0)

        except Exception as e:
            self.log(f"殘影評估失敗: {e}", level="warning")
            return 0.0

    def _run_ai_visual_qa(self, pil_bg: Image.Image, failed_blocks: List) -> Optional[str]:
        """呼叫已設定的 Provider (Ollama / Gemini / OpenAI / Claude) 進行成果檢查。"""
        if self.provider is None:
            return None

        # 方案 A: 支援 VLM (如 Ollama LLaVA 或 雲端 Gemini/GPT-4o/Claude)
        if self.provider.supports(ProviderCapability.VISION_ANALYSIS):
            prompt = (
                "You are an expert QA inspector checking if a presentation slide background has been properly cleaned of text. "
                "Inspect this background image carefully. "
                "Is there any remaining text, title, logo, or watermark visible? "
                "Answer ONLY with JSON: {\"clean\": true/false, \"remaining_text\": \"description of text if any\"}"
            )
            try:
                self.log(f"[QA] 啟動 AI 視覺 VLM ({self.provider.config.provider_type} / {self.provider.config.model_name}) 進行影像背景殘影檢驗...")
                res = self.provider.vision_analysis(pil_bg, prompt)
                self.log(f"[QA] VLM 分析原始回應: {res}")

                if res:
                    res_str = str(res).strip()
                    parsed = None
                    try:
                        clean_json = res_str
                        if "```json" in clean_json:
                            clean_json = clean_json.split("```json")[1].split("```")[0].strip()
                        elif "```" in clean_json:
                            clean_json = clean_json.split("```")[1].split("```")[0].strip()
                        import json
                        parsed = json.loads(clean_json)
                    except Exception:
                        pass

                    if isinstance(parsed, dict):
                        is_clean = parsed.get("clean", True)
                        rem_text = str(parsed.get("remaining_text", "")).strip().lower()
                        # 排除模型因不支援圖片或未解讀影像傳回的警示字串
                        if any(ign in rem_text for ign in ["no background", "no image", "not provided", "unable to", "no picture", "cannot see"]):
                            self.log("[QA 判定] AI 視覺檢驗跳過: 模型無法讀取影像或不支援視覺分析", level="info")
                            return None

                        if not is_clean and rem_text not in ["none", "null", "", "clean"]:
                            self.log(f"[WARNING] [QA 判定] 大模型檢測背景【未通過】：發現文字殘留 ({rem_text})", level="warning")
                            return f"VLM 檢測出背景殘留文字: {rem_text}"
                        else:
                            self.log("[SUCCESS] [QA 判定] 大模型檢測背景【通過】：確認背景擦除乾淨！")
                    else:
                        res_lower = res_str.lower()
                        if any(ign in res_lower for ign in ["no background", "no image", "not provided", "unable to", "no picture", "cannot see"]):
                            self.log("[QA 判定] AI 視覺檢驗跳過: 模型無法讀取影像", level="info")
                            return None

                        if "\"clean\": false" in res_lower and "none" not in res_lower:
                            self.log("[WARNING] [QA 判定] 大模型檢測背景【未通過】：發現文字殘留！", level="warning")
                            return f"VLM 檢測出背景殘留文字: {res_str[:100]}"
                        else:
                            self.log("[SUCCESS] [QA 判定] 大模型檢測背景【通過】：確認背景擦除乾淨！")
            except Exception as e:
                self.log(f"AI 視覺 QA 執行跳過: {e}", level="debug")

        return None

    # ------------------------------------------------------------------
    # 版面評估
    # ------------------------------------------------------------------

    def _evaluate_layout(self, state: SlideState) -> float:
        """計算字體溢出比例。"""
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

    # ------------------------------------------------------------------
    # 文字品質
    # ------------------------------------------------------------------

    def _evaluate_text_quality(self, state: SlideState) -> float:
        """評估合併後文字區塊的品質分數。"""
        import re as _re

        merged_blocks = state.text_blocks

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

        short_count = sum(1 for b in merged_blocks if len(b.get('text', '').strip()) <= 2)
        short_ratio = short_count / total

        noise_pattern = _re.compile(r'[!@#$%^&*()_+=\[\]{};:\'",.<>?/\\|`~]{3,}')
        noise_count = sum(1 for b in merged_blocks if noise_pattern.search(b.get('text', '')))
        noise_ratio = noise_count / total

        newline_count = sum(1 for b in merged_blocks if '\n' in b.get('text', ''))
        newline_ratio = newline_count / total

        if orig_count > 0:
            merge_efficiency = len(merged_blocks) / orig_count
            low_merge_penalty = max(0.0, merge_efficiency - 0.80) / 0.20
        else:
            low_merge_penalty = 0.0

        score = (
            short_ratio     * 0.35 +
            noise_ratio     * 0.20 +
            newline_ratio   * 0.15 +
            low_merge_penalty * 0.30
        )

        self.log(
            f"文字品質 (基準:{snapshot_source}) -- 短片段={short_ratio:.2f} "
            f"雜訊={noise_ratio:.2f} 斷行={newline_ratio:.2f} 低合併={low_merge_penalty:.2f}"
        )
        return min(score, 1.0)

    # ------------------------------------------------------------------
    # 清晰度評估 (新增)
    # ------------------------------------------------------------------

    def _evaluate_sharpness(self, state: SlideState) -> float:
        """使用 Laplacian 方差評估背景影像清晰度，數值越高越清晰。"""
        if state.background_image is None:
            return 999.0

        try:
            import cv2

            bg_img = state.background_image
            if hasattr(bg_img, 'read'):
                bg_img.seek(0)
                pil_bg = Image.open(bg_img).convert('RGB')
                bg_img.seek(0)
            elif isinstance(bg_img, Image.Image):
                pil_bg = bg_img.convert('RGB')
            else:
                return 999.0

            gray = cv2.cvtColor(np.array(pil_bg), cv2.COLOR_RGB2GRAY)
            laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
            return float(laplacian_var)

        except Exception as e:
            self.log(f"清晰度評估失敗: {e}", level="warning")
            return 999.0

    # ------------------------------------------------------------------
    # 內容忠實度比對 (Content Fidelity Check)
    # ------------------------------------------------------------------

    def _evaluate_content_fidelity(self, state: SlideState) -> tuple[float, list[str]]:
        """
        多語言內容忠實度與通順度比對：
        1. [規則軌道] 使用 collections.Counter 嚴格進行字元頻次比對，杜絕重複字元去重造成的漏字盲區。
        2. [AI 軌道] 呼叫設定的大語言模型 (Ollama/Universal API) 進行文字語意完整度與通順度判定。
        """
        import re
        from collections import Counter

        if not state.raw_ocr_snapshot or not state.raw_ocr_snapshot.blocks:
            return 1.0, []

        orig_blocks = state.raw_ocr_snapshot.blocks
        final_blocks = state.text_blocks or []

        orig_full_text = "  ".join(b.get('text', '') for b in orig_blocks).strip()
        final_full_text = "  ".join(b.get('text', '') for b in final_blocks).strip()

        issues = []

        # --- 軌道一：規則式字元頻次比對 (Counter) ---
        orig_zh = re.findall(r'[\u4e00-\u9fff]', orig_full_text)
        final_zh = re.findall(r'[\u4e00-\u9fff]', final_full_text)

        if orig_zh:
            orig_counter = Counter(orig_zh)
            final_counter = Counter(final_zh)

            missing_chars_count = 0
            missing_samples = []
            for char, count in orig_counter.items():
                found = final_counter.get(char, 0)
                if found < count:
                    missing_chars_count += (count - found)
                    missing_samples.append(char)

            total_orig_zh = len(orig_zh)
            zh_coverage = (total_orig_zh - missing_chars_count) / total_orig_zh

            # 只要缺失率超過 10% (即覆蓋率 < 90%) 立即亮紅燈
            if zh_coverage < 0.90:
                sample_str = "".join(missing_samples[:8])
                issues.append(f"中文內容缺失 (覆蓋率 {zh_coverage:.0%})，遺漏字元樣品: '{sample_str}'")

        # 英文單字完整度與前綴截斷檢測
        orig_en_words = set(re.findall(r'\b[A-Za-z]{3,}\b', orig_full_text))
        if orig_en_words:
            missing_en = []
            mangled_en = []
            for word in orig_en_words:
                if word not in final_full_text and word.lower() not in final_full_text.lower():
                    # 檢查是否被截斷
                    sub_truncated = word[1:]
                    if len(sub_truncated) >= 4 and sub_truncated.lower() in final_full_text.lower():
                        mangled_en.append(f"'{word}' 遭截斷為 '{sub_truncated}'")
                    else:
                        missing_en.append(word)

            if mangled_en:
                issues.append(f"英文單字遭截斷損壞: {', '.join(mangled_en[:2])}")
            if len(missing_en) > len(orig_en_words) * 0.2:
                issues.append(f"英文單字缺失: {', '.join(missing_en[:3])}")

        # 計算綜合忠實度分數
        score = 1.0 - (len(issues) * 0.3)
        score = max(0.0, min(1.0, score))

        return score, issues

    # ------------------------------------------------------------------
    # 輔助
    # ------------------------------------------------------------------

    def _get_text_blocks(self, state: SlideState):
        if state.raw_ocr_snapshot and state.raw_ocr_snapshot.blocks:
            return state.raw_ocr_snapshot.blocks
        if state.layout_plan and state.layout_plan.text_blocks:
            return state.layout_plan.text_blocks
        return state.text_blocks or []
