# System Architecture & Design Patterns (Memory Bank)

## 系統核心架構

```
[GUI (gui.py) / CLI (main.py)]
            │
            ▼
┌──────────────────────────────────────────┐
│        ProviderRegistry (lib/providers)  │
│  ├── CloudGeminiProvider (Gemini API)    │
│  ├── OllamaProvider (Local Ollama)       │
│  └── Native / Local Fallback             │
└────────────────────┬─────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────┐
│      Multi-Agent Orchestrator            │
│  ├── 1. Planner (總協調者)                 │
│  ├── 2. VisionAgent (3-Tier 校對+雜訊過濾)│
│  ├── 3. LayoutAgent (15px 遮罩+單文字框)  │
│  └── 4. QAAgent (殘影與版面驗收)          │
└──────────────────────────────────────────┘
```

## 核心設計模式 (Design Patterns)

1. **Provider 抽象模式 (Provider Pattern)**：
   - 透過 `BaseProvider` 與 `ProviderCapability` 定義 AI 引擎介面，隔離實作細節。

2. **多 Agent 協作與自主校正 (Multi-Agent PDCA)**：
   - 使用不可變快照 (`RawOcrSnapshot`) 與共用狀態 (`SlideState`) 進行 Agent 間資料傳遞。

3. **3-Tier Failover (三層備援模式)**：
   - **Tier 1 (Cloud LLM)** ➔ **Tier 2 (Local Ollama with JSON Regex Repair)** ➔ **Tier 3 (Pure Python Heuristic Clean)**。

4. **語意智慧過濾模式 (Language-Aware Noise Filter)**：
   - 使用 `_filter_noise_blocks` 防禦性維護文字完整性，中文與英文字詞 100% 保留，僅過濾純圖形符號。
