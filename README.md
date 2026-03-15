# NotebookLM PDF 轉 PPTX 工具 (完全免費版)

將 NotebookLM 生成的 PDF 轉換為可編輯的 PowerPoint 簡報，保留原始排版和文字。

**v1.1 重大更新**：支援除了 PDF 以外的來源！現在您可以直接全選某個資料夾內的**大量圖片進行批量處理**，並透過新的進階參數微調去背效果！
本專案已全面維持**完全免費、本地執行版本**！不再需要 Google API Key，也沒有任何使用配額限制。

## ⭐ 特色

- **💰 完全免費**: 無 API 配額限制，想轉多少頁就轉多少頁
- **🏠 本地執行**: 資料不需上傳雲端，直接在您的電腦執行以保護隱私
- **🎨 專業級去背**: 內建 Lama Cleaner 深度學習模型，自動移除文字水印與保留背景
- **📝 多語言 OCR**: 使用 EasyOCR，支援中英文精確辨識
- **🖼️ 靈活來源**: 同時支援 PDF 與 多重圖片（PNG/JPG/WEBP...）直式橫式混合轉換
- **⚙️ 進階控制**: 開放使用者透過 GUI/CLI 自訂遮罩擴展與文字判斷信心門檻
- **🖥️ 雙介面**: 提供直覺的 GUI 視窗版與高效的 CLI 命令列版
- **📂 完整可編輯**: 生成的 PPTX 將文字層與去背過的原始背景完美分離，可自由編輯

## 快速開始

### 1. 安裝環境

確保您已安裝 Python 3.10+。

```powershell
# 1. 下載專案
git clone https://github.com/your-repo/notobooklm2pptx.git
cd notobooklm2pptx

# 2. 安裝依賴套件
pip install -r requirements.txt
```

> **注意**：首次執行時會自動下載必要的 AI 模型（Lama Cleaner 與 EasyOCR），約需數百 MB，請耐心等待。

### 2. 開始使用

#### 🖥️ GUI 視窗版 (推薦)

最適合一般使用者，操作直覺，且有提供進階功能調整介面。

```powershell
python gui.py
```

1. 點擊「選擇 PDF 檔案」或「選擇圖片 (可多選)」
2. 若有需要可點擊「顯示進階參數」來微調 AI 清除力道 (例如擴大遮罩避免殘留字跡)
3. 等待處理完成 (進度條與日誌區塊會顯示狀態)
4. 完成後會顯示檔案儲存路徑，並將 PPTX 產生在您指定的資料夾

#### 📦 獨立安裝檔 (免 Python 環境)

若您不想安裝任何環境，也可以下載我們發布的 **`.exe` 安裝檔**，安裝後即可直接開啟應用程式開始進行轉換！

#### 💻 CLI 命令列版

適合進階使用者或批次處理。

```powershell
python main.py
```

依照螢幕提示選擇功能即可。

### 3. 進階指令工具

如果您只想使用特定功能，可以直接執行對應腳本：

| 功能 | 指令 | 特點 |
|------|------|------|
| **高品質轉換** (推薦) | `python tools/convert_ultimate.py input.pdf` | 使用 Lama Cleaner 去背 + EasyOCR (品質最佳) |
| **快速純文字** | `python tools/convert_free.py input.pdf` | 僅提取文字，無背景圖 (速度最快) |

## 專案結構

清理後的專案結構更加精簡，GitHub 僅保留必要核心檔案：

```
notobooklm2pptx/
├── gui.py                  # 🎨 GUI 主程式 (推薦入口)
├── main.py                 # 💻 CLI 主程式
├── requirements.txt        # 📦 專案依賴
├── lib/                    # 📚 核心功能庫
│   ├── image_cleaner_lama.py   # Lama Cleaner 去背模組
│   ├── ocr_opensource.py       # EasyOCR 辨識模組
│   ├── pdf_processor.py        # PDF 處理模組
│   ├── image_processor.py      # 圖片來源處理模組
│   ├── pptx_generator.py       # PPTX 生成模組
│   └── config.py               # 參數設定
├── tools/                  # 🛠️ 輔助工具
│   ├── convert_ultimate.py     # ⭐ 高品質轉換腳本 (CLI)
│   ├── convert_free.py         # ⚡ 快速純文字轉換腳本 (CLI)
│   ├── verify.py               # 環境驗證腳本
│   └── autotest.py             # 自動測試腳本
├── output/                 # 📂 輸出檔案預設路徑
├── logs/                   # 📋 系統日誌 (已忽略，不連同程式碼上傳)
└── trials/                 # 🧪 測試與備份 (已忽略，不連同程式碼上傳)
```

## 🧪 測試與驗證

為確保您的環境設定正確，我們提供了多種驗證工具：

### 1. 環境驗證
檢查所有核心模組是否可正常載入：
```powershell
python tools/verify.py
```

### 2. 自動測試
使用內建的測試腳本，自動執行 PDF 轉 PPTX 的完整流程 (預設只測試幾頁)：
```powershell
python tools/autotest.py "測試檔案.pdf"
```

## 📊 效能基準

本地執行的速度取決於您的 CPU/GPU 效能。以下為預期處理時間（單頁）：

- **PDF 轉圖片**：< 1 秒
- **圖片去背 (Lama)**：5-15 秒 (視圖案複雜度與硬體而定)
- **文字辨識 (OCR)**：3-10 秒
- **PPTX 生成**：< 1 秒

> **💡 GPU 加速**：如果您的電腦有 NVIDIA 顯示卡並安裝了 CUDA 版本的 PyTorch，處理速度會大幅提升。

## 常見問題

### Q: 為什麼第一次執行這麼慢？
A: 首次執行需要下載 AI 模型（Lama Cleaner 和 EasyOCR），取決於網速可能需要幾分鐘。下載完成後，之後的執行就會非常快。

### Q: 支援 GPU 加速嗎？
A: 支援。如果您的電腦安裝了 CUDA 版本的 PyTorch，程式會自動使用 GPU 加速，處理速度會大幅提升。

### Q: 轉換後的文字排版有時會跑掉？
A: PDF 轉 PPTX 本身具有挑戰性。我們使用了「NotebookLM 最佳化」模式來處理雙欄排版，但複雜的版面仍可能需要您在 PowerPoint 中手動微調。

### Q: Q: 發現有些字沒有清乾淨，或是背景被清掉太多怎麼辦？
A: 請到 GUI 視窗版的「顯示進階參數」中調整：
   - 清不乾淨/有殘墨：調降「遮罩 OCR 門檻」(例如降至 0.05) 或提升「遮罩擴展 px」 (例如調高為 20 px)。
   - 背景被吃掉太多、不想被過度破壞：調低「遮罩擴展 px」(例如降至 5 px)，縮小清理範圍。

### Q: 需要 API Key 嗎？
A: **完全不需要！** 舊版依賴 Gemini API，但本版本已移除所有 API 依賴，完全本地運行。

## 授權

本專案採用 **Apache License 2.0** 授權。詳細內容請參閱 [LICENSE](LICENSE) 檔案。

本專案使用多個開源組件：
- [Lama Cleaner (IOPaint)](https://github.com/Sanster/IOPaint) - Apache 2.0
- [EasyOCR](https://github.com/JaidedAI/EasyOCR) - Apache 2.0
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) - Apache 2.0 / BSD-3
- [python-pptx](https://github.com/scanny/python-pptx) - MIT License
