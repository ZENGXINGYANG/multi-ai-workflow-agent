"""Task decomposition and execution pipeline.

A user task (e.g. exam-prep research, content drafting) is decomposed
into four stages -- research -> outline -> draft -> review -- and each
stage is executed through the LLM client. Stage outputs are condensed
(summarised/truncated) before being passed on, which keeps the whole
round trip inside the <20s chat budget.

The pipeline is transport-agnostic: agent.py calls it for chat
messages, and self-tests can call it directly.
"""

from __future__ import annotations

import time

from llm_client import LLMClient, TELEMETRY

STAGES: list[tuple[str, str, str]] = [
    # (stage key, card title, instruction for the model)
    ("research", "要点检索", "列出完成该任务必须掌握/查清的要点，分条给出，标注待核实项。"),
    ("outline", "提纲搭建", "基于要点给出可直接执行的提纲结构，注明每部分的字数或时间分配。"),
    ("draft", "内容起草", "按提纲起草正文初稿，结论先行，事实性表述注明出处或标待核实。"),
    ("review", "自检修订", "逐项自检：结构、要点覆盖、事实风险、格式；给出修订后的问题清单。"),
]

_CONTEXT_LIMIT = 1200  # chars of prior-stage context passed forward


def extract_topic(task_text: str, limit: int = 60) -> str:
    topic = " ".join(task_text.strip().split())
    return topic if len(topic) <= limit else topic[:limit] + "…"


def run_task_pipeline(task_text: str, client: LLMClient | None = None) -> dict:
    """Execute the full pipeline for one user task.

    Returns a structured result dict with one card per stage, the mode
    actually used ("live" only if every stage ran live), total elapsed
    time, and the latest telemetry snapshot.
    """
    client = client or LLMClient()
    topic = extract_topic(task_text)
    started = time.perf_counter()

    cards: list[dict] = []
    context = ""
    modes: list[str] = []
    for stage_key, title, instruction in STAGES:
        result = client.complete(
            stage=stage_key,
            topic=topic,
            instruction=instruction,
            context=context,
        )
        modes.append(result.mode)
        cards.append(
            {
                "stage": stage_key,
                "title": title,
                "content": result.text,
                "mode": result.mode,
                "latencyMs": result.latency_ms,
            }
        )
        # Condense before passing forward to keep latency bounded.
        context = (context + f"\n[{title}] " + result.text)[:_CONTEXT_LIMIT]

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    overall_mode = "live" if all(m == "live" for m in modes) else "demo"
    return {
        "task": task_text,
        "topic": topic,
        "mode": overall_mode,
        "provider": client.provider_name,
        "elapsedMs": elapsed_ms,
        "cards": cards,
        "telemetry": TELEMETRY.snapshot(),
    }


def format_result_text(result: dict) -> str:
    """Render the structured result as one chat message (card-style text)."""
    mode_note = (
        f"live（{result.get('provider', 'LLM')} 真实调用）"
        if result["mode"] == "live"
        else "demo（离线示例，未配置 LLM key，结果不代表真实模型输出）"
    )
    lines = [
        f"✅ 任务完成 · {result['topic']}",
        f"执行模式：{mode_note} · 总耗时 {result['elapsedMs']} ms",
        "",
    ]
    for idx, card in enumerate(result["cards"], start=1):
        lines.append(f"— 卡片 {idx} · {card['title']} —")
        lines.append(card["content"])
        lines.append("")
    tel = result.get("telemetry") or {}
    if tel.get("model"):
        lines.append(
            f"遥测（最近调用）：model={tel['model']} · latencyMs={tel['latencyMs']} "
            f"· tokensPerSec={tel['tokensPerSec']}"
        )
    return "\n".join(lines).strip()
