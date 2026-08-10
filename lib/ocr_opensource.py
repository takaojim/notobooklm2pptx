"""
使用免費開源 OCR 的文字辨識模組
支援：Tesseract OCR 和 EasyOCR
"""

import re
from PIL import Image
import io


def fix_chinese_punctuation(text):
    """
    修正 EasyOCR 對中文標點符號的常見誤讀。
    常見誤讀：句號→0、逗號→單引號、書名號→方括號
    """
    if not text:
        return text

    # 句號：結尾的 0 或 O 若緊接中文字元後
    text = re.sub(
        r'([\u4e00-\u9fff\uff01\uff1f\u3001\uff1b\uff1a\u201c\u201d\u2018\u2019\uff08\uff09\u3010\u3011\u300a\u300b])\s*[0O]\s*$',
        lambda m: m.group(1) + '\u3002', text
    )
    # 行中間的誤讀句號（中文字之間的 0）
    text = re.sub(
        r'([\u4e00-\u9fff])\s*0\s*([\u4e00-\u9fff])',
        lambda m: m.group(1) + '\u3002' + m.group(2), text
    )

    # 逗號：中文字之間的單引號 → ，
    text = re.sub(
        r"([\u4e00-\u9fff])(['\u2018\u2019`])([\u4e00-\u9fff])",
        lambda m: m.group(1) + '\uff0c' + m.group(3), text
    )

    # 書名號/引號：方括號 → 中文引號
    text = re.sub(r'\[', '\u300c', text)
    text = re.sub(r'\]', '\u300d', text)

    # 頓號：中文字之間的斜線 → 、
    text = re.sub(
        r'([\u4e00-\u9fff])/([\u4e00-\u9fff])',
        lambda m: m.group(1) + '\u3001' + m.group(2), text
    )

    return text


def detect_text_style(pil_image, xmin_px, ymin_px, xmax_px, ymax_px):
    """
    從圖片指定像素區域偵測文字樣式（顏色、是否粗體）。

    原理：
    - 測量文字區域內的亮度分布，判斷背景是深色或淺色。
    - 深色背景（如藍色橫幅）→ 文字為白色
    - 淺色背景（如白色投影片）→ 文字為黑色
    - 暗/亮像素密度超過 18% 視為粗體

    回傳:
        (color_hex, is_bold)
    """
    try:
        import numpy as np

        margin = 3
        x1 = max(0, xmin_px + margin)
        y1 = max(0, ymin_px + margin)
        x2 = min(pil_image.width, xmax_px - margin)
        y2 = min(pil_image.height, ymax_px - margin)

        if x2 <= x1 or y2 <= y1:
            return '000000', False

        crop = pil_image.crop((x1, y1, x2, y2)).convert('RGB')
        arr = np.array(crop, dtype=np.float32)
        luminance = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

        # 從周邊估計背景亮度
        bg_lum = luminance.mean()
        try:
            outer = pil_image.crop((
                max(0, xmin_px - 10), max(0, ymin_px - 10),
                min(pil_image.width, xmax_px + 10), min(pil_image.height, ymax_px + 10)
            )).convert('RGB')
            outer_arr = np.array(outer, dtype=np.float32)
            outer_lum = (0.299 * outer_arr[:, :, 0] +
                         0.587 * outer_arr[:, :, 1] +
                         0.114 * outer_arr[:, :, 2])
            bg_lum = outer_lum.mean()
        except Exception:
            pass

        if bg_lum < 100:  # 深色背景 → 白字
            color_hex = 'FFFFFF'
            light_ratio = (luminance > 180).sum() / luminance.size
            is_bold = bool(light_ratio > 0.18)
        else:  # 淺色背景 → 黑字
            color_hex = '000000'
            dark_ratio = (luminance < 100).sum() / luminance.size
            is_bold = bool(dark_ratio > 0.18)

        return color_hex, is_bold

    except Exception:
        return '000000', False


def extract_text_with_tesseract(pil_image):
    """
    使用 Tesseract OCR 進行文字辨識
    """
    try:
        import pytesseract

        # 辨識中英文
        text = pytesseract.image_to_string(pil_image, lang='chi_tra+eng')

        # 取得詳細資訊（包含位置）
        data = pytesseract.image_to_data(pil_image, lang='chi_tra+eng', output_type=pytesseract.Output.DICT)

        # 轉換為我們的格式
        text_blocks = []
        n_boxes = len(data['text'])
        img_width, img_height = pil_image.size

        for i in range(n_boxes):
            if int(data['conf'][i]) > 30:  # 信心度過濾
                text = data['text'][i].strip()
                if text:
                    x = data['left'][i]
                    y = data['top'][i]
                    w = data['width'][i]
                    h = data['height'][i]

                    xmin = int((x / img_width) * 1000)
                    ymin = int((y / img_height) * 1000)
                    xmax = int(((x + w) / img_width) * 1000)
                    ymax = int(((y + h) / img_height) * 1000)

                    clean_text = fix_chinese_punctuation(text)
                    color_hex, is_bold = detect_text_style(pil_image, x, y, x + w, y + h)

                    text_blocks.append({
                        'text': clean_text,
                        'box_2d': [ymin, xmin, ymax, xmax],
                        'font_size': h,
                        'is_bold': is_bold,
                        'align': 'left',
                        'color': color_hex
                    })

        return text_blocks

    except ImportError:
        print("  [錯誤] 未安裝 pytesseract。請執行: pip install pytesseract")
        print("  並下載 Tesseract: https://github.com/UB-Mannheim/tesseract/wiki")
        return []
    except Exception as e:
        print(f"  [錯誤] Tesseract OCR 失敗: {e}")
        return []

