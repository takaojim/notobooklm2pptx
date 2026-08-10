"""
Flash Agent (Vision & OCR Analysis)：高效能視覺與文字資訊深度解析。

職責：
1. 以極速對來源 PDF 頁面進行視覺辨識與文字座標定位。
2. 產出 RawOcrSnapshot 快照（含精確座標、文字樣式、背景顏色等）。
3. 支援雙軌 OCR：排版用高信心度 + 遮罩用超低信心度。

使用的 Provider 能力：
- VISION_ANALYSIS (雲端 VLM 或 Ollama LLaVA)
- OCR (本地 EasyOCR / Tesseract)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.agents.base import BaseAgent, LayoutPlan, RawOcrSnapshot, SlideState
from lib.providers.base import BaseProvider, ProviderCapability
from lib.providers.registry import get_registry
from lib import config

logger = logging.getLogger(__name__)


class VisionAgent(BaseAgent):
    """
    Vision Agent：高效能視覺與文字解析器。

    支援兩種模式：
    1. 本地 OCR 模式 (EasyOCR/Tesseract) — 地端免費，不需網路
    2. 雲端/Ollama VLM 模式 — 使用 vision_analysis 進行更精確的文字辨識
    """

    def __init__(self, provider: BaseProvider = None,
                 ocr_engine: str = 'easyocr',
                 text_min_confidence: float = None,
                 mask_min_confidence: float = 0.0):
        super().__init__("Vision")
        self.provider = provider or get_registry().get('vision')
        self.ocr_engine = ocr_engine
        self.text_min_confidence = (
            text_min_confidence
            if text_min_confidence is not None
            else config.DEFAULT_TEXT_MIN_CONFIDENCE
        )
        self.mask_min_confidence = mask_min_confidence

    def run(self, state: SlideState) -> SlideState:
        self.log(f"第 {state.page_index} 頁 -- 開始視覺與文字解析")

        if state.original_image is None:
            self.log("原始影像為 None，跳過", level="warning")
            state.layout_plan = LayoutPlan(page_size=state.page_size)
            state.raw_ocr_snapshot = RawOcrSnapshot(engine=self.ocr_engine)
            return state

        # 1. 排版用 OCR（0.0 門檻，確保 100% 抓取包含低信心度的繁體中文與小標題）
        text_blocks = self._run_ocr(
            state, min_confidence=self.text_min_confidence
        )
        self.log(f"排版用 OCR 完成 -- {len(text_blocks)} 個區塊 (min_conf={self.text_min_confidence})")

        # 1.2 智慧過濾幾何圖型純雜訊 (100% 保留中文與英文字詞，僅濾除純標點/亂碼線條)
        text_blocks = self._filter_noise_blocks(text_blocks)

        # 1.4. 幾何空間相鄰文字預先合併（防止文字框散落在多處造成對疊與斷句錯誤）
        text_blocks = self._spatial_merge_ocr_blocks(text_blocks)
        self.log(f"空間幾何預先合併完成 -- 合併為 {len(text_blocks)} 個完整段落區塊")

        # 1.5. 內部品質校正：文字清洗與 LLM/VLM 嚴格多模態對照修復 (防錯字、缺字、不通順)
        text_blocks = self._proofread_and_correct_text(state, text_blocks)

        # 2. 遮罩用 OCR（0.0 超低信心度，100% 覆蓋全圖文字區塊）
        raw_mask_blocks = self._run_ocr(
            state, min_confidence=self.mask_min_confidence
        )

        # 聯集包含經過相鄰合併與校正的 text_blocks，確保 100% 無漏洞遮罩
        combined_mask_blocks = list(raw_mask_blocks)
        for tb in text_blocks:
            if 'box_2d' in tb:
                tb_box = tb['box_2d']
                if not any(b.get('box_2d') == tb_box for b in combined_mask_blocks):
                    combined_mask_blocks.append(tb)

        self.log(f"遮罩用 OCR 完成 -- 共計 {len(combined_mask_blocks)} 個區塊 (聯集強健遮罩)")

        # 凍結原始 OCR 快照（不可變，全圖遮罩區塊）
        state.raw_ocr_snapshot = RawOcrSnapshot(
            blocks=combined_mask_blocks,
            block_count=len(combined_mask_blocks),
            engine=self.ocr_engine,
        )

        # 3. 計算建議字體大小
        slide_w_in, slide_h_in = config.get_slide_dimensions(*state.page_size)
        slide_h_pt = slide_h_in * 72.0

        suggested_sizes: List[float] = []
        for block in text_blocks:
            ymin, xmin, ymax, xmax = block.get('box_2d', [0, 0, 0, 0])
            txt = block.get('text', '')
            lines = [l for l in txt.split('\n') if l.strip()]
            line_count = max(1, len(lines))

            box_height_rel = (ymax - ymin) / 1000.0
            box_width_rel = (xmax - xmin) / 1000.0
            line_height_rel = box_height_rel / line_count

            slide_w_in, slide_h_in = config.get_slide_dimensions(*state.page_size)
            slide_w_pt = slide_w_in * 72.0
            slide_h_pt = slide_h_in * 72.0

            box_w_pt = box_width_rel * slide_w_pt
            box_h_pt = box_height_rel * slide_h_pt
            line_h_pt = box_h_pt / line_count

            # 區分「大標題/副標題」與「卡片/內文段落」
            if ymin < 220 and line_count <= 2:
                # 頂部主標題：維持 28pt ~ 38pt 尊榮大字
                raw_size = line_h_pt * 0.82
                clamped_size = max(22.0, min(38.0, raw_size))
            elif ymin < 320 and line_count <= 2 and box_w_pt > 300:
                # 副標題：16pt ~ 24pt
                raw_size = line_h_pt * 0.75
                clamped_size = max(14.0, min(24.0, raw_size))
            else:
                # 卡片與說明段落：依據文字長度與容器寬高度計算精準字體 (10pt ~ 14pt)，確保 100% 貼合不排版重疊
                max_line_chars = max(1, max(len(l) for l in lines) if lines else len(txt))
                # 假設平均字元寬度為字型大小的 0.65 倍
                fit_size_by_width = (box_w_pt / (max_line_chars * 0.65)) if max_line_chars > 0 else 12.0
                fit_size_by_height = line_h_pt * 0.68
                calc_size = min(fit_size_by_width, fit_size_by_height)
                clamped_size = max(9.5, min(14.0, calc_size))

            suggested_sizes.append(round(clamped_size, 1))

        plan = LayoutPlan(
            text_blocks=text_blocks,
            suggested_font_sizes=suggested_sizes,
            page_size=state.page_size,
        )
        state.layout_plan = plan

        self.log(
            f"計畫完成 -- 共 {len(text_blocks)} 個文字區塊，"
            f"字體大小範圍 "
            f"{min(suggested_sizes, default=0):.1f} ~ "
            f"{max(suggested_sizes, default=0):.1f} Pt"
        )
        return state

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------

    def _run_ocr(self, state: SlideState, min_confidence: float = None) -> List[Dict[str, Any]]:
        """執行 OCR，回傳文字區塊列表。優先嘗試 Provider 的 ocr_detect。"""
        if min_confidence is None:
            min_confidence = self.text_min_confidence

        # 優先使用 Provider 的 OCR 能力
        if self.provider.supports(ProviderCapability.OCR):
            try:
                blocks = self.provider.ocr_detect(
                    state.original_image,
                    min_confidence=min_confidence,
                    engine=self.ocr_engine,
                )
                return blocks if blocks else []
            except Exception as e:
                self.log(f"Provider OCR 失敗，嘗試備援: {e}", level="warning")

        # 備援：直接呼叫本地 OCR
        try:
            from lib.ocr_opensource import extract_text_opensource
            return extract_text_opensource(
                state.original_image,
                engine=self.ocr_engine,
                min_confidence=min_confidence,
            )
        except Exception as e:
            self.log(f"本地 OCR 執行失敗: {e}", level="error")
            return []

    def _filter_noise_blocks(self, blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """過濾極端幾何純雜訊區塊：100% 保留所有中文與英文字詞，僅濾除純標點符號與亂碼幾何圖形。"""
        import re
        filtered = []
        for b in blocks:
            txt = b.get('text', '').strip()
            if not txt:
                continue

            # 1. 包含中文（CJK 字元），100% 無條件保留
            if re.search(r'[\u4e00-\u9fff]', txt):
                filtered.append(b)
                continue

            # 2. 包含英文字母 (單字長度 >= 2)，100% 無條件保留
            if re.search(r'[a-zA-Z]{2,}', txt):
                filtered.append(b)
                continue

            # 3. 一般數字/日期/標點組合 (如 "2026", "15", "1.2")，保留
            clean_digits = re.sub(r'[\s.,\-\\/]', '', txt)
            if clean_digits.isdigit() and len(clean_digits) <= 8:
                filtered.append(b)
                continue

            # 4. 純特殊符號/亂碼/孤立單一字元，認定為圖形雜訊丟棄
            self.log(f"[Vision] 過濾背景幾何線條雜訊: '{txt}'", level="debug")

        return filtered

    def _spatial_merge_ocr_blocks(self, blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """幾何空間相鄰與同卡片段落文字區塊預先合併，避免文字框碎片化導致對疊。"""
        import re

        if not blocks or len(blocks) <= 1:
            return blocks or []

        def get_box(b: Dict[str, Any]) -> List[float]:
            return b.get('box_2d', [0, 0, 0, 0])

        def center_y(b: Dict[str, Any]) -> float:
            box = get_box(b)
            return (box[0] + box[2]) / 2.0

        def detect_lang(txt: str) -> str:
            if not txt:
                return "NUM"
            zh = re.findall(r'[\u4e00-\u9fff]', txt)
            en = re.findall(r'[a-zA-Z]', txt)
            if len(zh) > 0:
                return "ZH"
            if len(en) > 0:
                return "EN"
            return "NUM"

        sorted_blocks = sorted(
            blocks,
            key=lambda b: (get_box(b)[0], get_box(b)[1])
        )

        merged: List[Dict[str, Any]] = []
        for b in sorted_blocks:
            if not merged:
                merged.append(dict(b))
                continue

            last = merged[-1]
            last_box = get_box(last)
            curr_box = get_box(b)

            last_cy = center_y(last)
            curr_cy = center_y(b)

            # 1. 水平同行合併
            same_row = abs(curr_cy - last_cy) < 25.0
            close_x = (curr_box[1] - last_box[3]) < 90.0

            last_lang = detect_lang(last.get('text', ''))
            curr_lang = detect_lang(b.get('text', ''))
            same_lang = (last_lang == curr_lang) or (last_lang == "NUM") or (curr_lang == "NUM")

            # 2. 垂直同段落合併 (僅限極緊密行距，垂直間距 < 18.0，防止跨區域誤合併)
            x_overlap = min(last_box[3], curr_box[3]) - max(last_box[1], curr_box[1])
            col_aligned = x_overlap > 40.0 or (abs(curr_box[1] - last_box[1]) < 40.0)
            vert_close = 0.0 <= (curr_box[0] - last_box[2]) < 18.0

            if same_row and close_x and same_lang:
                sep = " " if (last_lang == "EN" and curr_lang == "EN") else ""
                last['text'] = last.get('text', '').strip() + sep + b.get('text', '').strip()
                last['box_2d'] = [
                    min(last_box[0], curr_box[0]),
                    min(last_box[1], curr_box[1]),
                    max(last_box[2], curr_box[2]),
                    max(last_box[3], curr_box[3]),
                ]
            elif col_aligned and vert_close and same_lang:
                # 垂直同段落合併用換行符 \n
                last['text'] = last.get('text', '').strip() + "\n" + b.get('text', '').strip()
                last['box_2d'] = [
                    min(last_box[0], curr_box[0]),
                    min(last_box[1], curr_box[1]),
                    max(last_box[2], curr_box[2]),
                    max(last_box[3], curr_box[3]),
                ]
            else:
                merged.append(dict(b))

        return merged

    def _proofread_and_correct_text(self, state: SlideState, text_blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """清洗 EasyOCR 產出的文字，採用三層備援 (3-Tier Fallback) 品質保障機制：
        Tier 1: 雲端 VLM/LLM (主 Vision Provider，如 Gemini)
        Tier 2: 地端/備援 LLM (從 ProviderRegistry 取得 QA Provider，如 Ollama)
        Tier 3: 無 LLM 純 Python 啟發式清洗引擎 (Pure Python Heuristics)
        """
        import json
        import re

        if not text_blocks:
            return []

        # 1. 基礎雜訊過濾
        cleaned_blocks = []
        for block in text_blocks:
            txt = block.get('text', '').strip()
            if not txt:
                continue
            txt = re.sub(r'<0x[0-9a-fA-F]{2}>', '', txt).strip()
            if not txt:
                continue
            # 過濾純雜訊 (如連續三個以上的特殊符號)
            if re.fullmatch(r'[!@#$%^&*()_+=\[\]{};:\'",.<>?/\\|`~-]+', txt):
                continue
            block['text'] = txt
            cleaned_blocks.append(block)

        if not cleaned_blocks:
            return []

        raw_texts = [b.get('text', '') for b in cleaned_blocks]
        indexed_input = {str(i): txt for i, txt in enumerate(raw_texts)}

        prompt = (
            "You are an expert OCR post-processing and text proofreading assistant for technical presentation slides.\n"
            "Inspect the attached slide image carefully and review the OCR detected text blocks in the JSON dictionary.\n"
            "Compare the text on the image with the text in the JSON dictionary.\n"
            "Fix any broken Chinese/English OCR text, missing letters, and missing spaces by reading the exact original text on the slide image.\n\n"
            "CRITICAL PROOFREADING RULES:\n"
            "1. MULTIMODAL IMAGE COMPARISON: Look at the image directly. Fix missing letters and missing spaces (e.g. 'ofthe' -> 'of the').\n"
            "2. FIX GARBLED OCR: Read the exact characters directly on the image to fix garbled OCR.\n"
            "3. NO DROPPING WORDS / NO DELETIONS: KEEP all original text content intact without deleting words.\n"
            "4. ALL CHINESE TEXT MUST BE IN TRADITIONAL CHINESE (zh-TW, 繁體中文).\n"
            "5. Return ONLY a JSON object mapping each string index key back to its corrected text string. Example: {\"0\": \"corrected_text_0\", \"1\": \"corrected_text_1\"}\n\n"
            f"Input OCR Texts JSON:\n{json.dumps(indexed_input, ensure_ascii=False)}"
        )

        def _try_llm_proofread(provider, is_fallback=False) -> bool:
            """嘗試使用指定 Provider 執行 LLM/VLM 校正，成功套用返回 True。"""
            if not provider:
                return False

            cfg = getattr(provider, 'config', None)
            p_type = getattr(cfg, 'provider_type', 'unknown') if cfg else 'unknown'
            p_model = getattr(cfg, 'model_name', 'unknown') if cfg else 'unknown'
            tag = "備援 LLM (Tier 2)" if is_fallback else "主 LLM (Tier 1)"

            try:
                res = None
                if state.original_image and provider.supports(ProviderCapability.VISION_ANALYSIS):
                    self.log(f"[Vision] [{tag}] 啟動 VLM ({p_type} / {p_model}) 對照原圖圖片進行精準校對...")
                    res = provider.vision_analysis(state.original_image, prompt)
                elif provider.supports(ProviderCapability.TEXT_INFERENCE):
                    self.log(f"[Vision] [{tag}] 啟動 LLM ({p_type} / {p_model}) 進行雙軌中英校正...")
                    res = provider.text_inference(prompt)

                self.log(f"[Vision] [{tag}] 回應: {res}")

                if not res:
                    return False

                res_clean = res.strip()
                if "```json" in res_clean:
                    res_clean = res_clean.split("```json")[1].split("```")[0].strip()
                elif "```" in res_clean:
                    res_clean = res_clean.split("```")[1].split("```")[0].strip()

                corrected_dict = None
                try:
                    corrected_dict = json.loads(res_clean)
                except Exception as json_err:
                    self.log(f"[{tag}] JSON 原始解析失敗 ({json_err})，啟動語法修復與正則救援...", level="warning")
                    import re
                    # 嘗試將單引號鍵值替換為雙引號
                    fixed_json = re.sub(r"'(\d+)':\s*['\"]([^'\"]*)['\"]", r'"\1": "\2"', res_clean)
                    try:
                        corrected_dict = json.loads(fixed_json)
                    except Exception:
                        # 使用正則比對拯救 JSON 內的 "0": "文字" 鍵值對
                        matches = re.findall(r'["\']?(\d+)["\']?\s*:\s*["\'](.*?)["\']\s*(?:,|\})', res_clean, re.DOTALL)
                        if matches:
                            corrected_dict = {m[0]: m[1] for m in matches}

                success_count = 0

                if isinstance(corrected_dict, dict):
                    for i in range(len(cleaned_blocks)):
                        key_str = str(i)
                        if key_str in corrected_dict and isinstance(corrected_dict[key_str], str):
                            corr_str = corrected_dict[key_str].strip()
                            if corr_str:
                                orig_len = len(raw_texts[i].strip())
                                corr_len = len(corr_str)
                                if orig_len > 6 and corr_len < orig_len * 0.5:
                                    self.log(f"[WARNING] [{tag}] 標籤 [{raw_texts[i]}] 校正長度異常縮減 ({orig_len}->{corr_len})，保留原文字", level="warning")
                                    continue
                                cleaned_blocks[i]['text'] = corr_str
                                success_count += 1
                elif isinstance(corrected_dict, list):
                    for i, corr in enumerate(corrected_dict):
                        if i < len(cleaned_blocks) and isinstance(corr, str) and corr.strip():
                            cleaned_blocks[i]['text'] = corr.strip()
                            success_count += 1

                if success_count > 0:
                    self.log(f"[SUCCESS] [{tag} 校正成功] 成功校正 {success_count}/{len(cleaned_blocks)} 個文字區塊！")
                    return True
            except Exception as e:
                self.log(f"[{tag}] 校正過程發生例外: {e}", level="warning")
            return False

        # --- Tier 1: 主 Provider (如 Gemini) ---
        applied = False
        if self.provider:
            applied = _try_llm_proofread(self.provider, is_fallback=False)

        # --- Tier 2: 備援 Provider (例如從 QA Engine / ProviderRegistry 取得) ---
        if not applied:
            try:
                registry = get_registry()
                qa_provider = registry.get('qa')
                if qa_provider and qa_provider != self.provider:
                    self.log("[WARNING] 主引擎無回應/額度耗盡，啟動 Tier 2 備援引擎 (QA Engine)...")
                    applied = _try_llm_proofread(qa_provider, is_fallback=True)
            except Exception as e:
                self.log(f"Tier 2 備援引擎取得失敗: {e}", level="warning")

        # --- Tier 3: 純 Python 啟發式清洗引擎 (當無任何 LLM 可用或皆失敗時) ---
        if not applied:
            self.log("[INFO] LLM/VLM 引擎皆無法使用，啟動 Tier 3 純 Python 啟發式清洗引擎...")
            for block in cleaned_blocks:
                txt = block.get('text', '')
                block['text'] = self._pure_python_heuristic_clean(txt)

        return cleaned_blocks

    def _pure_python_heuristic_clean(self, text: str) -> str:
        """純 Python 啟發式清洗引擎 (Tier 3)：完全不倚賴 LLM，使用正則與通用規則清洗 OCR 瑕疵。"""
        if not text:
            return text
        import re

        # 1. 移除 <0x..> 十六進位字元與非列印字元
        text = re.sub(r'<0x[0-9a-fA-F]{2}>', '', text)

        # 2. 標點與分隔號後自動補齊空格 (如 "word,word" -> "word, word", "|text" -> "| text")
        text = re.sub(r'([,;:!?|&])([a-zA-Z\u4e00-\u9fa5])', r'\1 \2', text)

        # 3. 標點符號前多餘空白消除 (如 "word , word" -> "word, word")
        text = re.sub(r'\s+([,;:!?.])', r'\1', text)

        # 4. 易混淆字元通用替換：全英文字母包圍中的數字 0 自動轉換為字母 O (如 H0USE -> HOUSE)
        text = re.sub(r'(?<=[a-zA-Z])0(?=[a-zA-Z])', 'O', text)

        # 5. 空白正規化：連續多個空白壓縮為單一空白
        text = re.sub(r'[ \t]+', ' ', text)

        return text.strip()

