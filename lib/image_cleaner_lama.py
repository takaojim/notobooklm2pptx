"""
使用 Lama Cleaner (IOPaint) 進行圖片清理
恢復 V1.0 (b43df195) 設計：小遮罩、無合併、無形態學運算
"""

from PIL import Image, ImageDraw
import numpy as np
import io
import lib.config


def create_text_mask_from_ocr(pil_image, text_blocks, expand_pixels=12):
    """
    根據 OCR 結果建立文字遮罩。
    使用 expand_pixels 擴展與 cv2.dilate 確保無漏洞覆蓋文字筆劃邊緣。
    """
    import cv2

    mask = Image.new('L', pil_image.size, 0)
    draw = ImageDraw.Draw(mask)

    img_width, img_height = pil_image.size

    for block in text_blocks:
        if 'box_2d' in block:
            box = block['box_2d']

            ymin = int((box[0] / 1000) * img_height)
            xmin = int((box[1] / 1000) * img_width)
            ymax = int((box[2] / 1000) * img_height)
            xmax = int((box[3] / 1000) * img_width)

            ymin = max(0, ymin - expand_pixels)
            xmin = max(0, xmin - expand_pixels)
            ymax = min(img_height, ymax + expand_pixels)
            xmax = min(img_width, xmax + expand_pixels)

            draw.rectangle([xmin, ymin, xmax, ymax], fill=255)

    # 進行適度膨脹與水平長形連通膨脹，防止標題後半段或細微筆劃殘留
    mask_np = np.array(mask)

    if expand_pixels > 25:
        # 動態連鎖膨脹：當迴圈要求更大擴展時，採用大核閉合運算將同行/同區域文字連成完整大方框
        kernel_large = cv2.getStructuringElement(cv2.MORPH_RECT, (expand_pixels, int(expand_pixels * 0.8)))
        mask_dilated = cv2.morphologyEx(mask_np, cv2.MORPH_CLOSE, kernel_large, iterations=1)
        mask_dilated = cv2.dilate(mask_dilated, kernel_large, iterations=1)
    else:
        # 一般筆劃膨脹
        kernel_gen = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        mask_dilated = cv2.dilate(mask_np, kernel_gen, iterations=1)
        # 水平長形膨脹 (適度 15x5 膨脹，保護卡片背景與外框線條)
        kernel_horiz = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 5))
        mask_dilated = cv2.dilate(mask_dilated, kernel_horiz, iterations=1)

    return Image.fromarray(mask_dilated)


# Global cache for Lama models
_lama_models = {}
_failed_models = set()


def get_lama_model(model_name):
    global _lama_models, _failed_models

    if model_name in _failed_models:
        return None

    if model_name not in _lama_models:
        try:
            from iopaint.model_manager import ModelManager

            print(f"  [Lama] 正在載入模型: {model_name}...")

            try:
                _lama_models[model_name] = ModelManager(name=model_name, device="cpu")
            except Exception as e:
                if model_name == 'lama':
                    print(f"  [Lama] ModelManager 失敗，嘗試直接載入: {e}")
                    try:
                        from iopaint.model.lama import LaMa

                        class LaMaWrapper:
                            def __init__(self):
                                self.model = LaMa(device="cpu")

                            def __call__(self, image, mask, config):
                                return self.model.forward(image, mask, config)

                        _lama_models[model_name] = LaMaWrapper()
                        print("  [Lama] 直接載入成功！")
                    except Exception as direct_e:
                        print(f"  [Lama] 直接載入也失敗: {direct_e}")
                        raise e
                else:
                    raise e

        except Exception as e:
            print(f"  [Lama] 模型載入失敗: {e}")
            _failed_models.add(model_name)
            return None

    return _lama_models[model_name]


