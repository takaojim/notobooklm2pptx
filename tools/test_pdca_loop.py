"""
PDCA Loop 整合測試腳本。

測試項目：
1. 基礎類別可正確實例化（SlideState, ValidationResult, LayoutPlan）
2. PlannerAgent 在無 OCR 環境下能優雅地返回空計畫（不崩潰）
3. LayoutExecutorAgent 能正確處理空 layout_plan
4. ValidatorAgent 在無背景影像時回傳 passed=True（不懲罰）
5. pdca_loop 的 process_slide_with_pdca 在 max_loop 後能正常結束（不無限迴圈）
6. font_size_pt 欄位能正確被 LayoutExecutor 計算並寫入 text_blocks
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image
from lib.agents.base import SlideState, ValidationResult, LayoutPlan
from lib.agents.executor_layout import LayoutExecutorAgent
from lib.agents.validator import ValidatorAgent

PASS = "PASS"
FAIL = "FAIL"


def test_dataclasses_init():
    """測試 1：基礎資料類別初始化"""
    try:
        state = SlideState(page_index=1, page_size=(720.0, 540.0))
        assert state.loop_count == 0
        assert state.text_blocks == []
        assert state.validation_result is None

        vr = ValidationResult(passed=True, residual_score=0.05)
        assert vr.residual_score == 0.05

        lp = LayoutPlan(text_blocks=[{'text': 'hello', 'box_2d': [100, 100, 200, 400]}])
        assert len(lp.text_blocks) == 1

        print(f"[{PASS}] 測試 1：基礎資料類別初始化")
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 1：{e}")
        return False


def test_layout_executor_empty_plan():
    """測試 2：LayoutExecutor 處理空 layout_plan"""
    try:
        agent = LayoutExecutorAgent()
        state = SlideState(page_index=1, page_size=(720.0, 540.0))
        state.layout_plan = None

        result = agent.run(state)
        # 應該優雅跳過，text_blocks 保持空
        assert result.text_blocks == []
        print(f"[{PASS}] 測試 2：LayoutExecutor 空計畫優雅跳過")
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 2：{e}")
        return False


def test_layout_executor_with_plan():
    """測試 3：LayoutExecutor 正確計算 font_size_pt 並寫入 text_blocks"""
    try:
        agent = LayoutExecutorAgent()
        state = SlideState(page_index=1, page_size=(720.0, 540.0))

        # 模擬 Planner 提供的計畫
        state.layout_plan = LayoutPlan(
            text_blocks=[
                {'text': '測試標題', 'box_2d': [50, 50, 150, 900], 'color': '000000'},
                {'text': '內文段落', 'box_2d': [200, 50, 280, 900], 'color': '000000'},
            ],
            suggested_font_sizes=[36.0, 18.0],
            page_size=(720.0, 540.0),
        )

        result = agent.run(state)
        assert len(result.text_blocks) == 2
        assert result.text_blocks[0]['font_size_pt'] == 36.0
        assert result.text_blocks[1]['font_size_pt'] == 18.0
        print(f"[{PASS}] 測試 3：LayoutExecutor 正確計算 font_size_pt")
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 3：{e}")
        return False


def test_validator_no_background():
    """測試 4：Validator 在無背景影像時不懲罰殘影"""
    try:
        agent = ValidatorAgent()
        state = SlideState(page_index=1, page_size=(720.0, 540.0))
        state.background_image = None
        state.text_blocks = []

        result = agent.run(state)
        # 無背景、無文字 → 殘影和版面分數都應為 0，且通過
        assert result.validation_result is not None
        assert result.validation_result.residual_score == 0.0
        assert result.validation_result.layout_score == 0.0
        assert result.validation_result.passed is True
        print(f"[{PASS}] 測試 4：Validator 無背景時不懲罰")
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 4：{e}")
        return False


def test_validator_layout_overflow():
    """測試 5：Validator 能偵測字體溢出版面"""
    try:
        agent = ValidatorAgent(layout_threshold=0.05)
        state = SlideState(page_index=1, page_size=(720.0, 540.0))

        # 製造一個超大字體的 block（box 高度只有 20pt，但字體是 100pt）
        # box_height_rel = (120 - 100) / 1000 = 0.02; slide_h_pt = 7.5 * 72 = 540
        # box_height_pt = 0.02 * 540 = 10.8 pt
        # font_size_pt = 100 → overflow 嚴重
        state.text_blocks = [
            {'text': 'overflow test', 'box_2d': [100, 50, 120, 900], 'font_size_pt': 100.0}
        ]
        state.background_image = None

        result = agent.run(state)
        assert result.validation_result is not None
        # 版面分數應該很高（超出），且未通過
        assert result.validation_result.layout_score > 0.05
        assert result.validation_result.passed is False
        assert 'font_scale' in result.validation_result.retry_hints
        print(
            f"[{PASS}] 測試 5：Validator 偵測字體溢出 "
            f"(layout_score={result.validation_result.layout_score:.3f})"
        )
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 5：{e}")
        return False


def test_font_scale_hint_applied():
    """測試 6：LayoutExecutor 能正確套用 Validator 的 font_scale 建議"""
    try:
        agent = LayoutExecutorAgent()
        state = SlideState(page_index=1, page_size=(720.0, 540.0))

        state.layout_plan = LayoutPlan(
            text_blocks=[{'text': '縮放測試', 'box_2d': [100, 50, 200, 900]}],
            suggested_font_sizes=[40.0],
            page_size=(720.0, 540.0),
        )

        # 模擬 Validator 建議 font_scale = 0.9
        state.validation_result = ValidationResult(
            passed=False,
            retry_hints={'font_scale': 0.9}
        )

        result = agent.run(state)
        expected = round(40.0 * 0.9, 1)  # 36.0
        assert result.text_blocks[0]['font_size_pt'] == expected, \
            f"期待 {expected}，實際 {result.text_blocks[0]['font_size_pt']}"
        print(f"[{PASS}] 測試 6：font_scale 建議套用正確 ({expected} Pt)")
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 6：{e}")
        return False


def test_pdca_max_loop_terminates():
    """測試 7：pdca_loop 在達到 max_loop 後必定結束（不無限迴圈）"""
    try:
        from lib.agents.pdca_loop import process_slide_with_pdca

        # 使用純黑影像（無文字）測試最簡單的情境
        img = Image.new('RGB', (100, 75), color=(200, 200, 200))

        result = process_slide_with_pdca(
            image=img,
            page_size=(720.0, 540.0),
            page_index=99,
            options={
                'max_loop': 2,
                'clean_background': False,  # 跳過 Lama，加快測試速度
            }
        )

        assert 'pdca_loops' in result
        assert result['pdca_loops'] <= 2
        assert 'validation' in result
        print(
            f"[{PASS}] 測試 7：PDCA max_loop 正常終止 "
            f"(實際執行 {result['pdca_loops']} 次)"
        )
        return True
    except Exception as e:
        print(f"[{FAIL}] 測試 7：{e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == '__main__':
    print("=" * 50)
    print("PDCA Loop 整合測試")
    print("=" * 50)

    results = [
        test_dataclasses_init(),
        test_layout_executor_empty_plan(),
        test_layout_executor_with_plan(),
        test_validator_no_background(),
        test_validator_layout_overflow(),
        test_font_scale_hint_applied(),
        test_pdca_max_loop_terminates(),
    ]

    passed = sum(results)
    total = len(results)
    print("=" * 50)
    print(f"測試結果：{passed}/{total} 通過")
    sys.exit(0 if passed == total else 1)
