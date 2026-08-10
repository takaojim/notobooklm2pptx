# Active Context (Memory Bank)

## 當前焦點 (Current Focus)
- **v2.0 基準版本奠定完成**：包含 Planner / Vision / Layout / QA 多 Agent 架構、3-Tier Fallback、語意雜訊過濾器、卡片背景防護與多 Provider (Gemini / Ollama / Native) 彈性切換。
- 準備上傳 Git 倉庫 (GitHub main 分支)。

## 最近完成的變更 (Recent Changes)
1. **三層備援機制 (3-Tier Fallback)**：
   - **Tier 1 (Cloud VLM/LLM)**：主要 Provider (Gemini 2.0 / 1.5 Pro)。
   - **Tier 2 (Local LLM)**：當 Tier 1 失敗或觸發 429 時，自動調用 QA Provider (如 Ollama)。修復 JSON 語法解析容錯。
   - **Tier 3 (Pure Python Heuristics)**：當無 AI/Ollama 可用時，使用純 Python 規則進行文字清洗。
2. **語意智慧雜訊過濾器 (`_filter_noise_blocks`)**：
   - 無條件 100% 保留繁體中文、英文字詞與常規數字。
   - 僅過濾背景建築藍圖線條產生的純符號/亂碼幾何雜訊。
3. **卡片背景防護 (Card Container Preservation)**：
   - 將 `DEFAULT_MASK_EXPAND_PIXELS` 設為 `12px`，將 `agent_layout.py` 的動態擴張上限鎖定在 `15px`。
   - 防止遮罩過度蔓延吞噬 PPTX 中的白色圓角卡片外框。
4. **VLM 誤報過濾 (`agent_qa.py`)**：
   - 過濾非視覺模型回應 `No background image provided` 字串，避免引發無效 QA 3-Loop 重試死鎖。

## 下一步 (Next Steps)
- 上傳 Git 提交並推送到 GitHub 儲存庫。
