"""
Self-Correcting Loop (自主校正品質重構迴圈主協調器)。

五大 Agent 協作重構流程：
  1. Planner Agent：總協調者（戰略規劃）
  2. Flash Agent：視覺與 OCR 解析（排版 + 遮罩雙軌掃描）
  3. Sonnet Agent Phase A：影像拆解（背景文字擦除）
  4. Sonnet Agent Phase B：文字組裝（合併同行、精確對齊）
  5. Opus Agent：QA 檢驗與重試

對外介面：
    process_slide_with_self_correction(image, page_size, page_index, options, strategy) -> dict
    process_all_slides(images, page_sizes, options, progress_cb) -> list[dict]
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image

from lib.agents.base import SlideState, PipelineStrategy
from lib.agents.agent_planner import PlannerAgent
from lib.agents.agent_vision import VisionAgent
from lib.agents.agent_layout import LayoutAgent
from lib.agents.agent_qa import QaAgent
from lib.providers.registry import get_registry
from lib import config

logger = logging.getLogger(__name__)


def process_slide_with_self_correction(
    image: Image.Image,
    page_size: Tuple[float, float],
    page_index: int,
    options: Optional[Dict[str, Any]] = None,
    strategy: Optional[PipelineStrategy] = None,
) -> Dict[str, Any]:
    """
    對單一投影片頁執行多 Agent「自主校正品質重構迴圈 (Self-Correcting Loop)」。
    """
    if options is None:
        options = {}
    if strategy is None:
        strategy = PipelineStrategy()

    max_loop = strategy.max_loop
    ocr_engine = options.get('ocr_engine', 'easyocr')
    lama_model = options.get('lama_model', 'lama')
    init_expand = int(options.get('expand_pixels', config.DEFAULT_MASK_EXPAND_PIXELS))
    clean_background = bool(options.get('clean_background', True))

    registry = get_registry()

    vision_agent = VisionAgent(
        provider=registry.get('vision'),
        ocr_engine=ocr_engine,
    )
    # 將 strategy 動態配置注入給各個 Agent (未來可擴展)
    vision_agent.advanced_inference = strategy.vision_advanced_inference

    layout_agent = LayoutAgent(
        provider=registry.get('layout'),
        lama_model=lama_model,
    )
    qa_agent = QaAgent(
        provider=registry.get('qa'),
    )
    qa_agent.strict_layout_check = strategy.qa_strict_layout_check

    state = SlideState(
        original_image=image,
        page_size=page_size,
        page_index=page_index,
        current_expand_pixels=init_expand,
    )

    print(f"\n[Self-Correction] 第 {page_index} 頁 -- Vision Agent 進行視覺解析...")
    state = vision_agent.run(state)

    for loop in range(max_loop):
        state.loop_count = loop
        print(f"\n[Self-Correction] 第 {page_index} 頁 -- 自主校正迴圈 {loop + 1}/{max_loop} 開始重構與修復...")

        if clean_background:
            state = layout_agent.run(state)
        else:
            print(f"  [Self-Correction] 跳過影像清理 (clean_background=False)")
            state = layout_agent._phase_layout_assembly(state)

        state = qa_agent.run(state)

        if state.validation_result and state.validation_result.passed:
            print(f"  [Self-Correction] 🎉 第 {page_index} 頁 -- 自主校正迴圈 {loop + 1} 成功達成高保真品質標準，驗收通過!")
            break

        if loop < max_loop - 1:
            issues_summary = "; ".join(state.validation_result.issues) if state.validation_result else ""
            print(
                f"  [Self-Correction] ⚠️ 第 {page_index} 頁 -- 迴圈 {loop + 1} 品質未達標 ({issues_summary})，"
                f"發動第 {loop + 2} 次視覺擦除/排版微調..."
            )
        else:
            print(f"  [Self-Correction] 警告：第 {page_index} 頁執行了 {max_loop} 次重構迴圈，以目前最佳結果輸出")

    result: Dict[str, Any] = {
        'page_size': state.page_size,
        'background_image': state.background_image,
        'text_blocks': state.text_blocks,
        'pdca_loops': state.loop_count + 1,
        'validation': state.validation_result,
    }
    return result


def process_all_slides(
    images: List[Image.Image],
    page_sizes: List[Tuple[float, float]],
    options: Optional[Dict[str, Any]] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> List[Dict[str, Any]]:
    """
    批次對所有頁面執行「自主校正品質重構迴圈」。
    """
    if options is None:
        options = {}
        
    registry = get_registry()
    
    # 1. 在批次處理開始前，由 Planner 制定全局戰略
    planner_agent = PlannerAgent(provider=registry.get('planner'))
    strategy = planner_agent.create_strategy(options)
    
    slides_data: List[Dict[str, Any]] = []
    total = len(images)

    # 2. 將戰略套用到每一頁
    for i, (img, ps) in enumerate(zip(images, page_sizes)):
        if progress_cb:
            progress_cb(i + 1, total)

        slide_result = process_slide_with_self_correction(
            image=img,
            page_size=ps,
            page_index=i + 1,
            options=options,
            strategy=strategy,
        )
        slides_data.append(slide_result)

    return slides_data


# 相向向下相容別名
process_slide_with_pdca = process_slide_with_self_correction
