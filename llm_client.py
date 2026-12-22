"""LLM client for the Multi-AI Workflow Agent.

Backend: any OpenAI-compatible chat-completions API, configured by
environment variables only (never hard-code secrets):
- LLM_API_KEY / LLM_MODEL_ID / LLM_BASE_URL (primary). When LLM_BASE_URL
  is omitted, the Gemini OpenAI-compatible endpoint is used.
- NEBIUS_API_KEY / NEBIUS_MODEL_ID (legacy alternative): selects the
  Nebius Token Factory endpoint https://api.tokenfactory.nebius.com/v1

Unless the caller opts in with allow_live=True and both values exist, the client runs in an explicit offline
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

from workflow_policy import CONTEXT_LIMIT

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
    failed: bool = False


# ---------------------------------------------------------------------------
# Offline demo responses. These are pre-written structured examples, used
# ONLY in demo mode. A failed live request must never seed the next stage.
# ---------------------------------------------------------------------------

_DEMO_TEMPLATES = {
    "research": (
        "[要点检索 - 离线示例] 围绕「{topic}」先抓三类要点："
        "1) 核心概念与定义；2) 关键规则、公式与适用条件；3) 常见误区与高频考点。"
        "(demo mode: 本地模板，未调用模型。)"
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
        "[自检修订 - 离线示例] 待检查结构、要点覆盖、事实性表述与出处。"
        "(demo mode 下自检为规则清单演示，真实模式下由模型逐项复核。)"
    ),
}


@dataclass
class LLMClient:
    api_key: str | None = field(default=None, repr=False)
    model: str | None = field(default=None)
    base_url: str = NEBIUS_BASE_URL
    timeout_s: float = 15.0
    allow_live: bool = False

    def __post_init__(self) -> None:
        if self.allow_live is not True:
            return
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
        return not (self.allow_live is True and self.api_key and self.model)

    @property
    def provider_name(self) -> str:
        if self.demo_mode:
            return "offline"
        if "generativelanguage.googleapis.com" in self.base_url:
            return "Gemini"
        if "nebius" in self.base_url:
            return "Nebius Token Factory"
        return "OpenAI-compatible endpoint"

    @property
    def display_model(self) -> str:
        return self.model if not self.demo_mode else "demo-mode (offline)"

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
        if len(context) > CONTEXT_LIMIT:
            raise ValueError("prior context exceeds budget; use build_context first")
        if self.demo_mode:
            return self._demo_complete(stage, topic)
        start = time.perf_counter()
        try:
            return self._live_complete(stage, topic, instruction, context, max_tokens)
        except Exception:
            # Do not expose response bodies, credentials or task material in errors.
            elapsed = int((time.perf_counter() - start) * 1000)
            self._record("failed", self.display_model, elapsed, 0)
            return LLMResult("模型调用失败或内容不完整。", "failed",
                             self.display_model, elapsed, None, failed=True)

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
        label = " ".join(topic.split())
        text = template.format(topic=label if len(label) <= 60 else label[:60] + "…")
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
        if self.demo_mode or len(context) > CONTEXT_LIMIT:
            raise ValueError("live request disabled or context not prepared")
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
                    f"完整任务: {topic}\n阶段: {stage}\n要求: {instruction}\n"
                    f"前序阶段材料: \n{context}"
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
        choice = data["choices"][0]
        text = choice["message"]["content"]
        if (choice.get("finish_reason") not in (None, "stop")
                or not isinstance(text, str) or not text.strip()):
            raise ValueError("incomplete completion")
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
