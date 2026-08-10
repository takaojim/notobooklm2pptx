"""
PPTX 產生模組
支援橫式 / 直式投影片自動偵測，
若同一批投影片中包含混合方向，依方案 A 分割輸出為多個 .pptx 檔案。
"""

import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

from lib.config import get_slide_dimensions, is_portrait



SIMPLIFIED_TO_TRADITIONAL = str.maketrans({
    '国': '國', '体': '體', '划': '劃', '画': '畫', '图': '圖',
    '设': '設', '计': '計', '标': '標', '注': '註', '维': '維', '质': '質',
    '产': '產', '查': '查', '关': '關', '检': '檢', '测': '測', '视': '視',
    '觉': '覺', '极': '極', '速': '速', '构': '構', '通': '通', '统': '統',
    '动': '動', '进': '進', '处': '處', '理': '理', '变': '變', '数': '數',
    '应': '應', '用': '用', '现': '現', '场': '場', '项': '項', '目': '目',
    '员': '員', '单': '單', '位': '位', '线': '線', '点': '點', '长': '長',
    '宽': '寬', '高': '高', '阶': '階', '段': '段', '层': '層', '样': '樣',
    '本': '本', '书': '書', '面': '面', '选': '選', '择': '擇', '开': '開',
    '门': '門', '窗': '窗', '墙': '牆', '楼': '樓', '梯': '梯', '规': '規',
    '范': '範', '准': '準', '确': '確', '认': '認', '证': '證', '报': '報',
    '告': '告', '总': '總', '结': '結', '务': '務', '实': '實', '导': '導',
    '入': '入', '强': '強', '化': '化', '优': '優', '适': '適', '合': '合',
    '联': '聯', '网': '網', '络': '絡', '资': '資', '源': '源', '料': '料',
    '库': '庫', '储': '儲', '存': '存', '环': '環', '境': '境', '艺': '藝',
    '术': '術', '双': '雙', '重': '重', '创': '創', '造': '造', '建': '建',
    '筑': '築', '级': '級', '别': '別', '类': '類', '型': '型', '组': '組',
    '织': '織', '架': '架', '简': '簡', '介': '介', '说': '說', '明': '明',
    '显': '顯', '示': '示', '签': '籤', '记': '記', '录': '錄', '备': '備',
    '份': '份', '发': '發', '布': '布', '展': '展', '维': '維', '护': '護',
    '权': '權', '限': '限', '执': '執', '行': '行', '运': '運', '转': '轉',
})


def to_traditional_chinese(text: str) -> str:
    """將簡體字與常見詞庫強制轉換為繁體中文 (zh-TW)。"""
    if not text:
        return ""
    return text.translate(SIMPLIFIED_TO_TRADITIONAL)


