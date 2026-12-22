"""Four stages with an independent hold gate and bounded prior-card context."""

from __future__ import annotations

import time

from llm_client import LLMClient, TELEMETRY
from workflow_policy import build_context, hold_reason, route_advice

STAGES: list[tuple[str, str, str]] = [
    # (stage key, card title, instruction for the model)
    ("research", "要点检索", "列出完成该任务必须掌握/查清的要点，分条给出，标注待核实项。"),
    ("outline", "提纲搭建", "基于要点给出可直接执行的提纲结构，注明每部分的字数或时间分配。"),
    ("draft", "内容起草", "按提纲起草正文初稿，结论先行，事实性表述注明出处或标待核实。"),
    ("review", "自检修订", "逐项自检：结构、要点覆盖、事实风险、格式；给出修订后的问题清单。"),
]


def extract_topic(task_text: str, limit: int = 60) -> str:
    topic = " ".join(task_text.strip().split())
    return topic if len(topic) <= limit else topic[:limit] + "…"


def run_task_pipeline(
    task_text: str, client: LLMClient | None = None, *, task_kind: str = "auto",
) -> dict:
    """Run the ordinary pipeline or return a local HOLD before touching any client."""
    started = time.perf_counter()
    reason = hold_reason(task_text, task_kind)
    if reason:
        # Preserve the exact input in memory. Never echo it in chat or telemetry.
        return {
            "task": task_text, "topic": "", "mode": "hold", "status": "hold",
            "holdReason": reason, "provider": None, "cards": [], "telemetry": {},
            "elapsedMs": int((time.perf_counter() - started) * 1000),
        }

    if client is None:
        client = LLMClient()
    cards: list[dict] = []
    history: list[tuple[str, str]] = []
    failed = False
    for stage_key, title, instruction in STAGES:
        context = build_context(history)
        advice = route_advice(task_text, stage_key)
        if context.compressed:
            instruction += "前序内容为节选，缺失部分标待核，不得声称已完整核查。"
        # Keep the existing client's call signature. 'topic' carries the full task.
        result = client.complete(
            stage=stage_key, topic=task_text, instruction=instruction, context=context.text,
        )
        failed = (bool(getattr(result, "failed", False))
                  or result.mode not in ("live", "demo")
                  or not result.text.strip()
                  or bool(cards and result.mode != cards[0]["mode"]))
        cards.append({
            "stage": stage_key, "title": title, "content": result.text,
            "mode": result.mode, "latencyMs": result.latency_ms,
            "model": getattr(result, "model", None), "routeAdvice": advice,
            "inputContext": {"rawChars": context.raw_chars, "sentChars": len(context.text),
                             "compressed": context.compressed},
        })
        if failed:
            break
        history.append((title, result.text))

    mode = "failed" if failed else cards[0]["mode"]
    return {
        "task": task_text, "topic": extract_topic(task_text), "mode": mode,
        "status": "complete" if mode == "live" else mode,
        "provider": client.provider_name,
        "elapsedMs": int((time.perf_counter() - started) * 1000),
        "cards": cards, "telemetry": TELEMETRY.snapshot(),
    }


def format_result_text(result: dict) -> str:
    """Render only material appropriate to the terminal state."""
    if result["mode"] == "hold":
        return ("任务已暂停，未调用模型。高精度复核或类别不明的任务需要独立核查。"
                "请保留完整原件，本次没有复核结论。")
    if result["mode"] == "failed":
        return "阶段执行失败或返回不完整，流程已停止。没有生成可放行的复核结果。"
    live = result["mode"] == "live"
    heading = "任务完成" if live else "离线演示"
    mode_note = (f"live（{result.get('provider', 'LLM')} 真实调用）" if live
                 else "demo（本地模板，未调用模型，不构成复核结论）")
    lines = [
        f"{heading} · {result['topic']}",
        f"执行模式为 {mode_note} · 总耗时 {result['elapsedMs']} ms",
        "",
    ]
    if any(c.get("inputContext", {}).get("compressed") for c in result["cards"]):
        lines.append("部分阶段使用了前序节选，请回查原件。")
    for idx, card in enumerate(result["cards"], start=1):
        lines.extend([f"— 卡片 {idx} · {card['title']} —", card["content"], ""])
    return "\n".join(lines).strip()
