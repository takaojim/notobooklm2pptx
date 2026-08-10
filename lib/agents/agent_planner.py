"""
Planner Agent：系統的大腦與總協調者 (Master Orchestrator)。

職責：
在進入投影片轉換迴圈之前，根據使用者選擇的 AI 引擎陣容（Vision, Layout, QA），
動態產出最佳化的處理戰略 (PipelineStrategy)，指導後續迴圈的執行次數與檢查嚴格度。
"""

from __future__ import annotations

import json
from typing import Any, Dict

from lib.agents.base import BaseAgent, PipelineStrategy
from lib.providers.registry import get_registry


class PlannerAgent(BaseAgent):
    """
    Planner Agent：戰術指揮官。
    不會在每頁投影片迴圈中執行，而是在整份簡報轉換前執行一次，
    產出共用的 PipelineStrategy。
    """

    def __init__(self, provider=None):
        super().__init__("Planner")
        self.provider = provider

    def run(self, state):
        """實作 BaseAgent 的抽象方法，但 Planner 實際上是透過 create_strategy 運作"""
        return state

    def create_strategy(self, options: Dict[str, Any]) -> PipelineStrategy:
        """
        根據當前註冊的各個 Provider 能力，產出最佳戰略。
        """
        self.log("啟動 Planner 總協調者，開始分析您的 AI 引擎配置...")
        
        registry = get_registry()
        vision_provider = registry.get('vision')
        layout_provider = registry.get('layout')
        qa_provider = registry.get('qa')
        
        v_name = f"{vision_provider.config.provider_type}/{vision_provider.config.model_name}" if vision_provider else "local_ocr"
        l_name = f"{layout_provider.config.provider_type}/{layout_provider.config.model_name}" if layout_provider else "local_lama"
        q_name = f"{qa_provider.config.provider_type}/{qa_provider.config.model_name}" if qa_provider else "local_only"
        
        self.log(f"引擎陣容 -> Vision: {v_name} | Layout: {l_name} | QA: {q_name}")

        if "local" in v_name.lower() or "ollama" in v_name.lower():
            self.log("💡 [Planner 建議] Vision 階段目前採用本地小模型。若轉換遇到文字漏字或錯字問題，建議至【AI 引擎設定】將 Vision 升級為 Gemini 雲端模型以獲得最佳品質。", level="warning")

        # 如果 Planner 沒有設定大模型，或是遇到本地模式，則退回安全硬編碼策略
        if not self.provider or self.provider.config.provider_type == "local":
            self.log("Planner 採 [Local] 模式，自動套用安全硬編碼預設策略。")
            return self._fallback_strategy(v_name, q_name)

        # 有大模型時，呼叫大模型進行戰術規劃
        try:
            strategy = self._llm_strategy_inference(v_name, l_name, q_name)
            self.log(f"Planner 戰略產出完成: {strategy.rationale}")
            return strategy
        except Exception as e:
            self.log(f"Planner 大模型推論失敗 ({e})，降級使用安全預設策略。", level="warning")
            return self._fallback_strategy(v_name, q_name)

    def _fallback_strategy(self, v_name: str, q_name: str) -> PipelineStrategy:
        strategy = PipelineStrategy()
        
        # 根據 QA 引擎決定嚴格度與迴圈次數
        if "local" in q_name.lower():
            # 無 QA 模型，採極保守策略
            strategy.max_loop = 3
            strategy.qa_strict_layout_check = False
            strategy.rationale = "QA 為本地模式，限制最大重試為 3 次，僅執行基礎殘影檢測。"
        else:
            # 有 QA 大模型
            strategy.max_loop = 5
            strategy.qa_strict_layout_check = True
            strategy.rationale = "QA 具備大模型能力，啟用進階版面重疊審查，最大重試 5 次。"
            
        # 根據 Vision 引擎決定
        if "local" in v_name.lower():
            strategy.vision_advanced_inference = False
        else:
            strategy.vision_advanced_inference = True
            
        return strategy

    def _llm_strategy_inference(self, v_name: str, l_name: str, q_name: str) -> PipelineStrategy:
        from lib.providers.base import ProviderCapability
        
        if not self.provider.supports(ProviderCapability.TEXT_INFERENCE):
            return self._fallback_strategy(v_name, q_name)
            
        prompt = (
            "You are the Master Orchestrator for an AI slide generation pipeline.\n"
            "You need to decide the 'max_loop' (1 to 10), 'vision_advanced_inference' (boolean), and 'qa_strict_layout_check' (boolean) "
            "based on the following engine lineup:\n"
            f"- Vision Engine: {v_name}\n"
            f"- Layout Engine: {l_name}\n"
            f"- QA Engine: {q_name}\n\n"
            "Rules:\n"
            "1. If QA Engine is a powerful LLM (e.g. Gemini 3.1 Pro or Claude), set qa_strict_layout_check to true and max_loop to 10.\n"
            "2. If QA Engine is local/weak, set qa_strict_layout_check to false and max_loop to 3 to prevent infinite useless loops.\n"
            "3. If Vision Engine is an LLM, set vision_advanced_inference to true.\n"
            "4. Provide a rationale (in Traditional Chinese zh-TW) explaining your decision.\n\n"
            "Respond ONLY with a valid JSON object:\n"
            "{\n"
            '  "max_loop": int,\n'
            '  "vision_advanced_inference": bool,\n'
            '  "qa_strict_layout_check": bool,\n'
            '  "rationale": "Traditional Chinese explanation"\n'
            "}"
        )
        
        res = self.provider.text_inference(prompt)
        if not res:
            raise ValueError("Empty response from LLM")
            
        res_clean = res.strip()
        if "```json" in res_clean:
            res_clean = res_clean.split("```json")[1].split("```")[0].strip()
        elif "```" in res_clean:
            res_clean = res_clean.split("```")[1].split("```")[0].strip()
            
        data = json.loads(res_clean)
        return PipelineStrategy(
            max_loop=int(data.get("max_loop", 5)),
            vision_advanced_inference=bool(data.get("vision_advanced_inference", True)),
            qa_strict_layout_check=bool(data.get("qa_strict_layout_check", False)),
            rationale=str(data.get("rationale", "根據 AI 推論的動態配置"))
        )
