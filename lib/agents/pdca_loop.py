"""
PDCA 品質迴圈向下相容導向檔。

已全面升級為 Self-Correcting Loop (自主校正品質重構迴圈)。
本模組提供別名對接，確保向下相容性。
"""

from lib.agents.self_correcting_loop import (
    process_slide_with_self_correction,
    process_all_slides,
    process_slide_with_pdca,
)
