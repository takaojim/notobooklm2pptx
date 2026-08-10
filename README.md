# NotebookLM PDF 轉 PPTX 工具 v2.0 (多 AI 引擎自主校正版)

將 NotebookLM 生成的 PDF 簡報轉換為可編輯的 PowerPoint (.pptx) 檔案，保留原始排版、卡片結構與高忠實度文字。

**v2.0 重大升級**：
- **Planner 總協調者與多 Agent 協作**：導入 Planner, Vision, Layout, QA 四大 Agent，支援使用者自由配置地端模型 (Ollama / Native) 或雲端高智商模型 (Gemini / GPT-4o / Claude)。
- **三層備援機制 (3-Tier Fallback)**：首創「雲端大模型 ➔ 地端 Ollama ➔ 純 Python 語意過濾」防線，當 API 額度耗盡或無地端 AI 時，自動切換降級，保證 100% 穩定輸出不中斷。
- **語意智慧雜訊過濾 (`_filter_noise_blocks`)**：100% 保留繁體中文與英文字詞，同時自動過濾建築圖紙等背景幾何網格線條雜訊。
- **卡片背景防護 (Card Protection)**：動態遮罩上限精準鎖定 15px，LaMa 去背僅擦除文字筆劃，100% 保留原本美麗的白色圓角卡片外框。
- **卡片級單一文字方塊 (Single Text Frame per Card)**：徹底重構 PPTX 渲染層，將標題、中文與英文封裝於單一文字框內，解決文字對疊壓線與邊界溢出問題。

## 特色

- **自由選擇 AI 引擎**: 支援完全地端免費執行（EasyOCR + LaMa + Ollama），亦支援設定 API Key 串接 Gemini 1.5 Pro / 2.0 / GPT-4o / Claude 等雲端模型
- **卡片級動態排版**: 卡片結構自動裝配，解決標題與內文重疊壓線問題
- **中英雙軌文字修復**: 自動補完繁體中文錯字，並維持關鍵字與標題忠實度
- **專業級去背**: 內建 LaMa Cleaner 深度學習模型，自動移除文字水印與保留背景
- **PDCA 多 Agent 自主校正**: 包含殘影分數、版面符合度、內容忠實度深層 QA 驗收
- **完整可編輯**: 生成的 PPTX 將文字層與去背過的原始背景完美分離，可自由編輯

## 快速開始

### 1. 安裝環境

確保您已安裝 Python 3.10+。

```powershell
# 1. 下載專案
git clone https://github.com/ChimingLu/notobooklm2pptx.git
cd notobooklm2pptx

# 2. 安裝依賴套件
pip install -r requirements.txt
```

> **注意**：首次執行時會自動下載必要的 AI 模型（LaMa Cleaner 與 EasyOCR），約需數百 MB，請耐心等待。

### 2. 開始使用

#### 🖥️ GUI 視窗版 (推薦)

最適合一般使用者，操作直覺，且有提供進階 AI 引擎與參數設定介面。

```powershell
python gui.py
```

1. 點擊「選擇 PDF 檔案」或「選擇圖片 (可多選)」
2. 可點擊「AI 引擎設定」配置您的 Vision 與 QA 模型 (Gemini API Key 或 Ollama)
3. 點擊「開始轉換」，等待處理完成 (進度條與日誌區塊會顯示狀態)
4. 完成後會顯示檔案儲存路徑，並將 PPTX 產生在指定資料夾

#### 📦 獨立安裝檔 (免 Python 環境)

若您不想安裝任何環境，也可以下載發布的 **`.exe` 安裝檔**，安裝後即可直接開啟應用程式開始進行轉換！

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
| **高品質轉換** (推薦) | `python tools/convert_ultimate.py input.pdf` | 使用 LaMa Cleaner 去背 + EasyOCR + 多 Agent 校正 |
| **PDCA 迴圈測試** | `python tools/test_pdca_loop.py` | 測試多 Agent 自主校正流程 |

## 專案結構

```
notobooklm2pptx/
├── gui.py                  # GUI 主程式 (Flet 介面)
├── main.py                 # CLI 主程式
├── requirements.txt        # 專案依賴
├── Gemini.md               # Gemini 協作與規範指引
├── lib/                    # 核心功能庫
│   ├── image_cleaner_lama.py   # LaMa Cleaner 去背模組
│   ├── ocr_opensource.py       # EasyOCR 辨識模組
│   ├── pdf_processor.py        # PDF 處理模組
│   ├── image_processor.py      # 圖片來源處理模組
│   ├── pptx_generator.py       # PPTX 生成模組
│   ├── config.py               # 參數設定
│   ├── agents/                 # PDCA 多 Agent 架構
│   │   ├── base.py             # Agent 基礎類別與 SlideState
│   │   ├── planner.py          # Planner 戰略總協調者
│   │   ├── agent_vision.py     # Vision Agent (三層備援與文字校正)
│   │   ├── agent_layout.py     # Layout Agent (遮罩建立與排版計算)
│   │   ├── agent_qa.py         # QA Agent (品質驗收與殘影檢測)
│   │   └── orchestrator.py     # PDCA 自主校正迴圈控制器
│   └── providers/              # 多 AI Model Provider 模組
│       ├── base.py             # Provider 介面與能力宣告
│       ├── cloud_gemini.py     # Google Gemini API Provider
│       ├── ollama_provider.py  # Ollama 本地模型 Provider
│       └── registry.py         # Provider 註冊表
├── memory-bank/            # Memory Bank 記憶庫
├── sdd/                    # 系統設計文件 (SDD)
└── tools/                  # 輔助與測試腳本
```

## 🧪 測試與驗證

為確保您的環境設定正確，我們提供了驗證工具：

```powershell
# 執行 PDCA 多 Agent 自主校正測試
python tools/test_pdca_loop.py
```

## 📊 效能基準

處理速度（單頁）：
- **PDF 轉圖片**：< 1 秒
- **圖片去背 (LaMa)**：5-15 秒 (視圖案複雜度與硬體而定)
- **文字辨識與校正**：3-10 秒
- **PPTX 生成**：< 1 秒

> **💡 GPU 加速**：若您的電腦有 NVIDIA 顯示卡並安裝了 CUDA 版本的 PyTorch，處理速度會大幅提升。

## 常見問題

### Q: 需要 API Key 嗎？
A: **可選！** 您可以完全免費地端運行（使用 EasyOCR + LaMa + Ollama），也可以在介面上填入 Gemini API Key 啟用雲端大模型獲得頂級的校對品質。

### Q: 發現文字框周圍背景被抹除怎麼辦？
A: v2.0 已將遮罩擴張限制在 15px 內，預設保證背景與圓角卡片外框 100% 不被破壞。

## 授權

本專案採用 **Apache License 2.0** 授權。詳細內容請參閱 [LICENSE](LICENSE) 檔案。
