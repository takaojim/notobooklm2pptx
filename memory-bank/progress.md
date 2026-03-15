# 專案進度

## 已完成功能

### 核心功能
- [x] **PDF 解析**: 使用 pypdfium2，支援高解析度 (200-300 DPI)
- [x] **圖片解析**: 支援讀取單張、多張圖片或整個圖片資料夾 (.png, .jpg, .webp 等)
- [x] **OCR 文字辨識**: EasyOCR，支援中英文與動態門檻 (Min Confidence) 調整
- [x] **圖片清理 (多種方案)**:
  - [x] Lama Cleaner (IOPaint) - 專業級，效果最佳 ⭐ 支援 HD 裁剪與遮罩擴展 (Expand Pixels) 設定
  - [x] **品質優化**: 縮減預設遮罩範圍並優化形態學處理，消除背景模糊殘影 (2026-03-11)
- [x] **PPTX 生成**: python-pptx，完整功能，支援直式(Portrait)與橫式(Landscape)自適應版面
- [x] **產出管理**:
  - [x] **時間功能**: 新增轉換耗時計時功能 (GUI/CLI) (2026-03-11)
  - [x] **檔名自動化**: 產出檔案自動添加時間戳記 `(yyyyMMdd_HHmm)` (2026-03-11)
  - [x] **獨立安裝檔**: 完成 Inno Setup 安裝腳本與 PyInstaller 打包配置 (v1.1)

### 工具程式
- [x] **CLI 版本**: main.py（互動式選單）
- [x] **GUI 版本**: gui.py（Flet 框架）
- [x] **轉換工具**:
  - [x] convert_ultimate.py - 終極版（Lama + EasyOCR）⭐ 推薦
  - [x] convert_free.py - 純文字版（最快）
  - [x] convert_complete.py - OpenCV 版
  - [x] convert.py - Gemini API 版
- [x] **輔助工具**:
  - [x] tools/verify.py - 環境驗證
  - [x] tools/check_pdf.py - PDF 資訊檢查
  - [x] tools/manage_api.py - API Key 管理
  - [x] tools/convert_ultimate.py - 終極版腳本 (從根目錄移入)
  - [x] tools/convert_free.py - 免費版腳本 (從根目錄移入)

### 文件與測試
- [x] **使用文件**:
  - [x] README.md - 主要說明
  - [x] docs/README_CLI.md - CLI 使用指南
  - [x] docs/README_TEST.md - 測試指南
  - [x] docs/COMPLETION_REPORT.md - 完成報告
- [x] **Memory Bank**:
  - [x] activeContext.md - 當前狀態
  - [x] progress.md - 進度追蹤
  - [x] techContext.md - 技術背景
  - [x] references.md - 參考資料

## 進行中

- [ ] **Lama Cleaner 測試**: 驗證實際效果
- [ ] **效能優化**: 平行處理、記憶體管理
- [ ] **文件更新**: 整合最新架構資訊

## 待辦事項

### 短期（1-2 週）
- [ ] 完整測試 Lama Cleaner 版本
- [ ] 效能基準測試
- [ ] 使用者回饋收集

### 中期（1-2 月）
- [x] GUI 整合 Lama Cleaner
- [x] 批次處理多個 PDF / 圖片
- [x] 進階設定介面 (擴展 px, OCR 門檻)

### 長期（3+ 月）
- [x] 打包為獨立執行檔
- [ ] 建立安裝程式 (CI/CD Flow)
- [ ] 發布到 GitHub Releases

## 已知問題

### 已解決
- [x] Gemini API 速率限制 → 使用免費 OCR
- [x] OpenCV 效果不佳 → 改用 Lama Cleaner
- [x] GUI icon 錯誤 → 已修正
- [x] 模型名稱錯誤 → 已修正
- [x] 檔案散亂 → 已整理目錄結構 (2026-02-22)
  - [x] 建立 `logs/` 資料夾並忽略日誌檔
  - [x] 建立 `trials/` 存放開發工具與備份
  - [x] 根目錄僅保留 `main.py` 與 `gui.py` 作為入口

### 待解決
- [ ] 首次使用需下載 Lama 模型（約 200MB）
- [ ] 處理速度較慢（CPU 模式，約 10秒/頁）
- [ ] 大型 PDF 記憶體使用較高

## 版本歷史

### v1.1 (2026-03-11) - 圖片支援與進階控制 ⭐
- ✅ **支援圖片來源**: 支援讀取單張、多張圖片或整個圖片資料夾
- ✅ **進階參數設定**: 在 GUI / CLI 加入「遮罩擴展 (Expand Pixels)」與「OCR門檻 (Min Confidence)」微調功能
- ✅ **啟動效能優化**: 實現 GUI 延遲載入 (Lazy Loading)，解決啟動黑屏問題
- ✅ **穩定性提升**: 使用 Threading 隔離視窗對話框，修復 Flet tkinter 鎖死問題
- ✅ **獨立安裝程式**: 提供 PyInstaller 打包與 Inno Setup 安裝檔 (.exe)
- ✅ **自動化檔名**: 輸出檔名格式統一為 `(yyyyMMdd_HHmm)_檔名.pptx`

### v1.0 (2026-02-08) - 本地免費版首發
- ✅ 整合 Lama Cleaner (IOPaint) 與 EasyOCR
- ✅ 移除所有 Google API 依賴，達成 100% 本地轉型
- ✅ 整理目錄結構並忽略日誌與測試檔

### v0.x (2026-02-07) - 初始實驗版 (Legacy)
- ✅ 基本 PDF 轉 PPTX 功能
- ✅ Gemini API 雲端版原型