def clean_image_with_lama(pil_image, mask, model_name='lama'):
    """
    使用 Lama Cleaner 移除圖片中的文字。

    恢復 V1.0 (b43df195) 設定：
    - HDStrategy.ORIGINAL
    - resize_limit=512（輕量，LaMa 工作量小）
    - crop_margin=32
    """
    global _failed_models

    if model_name in _failed_models and model_name != 'cv2':
        return _fallback_cv2_inpaint(pil_image, mask)

    try:
        from iopaint.schema import InpaintRequest, HDStrategy

        model = get_lama_model(model_name)
        if model is None:
            raise RuntimeError(f"無法載入模型: {model_name}")

        image_np = np.array(pil_image)
        mask_np = np.array(mask)

        # V1.0 原始設定
        config = InpaintRequest(
            hd_strategy=HDStrategy.ORIGINAL,
            hd_strategy_crop_margin=32,
            hd_strategy_crop_trigger_size=512,
            hd_strategy_resize_limit=512,
        )

        import cv2
        result_np = model(image_np, mask_np, config)

        # IOPaint model returns BGR image numpy array, convert to RGB for PIL Image
        if isinstance(result_np, np.ndarray) and len(result_np.shape) == 3 and result_np.shape[2] == 3:
            result_np = cv2.cvtColor(result_np, cv2.COLOR_BGR2RGB)

        return Image.fromarray(result_np)

    except ImportError:
        print("  [錯誤] 未安裝 iopaint。切換至 OpenCV 備援模式...")
        return _fallback_cv2_inpaint(pil_image, mask)
    except Exception as e:
        if model_name not in _failed_models:
            print(f"  [錯誤] Lama Cleaner 失敗: {e}")
            print("  [提示] 切換至 OpenCV 備援模式...")
        return _fallback_cv2_inpaint(pil_image, mask)


def _fallback_cv2_inpaint(pil_image, mask):
    """OpenCV Inpainting 備援（當 Lama 不可用時）。"""
    try:
        import cv2
        rgb_img = pil_image.convert('RGB')
        image_np = np.array(rgb_img, dtype=np.uint8)
        mask_np = np.array(mask, dtype=np.uint8)
        img_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
        result_bgr = cv2.inpaint(img_bgr, mask_np, 7, cv2.INPAINT_TELEA)
        print("  [cv2] OpenCV Inpainting 完成")
        return Image.fromarray(cv2.cvtColor(result_bgr, cv2.COLOR_BGR2RGB))
    except Exception as e:
        print(f"  [cv2] OpenCV 備援也失敗: {e}")
        return None


def clean_image_lama_auto(pil_image, ocr_engine='easyocr', model_name='lama',
                           expand_pixels=None, mask_min_confidence=None):
    """
    自動偵測文字並使用 Lama Cleaner 清理。

    恢復 V1.0 流程：
    1. OCR 偵測（原始結果，不合併）
    2. 建立小遮罩（expand=5，無形態學）
    3. LaMa ORIGINAL 策略修復
    """
    if expand_pixels is None:
        expand_pixels = lib.config.DEFAULT_MASK_EXPAND_PIXELS
    if mask_min_confidence is None:
        mask_min_confidence = lib.config.DEFAULT_MASK_MIN_CONFIDENCE

    try:
        print(f"  [1/3] OCR 偵測文字位置...")
        from lib.ocr_opensource import extract_text_opensource

        text_blocks = extract_text_opensource(
            pil_image, engine=ocr_engine, min_confidence=mask_min_confidence
        )

        if not text_blocks:
            print("  [警告] 未偵測到文字，返回原圖")
            return pil_image

        print(f"  [OCR] 偵測到 {len(text_blocks)} 個文字區塊")

        print("  [2/3] 建立文字遮罩（V1.0 小遮罩模式）...")
        mask = create_text_mask_from_ocr(pil_image, text_blocks, expand_pixels)

        print("  [3/3] Lama Cleaner 修復...")
        result = clean_image_with_lama(pil_image, mask, model_name)

        return result if result else pil_image

    except Exception as e:
        print(f"  [錯誤] 自動清理失敗: {e}")
        import traceback
        traceback.print_exc()
        return None
