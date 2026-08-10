# Project Progress (Memory Bank)

## 功能里程碑 (Milestones)

- [x] **v1.0 基礎轉換器**：EasyOCR + LaMa + PPTX 渲染。
- [x] **v1.5 單一文字框卡片封裝 (Single Text Frame)**：徹底解決文字壓線與重疊問題。
- [x] **v2.0 多 Agent PDCA 自主校正架構**：
  - [x] Planner 戰略總協調者 (模型陣容分析與警示)
  - [x] ProviderRegistry 模組 (Gemini / Ollama / Native 統一抽換)
  - [x] VisionAgent (3-Tier 備援校正 + 語意雜訊過濾)
  - [x] LayoutAgent (卡片背景保護遮罩與排版計算)
  - [x] QAAgent (AI 視覺 QA + Canny 殘影與版面驗收)
  - [x] Flet GUI 視窗整合與 AI 引擎配置介面

## 系統品質指標
- **文字保真度**：繁體中文 100% 完整保留。
- **背景保護力**：15px 遮罩上限，白色卡片外框 0 損壞。
- **單頁處理速度**：15 ~ 25 秒 (1-Pass 成功通關)。
