"""LLM client for the Multi-AI Workflow Agent.

Backend: any OpenAI-compatible chat-completions API, configured by
environment variables only (never hard-code secrets):
- LLM_API_KEY / LLM_MODEL_ID / LLM_BASE_URL (primary). When LLM_BASE_URL
  is omitted, the Gemini OpenAI-compatible endpoint is used.
- NEBIUS_API_KEY / NEBIUS_MODEL_ID (legacy alternative): selects the
  Nebius Token Factory endpoint https://api.tokenfactory.nebius.com/v1

If either value is missing, the client runs in an explicit offline
"demo mode": it returns pre-written structured example text that is
clearly labelled as a demo. Demo output is never presented as a real
model call -- the mode is carried in the return value and in telemetry.

Every call (live or demo) is recorded in the telemetry log so a front
end badge can display {model, latencyMs, tokensPerSec} for the latest
call, in the style of a /telemetry.json document.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


class TelemetryLog:
    """In-memory log of LLM calls, exportable as a telemetry.json dict."""

    def __init__(self) -> None:
        self._records: list[dict] = []

    def add(self, record: dict) -> None:
        self._records.append(record)

    @property
    def records(self) -> list[dict]:
        return list(self._records)

    def snapshot(self) -> dict:
        """Latest-call view used by the telemetry badge."""
        if not self._records:
            return {
                "model": None,
                "latencyMs": None,
                "tokensPerSec": None,
                "mode": None,
                "calls": 0,
                "updatedAt": None,
            }
        last = self._records[-1]
        return {
            "model": last["model"],
            "latencyMs": last["latencyMs"],
            "tokensPerSec": last["tokensPerSec"],
            "mode": last["mode"],
            "calls": len(self._records),
            "updatedAt": last["timestamp"],
        }

    def write_json(self, path: str) -> None:
        payload = self.snapshot()
        payload["history"] = self._records
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)


TELEMETRY = TelemetryLog()


@dataclass
class LLMResult:
    text: str
    mode: str  # "live" | "demo"
    model: str
    latency_ms: int
    tokens_per_sec: float | None


# ---------------------------------------------------------------------------
# Offline demo responses. These are pre-written structured examples, used
# ONLY when no Nebius key/model is configured (or a live call fails, in
# which case the fallback is labelled in the returned text as well).
# ---------------------------------------------------------------------------

_DEMO_TEMPLATES = {
    "research": (
        "[要点检索 - 离线示例] 围绕「{topic}」先抓三类要点："
        "1) 核心概念与定义；2) 关键规则、公式与适用条件；3) 常见误区与高频考点。"
        "(demo mode: 配置 LLM_API_KEY 与 LLM_MODEL_ID 后，这里会替换为真实模型生成的要点。)"
    ),
    "outline": (
        "[提纲搭建 - 离线示例] 建议结构："
        "1) 背景与问题界定；2) 核心要点分条展开(对应要点检索结果)；"
        "3) 例证/案例；4) 小结与待核实项。主题：{topic}。"
    ),
    "draft": (
        "[内容起草 - 离线示例] 关于「{topic}」的草稿段落："
        "先用一句话给出结论，再按提纲逐条展开论据，最后列出仍需查证的事实与出处。"
        "本段为离线示例文本，真实模式下由模型基于前序卡片内容生成完整草稿。"
    ),
    "review": (
        "[自检修订 - 离线示例] 自检清单：结构完整 [OK]；要点覆盖 [OK]；"
        "事实性表述已标注待核实项 [OK]；未发现编造的出处与数据 [OK]。"
        "(demo mode 下自检为规则清单演示，真实模式下由模型逐项复核。)"
    ),
}


@dataclass
class LLMClient:
    api_key: str | None = field(default=None)
    model: str | None = field(default=None)
    base_url: str = NEBIUS_BASE_URL
    timeout_s: float = 15.0

    def __post_init__(self) -> None:
        generic = bool(os.environ.get("LLM_API_KEY") or os.environ.get("LLM_MODEL_ID"))
        if self.api_key is None:
            self.api_key = (
                os.environ.get("LLM_API_KEY") or os.environ.get("NEBIUS_API_KEY") or None
            )
        if self.model is None:
            self.model = (
                os.environ.get("LLM_MODEL_ID") or os.environ.get("NEBIUS_MODEL_ID") or None
            )
        env_base = os.environ.get("LLM_BASE_URL")
        if env_base:
            self.base_url = env_base.rstrip("/")
        elif generic:
            self.base_url = GEMINI_BASE_URL

    @property
    def demo_mode(self) -> bool:
        return not (self.api_key and self.model)

    @property
    def provider_name(self) -> str:
        if "generativelanguage.googleapis.com" in self.base_url:
            return "Gemini"
        if "nebius" in self.base_url:
            return "Nebius Token Factory"
        return "OpenAI-compatible endpoint"

    @property
    def display_model(self) -> str:
        return self.model if not self.demo_mode else "demo-mode (no LLM key configured)"

    # -- public API ---------------------------------------------------------
    def complete(
        self,
        stage: str,
        topic: str,
        instruction: str,
        context: str = "",
        max_tokens: int = 350,
    ) -> LLMResult:
        """Run one pipeline stage. Returns text plus the mode actually used."""
        if self.demo_mode:
            return self._demo_complete(stage, topic)
        try:
            return self._live_complete(stage, topic, instruction, context, max_tokens)
        except Exception as exc:  # live call failed -> labelled demo fallback
            result = self._demo_complete(stage, topic)
            result.text = (
                f"(实时调用失败: {type(exc).__name__}; 以下为离线示例, 不代表真实模型输出。)\n"
                + result.text
            )
            result.mode = "demo"
            return result

    # -- internals ----------------------------------------------------------
    def _record(self, mode: str, model: str, latency_ms: int, out_tokens: int) -> float | None:
        seconds = latency_ms / 1000.0
        tps = round(out_tokens / seconds, 1) if seconds > 0 and out_tokens > 0 else None
        TELEMETRY.add(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "mode": mode,
                "model": model,
                "latencyMs": latency_ms,
                "tokensPerSec": tps,
                "outputTokens": out_tokens,
            }
        )
        return tps

    def _demo_complete(self, stage: str, topic: str) -> LLMResult:
        start = time.perf_counter()
        template = _DEMO_TEMPLATES.get(stage, _DEMO_TEMPLATES["draft"])
        text = template.format(topic=topic)
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        approx_tokens = max(1, len(text) // 2)
        tps = self._record("demo", self.display_model, latency_ms, approx_tokens)
        return LLMResult(
            text=text,
            mode="demo",
            model=self.display_model,
            latency_ms=latency_ms,
            tokens_per_sec=tps,
        )

    def _live_complete(
        self,
        stage: str,
        topic: str,
        instruction: str,
        context: str,
        max_tokens: int,
    ) -> LLMResult:
        import requests  # local import so demo mode never needs the dependency

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个面向学生与独立创作者的工作流 agent 的子任务执行器。"
                    "输出要结构化、简洁，不编造事实与出处；不确定的内容明确标注待核实。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"任务主题: {topic}\n阶段: {stage}\n要求: {instruction}\n"
                    f"前序阶段摘要(截断): \n{context[:1200]}"
                ),
            },
        ]
        start = time.perf_counter()
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": 0.4,
            },
            timeout=self.timeout_s,
        )
        latency_ms = int((time.perf_counter() - start) * 1000)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"].strip()
        usage = data.get("usage") or {}
        out_tokens = int(usage.get("completion_tokens") or max(1, len(text) // 2))
        tps = self._record("live", self.model, latency_ms, out_tokens)
        return LLMResult(
            text=text,
            mode="live",
            model=self.model,
            latency_ms=latency_ms,
            tokens_per_sec=tps,
        )


def get_telemetry() -> dict:
    """Function-style /telemetry.json output for the front-end badge."""
    return TELEMETRY.snapshot()