def _build_presentation(slides_subset, slide_w_inches, slide_h_inches):
    """
    建立單一 Presentation 物件，包含 slides_subset 中所有頁面。
    slide_w_inches / slide_h_inches 為本份簡報統一使用的尺寸。
    """
    prs = Presentation()
    prs.slide_width = Inches(slide_w_inches)
    prs.slide_height = Inches(slide_h_inches)
    blank_layout = prs.slide_layouts[6]

    slide_h_pt = slide_h_inches * 72  # 換算為 points，供字型大小計算使用

    for slide_data in slides_subset:
        slide = prs.slides.add_slide(blank_layout)

        # 1. 背景圖片
        if slide_data.get('background_image'):
            try:
                slide.shapes.add_picture(
                    slide_data['background_image'],
                    0, 0,
                    prs.slide_width, prs.slide_height
                )
            except Exception as e:
                print(f"  [pptx_generator] 背景圖片加入失敗: {e}")

        # 2. 文字區塊
        for block in slide_data.get('text_blocks', []):
            raw_text = block.get('text', '')
            if not raw_text.strip():
                continue
            text = to_traditional_chinese(raw_text)

            # box_2d: [ymin, xmin, ymax, xmax]，座標比例 0-1000
            ymin, xmin, ymax, xmax = block.get('box_2d', [0, 0, 0, 0])

            left   = (xmin / 1000) * prs.slide_width
            top    = (ymin / 1000) * prs.slide_height
            raw_w  = ((xmax - xmin) / 1000) * prs.slide_width
            # 擴展寬度緩衝 (+30%)，防止文字框預設邊距擠壓導致文字過早折行與上下重疊
            width  = min(prs.slide_width - left, raw_w * 1.30)
            height = ((ymax - ymin) / 1000) * prs.slide_height

            textbox = slide.shapes.add_textbox(left, top, width, height)
            tf = textbox.text_frame
            tf.word_wrap = True
            tf.margin_left = Inches(0.05)
            tf.margin_right = Inches(0.05)
            tf.margin_top = Inches(0)
            tf.margin_bottom = Inches(0)

            # 處理多行文字 (\n) 情況：逐行填入段落並全套套用樣式
            lines = [l for l in text.split('\n')]
            if not lines:
                continue

            # 計算該區塊的目標字體大小
            if 'font_size_pt' in block:
                calculated_size = int(round(block['font_size_pt']))
            else:
                box_height_rel = (ymax - ymin) / 1000
                calculated_size = int(box_height_rel * slide_h_pt * 0.90)
            calculated_size = max(8, min(120, calculated_size))

            color_hex = block.get('color', '000000').replace('#', '')
            try:
                rgb_color = RGBColor.from_string(color_hex)
            except Exception:
                rgb_color = RGBColor(0, 0, 0)

            is_bold = block.get('is_bold', False)
            align = block.get('align', 'left').lower()
            if 'center' in align:
                align_type = PP_ALIGN.CENTER
            elif 'right' in align:
                align_type = PP_ALIGN.RIGHT
            else:
                align_type = PP_ALIGN.LEFT

            for idx, line_str in enumerate(lines):
                p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
                p.text = line_str
                p.font.size = Pt(calculated_size)
                p.font.bold = is_bold
                p.font.color.rgb = rgb_color
                p.alignment = align_type
                p.space_after = Pt(calculated_size * 0.3)  # 段落後適度間距

    return prs


def create_pptx(slides_data, output_file):
    """
    將投影片資料輸出為 PPTX 檔案。

    若 slides_data 中包含混合方向（橫式 + 直式），
    依方案 A 分割為多個 .pptx 檔案：
      - {base}_landscape.pptx（橫式頁面）
      - {base}_portrait.pptx（直式頁面）
    若只有單一方向，直接輸出為 output_file。

    每個 slide_data dict 可包含：
      - background_image: BytesIO 或檔案路徑（選填）
      - text_blocks: OCR 區塊列表（選填）
      - page_size: (width_pt, height_pt)（選填，未提供時預設為橫式）

    回傳：實際儲存的檔案路徑列表。
    """
    # 為每頁決定方向
    orientations = []
    for sd in slides_data:
        pw, ph = sd.get('page_size', (1, 0))  # 預設寬 > 高 = 橫式
        orientations.append('portrait' if is_portrait(pw, ph) else 'landscape')

    unique_orientations = set(orientations)

    if len(unique_orientations) == 1:
        # 單一方向：直接輸出
        orientation = unique_orientations.pop()
        pw, ph = slides_data[0].get('page_size', (1, 0))
        slide_w, slide_h = get_slide_dimensions(pw, ph)
        prs = _build_presentation(slides_data, slide_w, slide_h)
        prs.save(output_file)
        print(f"PPTX 已儲存: {output_file}")
        return [output_file]

    else:
        # 混合方向：分割輸出（方案 A）
        print("  [pptx_generator] 偵測到混合方向頁面，將分割輸出多個 PPTX 檔案")
        base, ext = os.path.splitext(output_file)
        saved_files = []

        for orientation in ('landscape', 'portrait'):
            subset = [
                sd for sd, o in zip(slides_data, orientations)
                if o == orientation
            ]
            if not subset:
                continue

            pw, ph = subset[0].get('page_size', (1, 0))
            slide_w, slide_h = get_slide_dimensions(pw, ph)
            prs = _build_presentation(subset, slide_w, slide_h)

            label = '橫式' if orientation == 'landscape' else '直式'
            out_path = f"{base}_{orientation}{ext}"
            prs.save(out_path)
            print(f"PPTX 已儲存 ({label}，共 {len(subset)} 頁): {out_path}")
            saved_files.append(out_path)

        return saved_files
