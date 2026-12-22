"""Multi-AI Workflow Agent -- Fetch.ai uAgents agent with Chat Protocol.

Behaviour on each incoming ChatMessage:
  1. A ChatAcknowledgement is sent back IMMEDIATELY (before any work).
  2. The task text is decomposed and executed by task_engine
     (research -> outline -> draft -> review), backed by an
     OpenAI-compatible LLM API (Gemini by default) only with explicit opt-in,
     otherwise by an explicitly labelled offline demo mode.
  3. A structured, card-style ChatMessage with the result is sent.

Configuration (environment variables only -- never hard-code secrets):
  AGENT_SEED       Required. The agent's seed phrase; the agent1q
                   address is derived from it. Keep it private.
  AGENT_NAME       Optional. Default "multi-ai-workflow-agent".
  AGENT_PORT       Optional. Default 8000.
  WORKFLOW_ALLOW_LIVE  Must be exactly 1 to enable live calls.
  LLM_API_KEY      Optional. For live LLM calls (OpenAI-compatible).
  LLM_MODEL_ID     Required for live mode. Model id at the provider.
  LLM_BASE_URL     Optional. Defaults to the Gemini endpoint.
  NEBIUS_API_KEY / NEBIUS_MODEL_ID  Legacy alternative (Nebius backend).
  TELEMETRY_JSON_PATH  Optional. Where to write telemetry.json after
                   each task (default ./telemetry.json). Point it at
                   web/telemetry.json when serving the landing page.

Run:  python agent.py
On startup the agent prints its agent1q address -- copy it into
Agentverse when registering (see README.md).
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timezone
from uuid import uuid4

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
    chat_protocol_spec,
)

from llm_client import LLMClient, TELEMETRY
from task_engine import format_result_text, run_task_pipeline

SEED = os.environ.get("AGENT_SEED")
if not SEED:
    sys.exit(
        "AGENT_SEED is not set. Set it to a private seed phrase first "
        "(see .env.example). The agent address is derived from it; "
        "this program never generates or stores seeds for you."
    )

AGENT_NAME = os.environ.get("AGENT_NAME", "multi-ai-workflow-agent")
AGENT_PORT = int(os.environ.get("AGENT_PORT", "8000"))
TELEMETRY_JSON_PATH = os.environ.get("TELEMETRY_JSON_PATH", "telemetry.json")

_mailbox = os.environ.get("AGENT_MAILBOX", "").lower() in ("1", "true", "yes")
if _mailbox:
    agent = Agent(
        name=AGENT_NAME,
        seed=SEED,
        mailbox=True,
    )
else:
    agent = Agent(
        name=AGENT_NAME,
        seed=SEED,
        port=AGENT_PORT,
        endpoint=[f"http://127.0.0.1:{AGENT_PORT}/submit"],
    )

chat_proto = Protocol(spec=chat_protocol_spec)
llm_client = LLMClient(allow_live=os.environ.get("WORKFLOW_ALLOW_LIVE") == "1")


def _extract_text(msg: ChatMessage) -> str:
    parts = [c.text for c in msg.content if isinstance(c, TextContent)]
    return "\n".join(parts)


@chat_proto.on_message(ChatMessage)
async def handle_chat_message(ctx: Context, sender: str, msg: ChatMessage) -> None:
    # 1) Instant acknowledgement -- always first, before any execution.
    await ctx.send(
        sender,
        ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc),
            acknowledged_msg_id=msg.msg_id,
        ),
    )

    task_text = _extract_text(msg)
    has_attachment = any(not isinstance(c, TextContent) for c in msg.content)
    if not task_text.strip() and not has_attachment:
        await ctx.send(
            sender,
            ChatMessage(
                timestamp=datetime.now(timezone.utc),
                msg_id=uuid4(),
                content=[
                    TextContent(
                        type="text",
                        text=(
                            "你好，我是 Multi-AI Workflow Agent。把一个真实任务发给我即可，"
                            "例如：「帮我准备跨境数据合规的考试复习提纲，并起草一段 200 字摘要。」"
                            "我会把任务拆成 要点检索 → 提纲 → 起草 → 自检 四步并返回结构化结果卡片。"
                        ),
                    )
                ],
            ),
        )
        return

    # 2) Execute (blocking pipeline runs in a worker thread).
    result = None
    try:
        result = await asyncio.to_thread(
            run_task_pipeline, task_text, llm_client,
            task_kind="precision" if has_attachment else "auto",
        )
        for card in result["cards"]:
            advice = card["routeAdvice"]
            ctx.logger.info(
                f"stage={card['stage']} suggested={advice['suggestedTier']} "
                f"reason={advice['reason']} applied=false"
            )
        reply_text = format_result_text(result)
    except Exception:  # keep input and provider diagnostics out of replies
        ctx.logger.warning("task pipeline failed")
        reply_text = "任务执行出错，已停止，未生成复核结论。"

    # Refresh telemetry.json for the landing-page badge.
    try:
        if result and result["cards"]:
            TELEMETRY.write_json(TELEMETRY_JSON_PATH)
    except Exception:
        ctx.logger.warning("could not write telemetry file", exc_info=True)

    # 3) Structured result.
    await ctx.send(
        sender,
        ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=[TextContent(type="text", text=reply_text)],
        ),
    )


@chat_proto.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement) -> None:
    ctx.logger.info(f"ack from {sender} for {msg.acknowledged_msg_id}")


agent.include(chat_proto, publish_manifest=True)


@agent.on_event("startup")
async def on_startup(ctx: Context) -> None:
    ctx.logger.info(f"{AGENT_NAME} address: {agent.address}")
    ctx.logger.info(
        "LLM mode: "
        + ("demo (offline examples)" if llm_client.demo_mode else f"live via {llm_client.provider_name} model {llm_client.model}")
    )


if __name__ == "__main__":
    agent.run()
