import flet as ft
import os
import sys
import io
import logging
import threading
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from lib import imghdr_compat
from lib import config

logging.basicConfig(
    filename='app_error.log',
    level=logging.ERROR,
    format='%(asctime)s - %(levelname)s - %(message)s'
)


def main(page: ft.Page):
    page.title = "NotebookLM 轉 PPTX（視窗版）v2.0"
    page.window_width = 800
    page.window_height = 620
    page.scroll = "auto"
    page.theme_mode = ft.ThemeMode.LIGHT

    page.add(ft.Text("v2.0 多 AI 引擎自主校正版", color="blue700", size=14, weight="bold"))

    # --- 環境檢查 ---
    models_missing = []
    required_models = ["chinese.pth", "craft_mlt_25k.pth"] # 核心模型
    for m in required_models:
        if not os.path.exists(os.path.join(config.MODELS_DIR, m)):
            models_missing.append(m)
    
    if models_missing:
        # 顯示警告引導用戶，但不一定要強行關閉程式 (可能用戶有網路會自動下載)
        warning_msg = f"注意：模型資料夾似乎缺少必要檔案 ({', '.join(models_missing)})。首次執行轉換時將會嘗試自動下載 (約需數百 MB)，請確保網路連線。"
        page.add(ft.Container(
            content=ft.Text(warning_msg, color="orange800", size=13),
            bgcolor="amber100",
            padding=10,
            border_radius=5
        ))

    status_text = ft.Text("請選擇 PDF 或圖片檔案以開始...", size=16)
    progress_bar = ft.ProgressBar(width=600, visible=False)
    log_column = ft.ListView(auto_scroll=True, height=200, spacing=2)

    def log(msg, color="black"):
        if len(log_column.controls) > 100:
            log_column.controls.pop(0)
        log_column.controls.append(ft.Text(msg, color=color, size=12))
        try:
            log_column.update()
        except Exception:
            try:
                page.update()
            except Exception:
                pass

        if color == "red":
            logging.error(msg)
        else:
            logging.info(msg)

    # 註冊 Agent 日誌回呼重導向至 GUI 視窗
    from lib.agents.base import set_log_callback
    def agent_log_bridge(msg, level="info"):
        color_map = {
            "info": "blueGrey800",
            "warning": "orange800",
            "error": "red800",
            "debug": "grey"
        }
        log(msg, color=color_map.get(level, "black"))
    set_log_callback(agent_log_bridge)

    def run_conversion(images, page_sizes, output_base, expand_pixels=10, mask_min_conf=0.15, use_pdca=True):
        """核心轉換流程，供 PDF 與圖片路徑共用"""
        import time
        from datetime import datetime
        from lib.image_cleaner_lama import clean_image_lama_auto
        from lib.ocr_opensource import extract_text_opensource
        from lib.pptx_generator import create_pptx
        from lib.agents.pdca_loop import process_slide_with_pdca

        start_time = time.time()
        slides_data = []
        total_pages = len(images)

        if use_pdca:
            try:
                log("啟動自主校正品質重構 (含 Planner 戰略總指揮)...", "purple")
                pdca_options = {
                    'max_loop': 10,
                    'ocr_engine': 'easyocr',
                    'lama_model': 'lama',
                    'expand_pixels': expand_pixels,
                    'clean_background': True,
                }
                from lib.agents.pdca_loop import process_all_slides
                slides_data = process_all_slides(
                    images=images,
                    page_sizes=page_sizes,
                    options=pdca_options,
                )
                for i, slide_result in enumerate(slides_data):
                    page_num = i + 1
                    v = slide_result.get('validation')
                    loops = slide_result.get('pdca_loops', 1)
                    if v:
                        status = "通過" if v.passed else "未通過（以最後結果輸出）"
                        log(f"  [{page_num}] {loops} 次迴圈完成，驗收: {status} (殘影={v.residual_score:.3f} 版面={v.layout_score:.3f})", "green" if v.passed else "orange")
                    else:
                        log(f"  [{page_num}] 處理完成 (執行 {loops} 次)", "green")
            except Exception as err:
                log(f"自主校正處理錯誤: {err}", "red")
                slides_data = [{'page_size': ps, 'text_blocks': []} for ps in page_sizes]
        else:
            for i, img in enumerate(images):
                page_num = i + 1
                log(f"正在處理第 {page_num}/{total_pages} 頁...", "blue")
            else:
                slide_info = {'page_size': page_sizes[i]}
                try:
                    log(f"  [{page_num}] 正在生成去文字背景 (Lama Cleaner)...", "purple")
                    bg_image = clean_image_lama_auto(
                        img, 
                        ocr_engine='easyocr', 
                        model_name='lama',
                        expand_pixels=expand_pixels,
                        mask_min_confidence=mask_min_conf  # 遮罩用 OCR（建議 0.1 以下）
                    )
                    if bg_image:
                        bg_stream = io.BytesIO()
                        bg_image.save(bg_stream, format="PNG")
                        bg_stream.seek(0)
                        slide_info['background_image'] = bg_stream
                        log(f"  [{page_num}] 背景生成完成", "green")
                    else:
                        log(f"  [{page_num}] 背景生成失敗，使用白底", "orange")
                except Exception as err:
                    log(f"  [{page_num}] 背景錯誤: {err}", "red")

                try:
                    log(f"  [{page_num}] 正在辨識文字 (EasyOCR)...", "orange")
                    # 使用使用者設定的門檻進行辨識（避免門檻過高導致 0 文字區塊）
                    text_blocks = extract_text_opensource(img, engine='easyocr', min_confidence=mask_min_conf)
                    slide_info['text_blocks'] = text_blocks
                    log(f"  [{page_num}] 辨識出 {len(text_blocks)} 個文字區塊", "green")
                except Exception as err:
                    log(f"  [{page_num}] OCR 錯誤: {err}", "red")
                    slide_info['text_blocks'] = []

                slides_data.append(slide_info)

            progress_bar.value = page_num / total_pages
            page.update()

        end_time = time.time()
        duration = end_time - start_time
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        
        from lib.config import get_output_path
        # 檔名加註完成時間 (yyyyMMdd_HHmm)
        output_filename = f"({timestamp})_{output_base}_converted.pptx"
        output_path = get_output_path(output_filename)
        
        saved = create_pptx(slides_data, output_path)
        
        duration_str = f"{int(duration // 60)} 分 {int(duration % 60)} 秒" if duration > 60 else f"{duration:.1f} 秒"
        
        for p in saved:
            log(f"完成！總耗時: {duration_str}", "green")
            log(f"檔案已儲存為：{p}", "green")
            status_text.value = f"完成 ({duration_str})！{os.path.basename(p)}"

        page.snack_bar = ft.SnackBar(ft.Text(f"轉換完成！耗時 {duration_str}，共產生 {len(saved)} 個檔案"))
        page.snack_bar.open = True

    def process_file(file_path, source_type):
        """在背景執行緒中處理單一 PDF 或圖片來源"""
        status_text.value = f"正在處理: {os.path.basename(file_path)}"
        progress_bar.visible = True
        pick_pdf_button.disabled = True
        pick_image_button.disabled = True
        page.update()

        def run_task():
            try:
                if source_type == 'pdf':
                    log(f"開始解析 PDF: {file_path}", "blue")
                    from lib.pdf_processor import pdf_to_images
                    images, page_sizes = pdf_to_images(file_path)
                    log(f"成功解析 {len(images)} 頁", "green")
                    output_base = os.path.splitext(os.path.basename(file_path))[0]
                else:
                    log(f"載入圖片: {file_path}", "blue")
                    from lib.image_processor import collect_images_from_paths, images_to_slides, SUPPORTED_EXTENSIONS
                    image_paths = collect_images_from_paths([file_path])
                    if not image_paths:
                        log(f"未找到支援的圖片（{', '.join(SUPPORTED_EXTENSIONS)}）", "red")
                        return
                    images, page_sizes = images_to_slides(image_paths)
                    log(f"成功載入 {len(images)} 張圖片", "green")
                    output_base = os.path.splitext(os.path.basename(file_path))[0] or "images"

                try:
                    expand_px = int(expand_pixels_input.value)
                except ValueError:
                    expand_px = config.DEFAULT_MASK_EXPAND_PIXELS
                try:
                    mask_conf = float(mask_conf_input.value)
                except ValueError:
                    mask_conf = config.DEFAULT_MASK_MIN_CONFIDENCE

                use_pdca_val = bool(pdca_checkbox.value)
                run_conversion(images, page_sizes, output_base, expand_px, mask_conf, use_pdca=use_pdca_val)

            except Exception as ex:
                log(f"發生未預期的錯誤: {ex}", "red")
                status_text.value = "處理失敗"
                logging.exception("Unexpected error in run_task")
            finally:
                progress_bar.visible = False
                pick_pdf_button.disabled = False
                pick_image_button.disabled = False
                page.update()

        threading.Thread(target=run_task).start()

    # --- PDF 選擇 ---
    def pick_pdf_click(e):
        def _run_pick_pdf():
            try:
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes('-topmost', True)
                file_path = filedialog.askopenfilename(
                    title="選擇 PDF 檔案",
                    filetypes=[("PDF Files", "*.pdf")]
                )
                root.destroy()
                if file_path:
                    process_file(file_path, 'pdf')
            except Exception as ex:
                log(f"開啟 PDF 對話框失敗: {ex}", "red")
        
        threading.Thread(target=_run_pick_pdf).start()

    # --- 圖片選擇（資料夾或多選圖片）---
    def pick_image_click(e):
        choice = ft.AlertDialog(
            modal=True,
            title=ft.Text("圖片來源"),
            content=ft.Text("要選取整個資料夾，還是個別圖片檔案？"),
            actions=[
                ft.TextButton("選擇資料夾", on_click=lambda _: _pick_folder()),
                ft.TextButton("選擇圖片檔案", on_click=lambda _: _pick_images()),
            ],
        )

        def _pick_folder():
            choice.open = False
            page.update()
            
            def _run_pick_folder():
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes('-topmost', True)
                    folder = filedialog.askdirectory(title="選擇包含圖片的資料夾")
                    root.destroy()
                    if folder:
                        process_file(folder, 'image')
                except Exception as ex:
                    log(f"開啟資料夾對話框失敗: {ex}", "red")
            
            threading.Thread(target=_run_pick_folder).start()

        def _pick_images():
            choice.open = False
            page.update()
            
            def _run_pick_images():
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    from lib.image_processor import SUPPORTED_EXTENSIONS
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes('-topmost', True)
                    ext_str = " ".join(f"*.{ex.lstrip('.')}" for ex in SUPPORTED_EXTENSIONS)
                    files = filedialog.askopenfilenames(
                        title="選擇圖片檔案（可多選）",
                        filetypes=[("圖片檔案", ext_str)]
                    )
                    root.destroy()
                    if files:
                        image_paths = sorted(list(files), key=lambda x: os.path.basename(x).lower())
                        _run_image_paths(image_paths)
                except Exception as ex:
                    log(f"開啟圖片對話框失敗: {ex}", "red")
            
            threading.Thread(target=_run_pick_images).start()

        if hasattr(page, 'show_dialog'):
            page.show_dialog(choice)
        elif hasattr(page, 'open'):
            page.open(choice)
        else:
            page.overlay.append(choice)
            choice.open = True
            page.update()

    def _run_image_paths(image_paths):
        """直接以圖片路徑清單啟動轉換（略過資料夾收集步驟）"""
        status_text.value = f"正在處理 {len(image_paths)} 張圖片..."
        progress_bar.visible = True
        pick_pdf_button.disabled = True
        pick_image_button.disabled = True
        page.update()

        def run_task():
            try:
                log(f"載入 {len(image_paths)} 張圖片", "blue")
                from lib.image_processor import images_to_slides
                images, page_sizes = images_to_slides(image_paths)
                log(f"成功載入 {len(images)} 張圖片", "green")
                output_base = os.path.splitext(os.path.basename(image_paths[0]))[0] + "_batch"
                
                try:
                    expand_px = int(expand_pixels_input.value)
                except ValueError:
                    expand_px = config.DEFAULT_MASK_EXPAND_PIXELS
                try:
                    mask_conf = float(mask_conf_input.value)
                except ValueError:
                    mask_conf = config.DEFAULT_MASK_MIN_CONFIDENCE
                    
                use_pdca_val = bool(pdca_checkbox.value)
                run_conversion(images, page_sizes, output_base, expand_px, mask_conf, use_pdca=use_pdca_val)
            except Exception as ex:
                log(f"發生未預期的錯誤: {ex}", "red")
                status_text.value = "處理失敗"
                logging.exception("Unexpected error in _run_image_paths")
            finally:
                progress_bar.visible = False
                pick_pdf_button.disabled = False
                pick_image_button.disabled = False
                page.update()

        threading.Thread(target=run_task).start()

    pick_pdf_button = ft.ElevatedButton("選擇 PDF 檔案", on_click=pick_pdf_click)
    pick_image_button = ft.ElevatedButton(
        "選擇圖片（PNG / JPG ...）",
        on_click=pick_image_click,
        style=ft.ButtonStyle(bgcolor=ft.Colors.TEAL_400, color=ft.Colors.WHITE)
    )

    # 進階設定區塊
    pdca_checkbox = ft.Checkbox(label="啟用「自主校正品質重構」模式 (Self-Correcting Loop - 多 Agent 忠實度驗證)", value=True)
    expand_pixels_input = ft.TextField(label="遮罩擴展 px", value=str(config.DEFAULT_MASK_EXPAND_PIXELS), width=150, height=40, text_size=12)
    mask_conf_input = ft.TextField(label="遮罩 OCR 門檻", value=str(config.DEFAULT_MASK_MIN_CONFIDENCE), width=150, height=40, text_size=12)

    advanced_explanation = ft.Column([
        ft.Text("【進階設定說明】", weight="bold", size=13, color="blueGrey700"),
        ft.Text("擴展 px (預設 15)：控制抹除範圍。去字後如有殘影請增加 (如 20)，若背景被吃掉太多請降低 (如 5)。", size=12, color="grey700"),
        ft.Text("OCR 門檻 (預設 0.05)：偵測文字敏感度。若淺色浮水印沒被清掉，請降低此值。", size=12, color="grey700"),
    ], spacing=2)

    advanced_settings = ft.Container(
        content=ft.Column([
            ft.Row([expand_pixels_input, mask_conf_input], alignment="center", spacing=20),
            advanced_explanation
        ], horizontal_alignment="center", spacing=10),
        visible=False,
        padding=10,
        bgcolor="#f4f6f8",
        border_radius=8,
        margin=ft.Margin.only(top=10, bottom=10)
    )

    def toggle_advanced(e):
        advanced_settings.visible = not advanced_settings.visible
        toggle_advanced_btn.text = "隱藏進階參數" if advanced_settings.visible else "顯示進階參數"
        page.update()

    toggle_advanced_btn = ft.TextButton("顯示進階參數", on_click=toggle_advanced)

    # --- AI 引擎設定面板 ---
    from lib.providers.base import ProviderConfig
    from lib.providers.registry import get_registry

    provider_registry = get_registry()

    provider_options = [
        "local (地端免費)",
        "gemini (Google Cloud Gemini API 雲端)",
        "ollama (本地大模型)",
        "universal_openai (通用 OpenAI 相容/LMStudio/雲端)",
        "openai (OpenAI 官方 API)",
        "anthropic (Anthropic Claude API)"
    ]
    provider_type_map = {
        "local (地端免費)": "local",
        "gemini (Google Cloud Gemini API 雲端)": "gemini",
        "ollama (本地大模型)": "ollama",
        "universal_openai (通用 OpenAI 相容/LMStudio/雲端)": "universal_openai",
        "openai (OpenAI 官方 API)": "openai",
        "anthropic (Anthropic Claude API)": "anthropic"
    }

    roles_info = {
        'vision': ('Vision 視覺解析', '💡 負責文字提取與錯字校正。強烈建議選用 Gemini (gemini-2.0-flash / gemini-flash-latest) 或 GPT-4o 避免漏字。'),
        'layout': ('Layout 排版重構', '負責背景擦除與 PPTX 卡片組裝。預設地端 (Lama) 即可獲得優異效果。'),
        'qa': ('QA 品質檢驗', '💡 核心品質防線！負責對比原圖擦除乾淨度。建議選用 Gemini (gemini-2.0-flash) 或本機大模型。'),
        'planner': ('Planner 架構規劃', '負責整份簡報的動態戰術評估與迴圈控制。推薦選用 Gemini (gemini-2.0-flash) 或地端預設。')
    }

    # 實時儲存四個角色的設定 config
    current_configs = {
        'vision': provider_registry.get_config('vision'),
        'layout': provider_registry.get_config('layout'),
        'qa': provider_registry.get_config('qa'),
        'planner': provider_registry.get_config('planner'),
    }

    # 追蹤當前正在編輯的角色
    global current_editing_role
    current_editing_role = "vision"

    # 建立事件處理對應
    def bind_change_event(control, handler):
        """相容新舊版 Flet 的事件綁定 (on_select 與 on_change)。"""
        if hasattr(control, "on_select"):
            control.on_select = handler
        if hasattr(control, "on_change"):
            control.on_change = handler

    # UI 控制項先以 None 宣告，以便 event handler 可以交叉參照
    role_selector = None
    engine_dd = None
    url_input = None
    model_input = None
    key_input = None
    ollama_dd = None

    def on_engine_change(e=None):
        if not engine_dd or not url_input or not key_input or not model_input or not ollama_dd:
            return
        ptype = provider_type_map.get(engine_dd.value, "local")
        
        if ptype == "local":
            url_input.disabled = True
            key_input.disabled = True
            model_input.value = "native"
            ollama_dd.disabled = True
            ollama_dd.label = "地端免費模型"
            refresh_btn.visible = False
        elif ptype == "gemini":
            url_input.disabled = True
            key_input.disabled = False
            ollama_dd.disabled = False
            ollama_dd.label = "Gemini 常用模型 (快選)"
            gemini_models = ["gemini-2.0-flash", "gemini-flash-latest", "gemini-pro-latest", "gemini-2.5-pro", "gemini-2.5-flash"]
            ollama_dd.options = [ft.dropdown.Option(m) for m in gemini_models]
            refresh_btn.visible = False
            if not model_input.value or model_input.value in ["native", "glm-4.7-flash:latest"]:
                model_input.value = "gemini-2.0-flash"
                ollama_dd.value = "gemini-2.0-flash"
        elif ptype == "ollama":
            url_input.disabled = False
            key_input.disabled = True
            ollama_dd.disabled = False
            ollama_dd.label = "本機已安裝模型 (快選)"
            refresh_btn.visible = True
            if not url_input.value or "v1" in url_input.value:
                url_input.value = "http://localhost:11434"
        elif ptype == "universal_openai":
            url_input.disabled = False
            key_input.disabled = False
            ollama_dd.disabled = True
            ollama_dd.label = "通用自訂模型"
            refresh_btn.visible = False
            if not url_input.value or "11434" in url_input.value:
                url_input.value = "http://localhost:1234/v1"
        elif ptype == "openai":
            url_input.disabled = True
            key_input.disabled = False
            ollama_dd.disabled = False
            ollama_dd.label = "OpenAI 官方模型 (快選)"
            openai_models = ["gpt-4o", "gpt-4o-mini", "o3-mini"]
            ollama_dd.options = [ft.dropdown.Option(m) for m in openai_models]
            refresh_btn.visible = False
            if not model_input.value or model_input.value in ["native"]:
                model_input.value = "gpt-4o"
                ollama_dd.value = "gpt-4o"
        elif ptype == "anthropic":
            url_input.disabled = True
            key_input.disabled = False
            ollama_dd.disabled = False
            ollama_dd.label = "Claude 官方模型 (快選)"
            claude_models = ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022"]
            ollama_dd.options = [ft.dropdown.Option(m) for m in claude_models]
            refresh_btn.visible = False
            if not model_input.value or model_input.value in ["native"]:
                model_input.value = "claude-3-5-sonnet-20241022"
                ollama_dd.value = "claude-3-5-sonnet-20241022"
        page.update()

    def save_current_to_memory(role_key):
        """將當前畫面的值暫存入 current_configs 記憶體中。"""
        if not engine_dd or not model_input or not key_input or not url_input:
            return
        ptype = provider_type_map.get(engine_dd.value, "local")
        current_configs[role_key] = ProviderConfig(
            provider_type=ptype,
            model_name=(model_input.value or "").strip(),
            api_key=(key_input.value or "").strip().strip('"').strip("'"),
            base_url=(url_input.value or "").strip(),
        )

    def load_from_memory_to_ui(role_key):
        """從 current_configs 記憶體載入設定至畫面。"""
        if not engine_dd or not url_input or not model_input or not key_input or not role_desc_text:
            return
        cfg = current_configs[role_key]
        
        # 引擎顯示
        current_display = next((k for k, v in provider_type_map.items() if v == cfg.provider_type), provider_options[0])
        engine_dd.value = current_display
        
        # 欄位值
        url_input.value = cfg.base_url or ("http://localhost:11434" if cfg.provider_type == "ollama" else "http://localhost:1234/v1")
        model_input.value = cfg.model_name or ("native" if cfg.provider_type == "local" else "")
        key_input.value = cfg.api_key or ""
        
        # 說明文字與狀態啟用
        role_desc_text.value = roles_info[role_key][1]
        on_engine_change()

    def on_role_selector_change(e):
        global current_editing_role
        if not role_selector:
            return
        # 1. 儲存舊角色到記憶體
        save_current_to_memory(current_editing_role)
        # 2. 更新為新選中的角色
        new_role = role_selector.value
        current_editing_role = new_role
        # 3. 載入新設定到畫面
        load_from_memory_to_ui(new_role)

    # 建立 UI 實體控制項
    role_selector = ft.Dropdown(
        label="要配置的 Agent 角色",
        options=[
            ft.dropdown.Option("vision", "Vision 視覺解析"),
            ft.dropdown.Option("layout", "Layout 排版重構"),
            ft.dropdown.Option("qa", "QA 品質檢驗"),
            ft.dropdown.Option("planner", "Planner 架構規劃"),
        ],
        value="vision",
        width=320,
        height=45,
        text_size=12
    )
    bind_change_event(role_selector, on_role_selector_change)

    role_desc_text = ft.Text(roles_info['vision'][1], size=11, color="grey700", italic=True)

    engine_dd = ft.Dropdown(
        label="選擇 AI 引擎",
        options=[ft.dropdown.Option(o) for o in provider_options],
        width=320,
        height=45,
        text_size=12
    )
    bind_change_event(engine_dd, on_engine_change)

    url_input = ft.TextField(
        label="API Base URL",
        width=320,
        height=40,
        text_size=12,
    )

    model_input = ft.TextField(
        label="指定模型名稱 (Model)",
        width=200,
        height=40,
        text_size=12,
    )

    key_input = ft.TextField(
        label="API Key (地端或 LMStudio 可不填)",
        width=320,
        height=40,
        text_size=12,
        password=True,
        can_reveal_password=True,
    )

    ollama_dd = ft.Dropdown(
        label="本機已安裝大模型 (快選)",
        options=[ft.dropdown.Option("請重新整理...")],
        width=180,
        height=45,
        text_size=11,
    )

    def select_ollama_model(e):
        if ollama_dd.value:
            model_input.value = ollama_dd.value
            page.update()

    bind_change_event(ollama_dd, select_ollama_model)

    def refresh_ollama_models(e):
        from lib.providers.ollama_provider import OllamaProvider
        from lib.providers.base import ProviderConfig
        provider = OllamaProvider(ProviderConfig(base_url=url_input.value))
        models = provider.list_models()
        if models:
            ollama_dd.options = [ft.dropdown.Option(m) for m in models]
            ollama_dd.value = models[0]
            model_input.value = models[0]
            ai_status_text.value = "已成功讀取本地模型。"
            ai_status_text.color = "green"
        else:
            ollama_dd.options = [ft.dropdown.Option("llava")]
            ollama_dd.value = "llava"
            ai_status_text.value = "無法連線至 Ollama，請確認服務已開啟。"
            ai_status_text.color = "orange"
        page.update()

    refresh_btn = ft.IconButton(
        icon=ft.Icons.REFRESH,
        tooltip="讀取本地 Ollama 模型",
        on_click=refresh_ollama_models
    )

    # 初始載入第一項 (vision)
    load_from_memory_to_ui("vision")

    ai_status_text = ft.Text("", size=11, color="grey700")

    def apply_ai_settings(e):
        """套用所有角色的 AI 引擎設定到 Provider Registry。"""
        global current_editing_role
        # 1. 先把目前編輯角色的最新值更新到記憶體中
        save_current_to_memory(current_editing_role)
        
        # 2. 全部寫入 registry
        for role_key, cfg in current_configs.items():
            provider_registry.set(role_key, cfg)

        # coordinator 預設跟隨 planner
        planner_cfg = current_configs['planner']
        provider_registry.set('coordinator', ProviderConfig(
            provider_type=planner_cfg.provider_type,
            model_name=planner_cfg.model_name,
            api_key=planner_cfg.api_key,
            base_url=planner_cfg.base_url,
        ))

        provider_registry.save_to_file()
        ai_status_text.value = "AI 引擎設定已套用並儲存！"
        ai_status_text.color = "green"
        log("AI 引擎設定已套用至各 Agent 角色", "green")
        page.update()

    def test_ai_connection(e):
        """測試各 Agent 角色的連線與模型狀態。"""
        global current_editing_role
        # 測試前先暫存目前變更
        save_current_to_memory(current_editing_role)
        
        # 暫時套用至 registry (不存檔，只為了測試)
        for role_key, cfg in current_configs.items():
            provider_registry.set(role_key, cfg)

        results = []
        all_ok = True
        roles = ('vision', 'layout', 'qa', 'planner')
        for idx, role in enumerate(roles):
            cfg = provider_registry.get_config(role)
            # 若為雲端模型，測試前進行 1 秒防爆發平滑間隔
            if idx > 0 and cfg.provider_type != "local":
                time.sleep(1.0)

            ok, msg = provider_registry.verify_connection(role)
            model_info = f"{cfg.provider_type} / {cfg.model_name}" if cfg.provider_type != "local" else "local"
            if ok:
                results.append(f"{role} [{model_info}]: OK")
            else:
                all_ok = False
                results.append(f"{role} [{model_info}]: FAIL ({msg})")

        ai_status_text.value = "\n".join(results)
        ai_status_text.color = "green" if all_ok else "red"
        log("Agent AI 引擎連線與模型狀態測試完成", "blue")
        page.update()

    apply_ai_btn = ft.ElevatedButton("套用設定", on_click=apply_ai_settings, height=35)
    test_ai_btn = ft.OutlinedButton("測試連線", on_click=test_ai_connection, height=35)

    ai_engine_settings = ft.Container(
        content=ft.Column([
            ft.Text("AI 引擎設定 (分工配置)", weight="bold", size=14, color="indigo"),
            role_selector,
            role_desc_text,
            ft.Row([engine_dd], alignment="center"),
            ft.Row([url_input], alignment="center"),
            ft.Row([model_input, ollama_dd, refresh_btn], alignment="center", spacing=10),
            ft.Row([key_input], alignment="center"),
            ft.Row([apply_ai_btn, test_ai_btn], spacing=10, alignment="center"),
            ai_status_text,
        ], horizontal_alignment="center", spacing=8),
        visible=False,
        padding=15,
        bgcolor="#f0f4ff",
        border_radius=8,
        margin=ft.Margin.only(top=10, bottom=10),
    )

    def toggle_ai_settings(e):
        ai_engine_settings.visible = not ai_engine_settings.visible
        toggle_ai_btn.text = "隱藏 AI 引擎設定" if ai_engine_settings.visible else "AI 引擎設定"
        page.update()

    toggle_ai_btn = ft.TextButton("AI 引擎設定", on_click=toggle_ai_settings, style=ft.ButtonStyle(color=ft.Colors.INDIGO))

    # 輸出資料夾設定
    output_path_text = ft.Text(f"輸出儲存於: {config.OUTPUT_DIR}", size=12, color=ft.Colors.GREY_700)

    def pick_output_dir_click(e):
        def _run_pick_output():
            try:
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes('-topmost', True)
                folder_selected = filedialog.askdirectory(
                    title="選擇輸出資料夾",
                    initialdir=config.OUTPUT_DIR
                )
                root.destroy()
                if folder_selected:
                    config.set_output_dir(folder_selected)
                    output_path_text.value = f"輸出儲存於: {config.OUTPUT_DIR}"
                    log(f"輸出路徑已變更為: {config.OUTPUT_DIR}", "blue")
                    page.update()
            except Exception as ex:
                log(f"選擇資料夾失敗: {ex}", "red")
        
        threading.Thread(target=_run_pick_output).start()

    pick_output_button = ft.OutlinedButton("變更輸出資料夾", on_click=pick_output_dir_click, height=30)

    page.add(
        ft.Column(
            [
                ft.Text("NotebookLM 轉 PPTX 工具", size=30, weight="bold", color="blue"),
                ft.Divider(),
                ft.Row([pick_pdf_button, pick_image_button], alignment="center", spacing=20),
                ft.Row([pdca_checkbox], alignment="center"),
                ft.Row([toggle_advanced_btn, toggle_ai_btn], alignment="center", spacing=10),
                advanced_settings,
                ai_engine_settings,
                ft.Container(height=10),
                ft.Row([output_path_text, pick_output_button], alignment="center"),
                ft.Container(height=20),
                ft.Row([status_text], alignment="center"),
                progress_bar,
                ft.Container(height=20),
                ft.Text("執行日誌:", weight="bold"),
                ft.Container(
                    content=log_column,
                    border=ft.Border(
                        top=ft.BorderSide(1, ft.Colors.GREY),
                        right=ft.BorderSide(1, ft.Colors.GREY),
                        bottom=ft.BorderSide(1, ft.Colors.GREY),
                        left=ft.BorderSide(1, ft.Colors.GREY),
                    ),
                    border_radius=10,
                    padding=10,
                    bgcolor=ft.Colors.GREY_100,
                    expand=True,
                ),
                ft.Container(height=5),
                ft.Row(
                    [
                        ft.Text(
                            spans=[
                                ft.TextSpan("版次：v2.0 | 開源專案出處：", style=ft.TextStyle(color=ft.Colors.GREY_600)),
                                ft.TextSpan(
                                    "NotebookLM-to-PPTX", 
                                    url="https://github.com/ChimingLu/notobooklm2pptx.git", 
                                    style=ft.TextStyle(color=ft.Colors.BLUE, decoration=ft.TextDecoration.UNDERLINE)
                                ),
                            ],
                            size=12,
                        )
                    ],
                    alignment="center"
                )
            ],
            alignment="center",
            horizontal_alignment="center",
            expand=True
        )
    )


if __name__ == "__main__":
    ft.app(target=main)