# Global cache for EasyOCR reader
_easyocr_reader = None

def get_easyocr_reader():
    global _easyocr_reader
    if _easyocr_reader is None:
        import easyocr
        from lib.config import MODELS_DIR
        try:
            _easyocr_reader = easyocr.Reader(['ch_tra', 'en'], gpu=False, model_storage_directory=MODELS_DIR, download_enabled=False)
        except Exception as e:
            print(f"  [EasyOCR] 本地模型未就緒，嘗試下載: {e}")
            try:
                _easyocr_reader = easyocr.Reader(['ch_tra', 'en'], gpu=False, model_storage_directory=MODELS_DIR, download_enabled=True)
            except Exception as download_e:
                print(f"  [EasyOCR Init Error] {download_e}")
                raise download_e
    return _easyocr_reader

def _merge_easyocr_results(results, x_threshold=30, y_threshold=10):
    """
    將 EasyOCR 的原始結果進行行內合併。
    """
    if not results:
        return []

    def get_center_y(bbox):
        return sum(p[1] for p in bbox) / 4

    sorted_results = sorted(results, key=lambda r: (get_center_y(r[0]), r[0][0][0]))

    merged = []
    for bbox, text, conf in sorted_results:
        if not merged:
            merged.append([bbox, text, conf])
            continue

        last_bbox, last_text, last_conf = merged[-1]

        last_cy = sum(p[1] for p in last_bbox) / 4
        curr_cy = sum(p[1] for p in bbox) / 4

        last_right = max(p[0] for p in last_bbox)
        curr_left = min(p[0] for p in bbox)

        if abs(curr_cy - last_cy) < y_threshold and (curr_left - last_right) < x_threshold:
            merged[-1][1] = last_text + " " + text
            all_x = [p[0] for p in last_bbox] + [p[0] for p in bbox]
            all_y = [p[1] for p in last_bbox] + [p[1] for p in bbox]
            new_bbox = [
                [min(all_x), min(all_y)],
                [max(all_x), min(all_y)],
                [max(all_x), max(all_y)],
                [min(all_x), max(all_y)]
            ]
            merged[-1][0] = new_bbox
            merged[-1][2] = (last_conf + conf) / 2
        else:
            merged.append([bbox, text, conf])

    return merged

def extract_text_with_easyocr(pil_image, min_confidence=0.3):
    """
    使用 EasyOCR 進行文字辨識。

    恢復 V1.0 設計：不合併文字塊（合併後遮罩面積暴增，導致 LaMa 灰影）。
    保留 V1.1 新增的品質改善：中文標點修正、文字顏色偵測、粗體偵測。
    """
    try:
        import numpy as np

        reader = get_easyocr_reader()
        rgb_image = pil_image.convert('RGB')
        img_array = np.array(rgb_image, dtype=np.uint8)
        # V1.0：使用原始結果，不合併，確保遮罩小而精確
        results = reader.readtext(img_array)

        text_blocks = []
        img_width, img_height = pil_image.size

        for (bbox, text, confidence) in results:
            if confidence > min_confidence:
                x_coords = [point[0] for point in bbox]
                y_coords = [point[1] for point in bbox]

                xmin = int((min(x_coords) / img_width) * 1000)
                ymin = int((min(y_coords) / img_height) * 1000)
                xmax = int((max(x_coords) / img_width) * 1000)
                ymax = int((max(y_coords) / img_height) * 1000)

                height = max(y_coords) - min(y_coords)

                clean_text = fix_chinese_punctuation(text)

                xmin_px = int(min(x_coords))
                ymin_px = int(min(y_coords))
                xmax_px = int(max(x_coords))
                ymax_px = int(max(y_coords))
                color_hex, is_bold = detect_text_style(
                    pil_image, xmin_px, ymin_px, xmax_px, ymax_px
                )

                text_blocks.append({
                    'text': clean_text,
                    'box_2d': [ymin, xmin, ymax, xmax],
                    'font_size': int(height * 0.8),
                    'is_bold': is_bold,
                    'align': 'left',
                    'color': color_hex
                })

        return text_blocks

    except Exception as e:
        print(f"  [錯誤] EasyOCR 失敗: {e}")
        return []

def extract_text_opensource(pil_image, engine='tesseract', min_confidence=0.3):
    """
    使用開源 OCR 工具進行文字辨識

    Args:
        pil_image: PIL Image 物件
        engine: 'tesseract' 或 'easyocr'
        min_confidence: 最低信心度門檣（欲產生 Lama 遮罩時建議傳入 0.1）

    Returns:
        文字區塊列表
    """
    if engine == 'tesseract':
        return extract_text_with_tesseract(pil_image)
    elif engine == 'easyocr':
        return extract_text_with_easyocr(pil_image, min_confidence=min_confidence)
    else:
        print(f"  [錯誤] 不支援的引擎: {engine}")
        return []
