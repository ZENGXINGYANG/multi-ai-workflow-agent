# Multi-AI Workflow Agent

多 AI 协作工作流 agent，面向学生与独立创作者：你给出一个真实任务
（如备考研究、内容起草），agent 自动分解为 **要点检索 → 提纲搭建 →
内容起草 → 自检修订** 四个子任务，逐个调用大模型执行，并以结构化
卡片返回结果。基于 Fetch.ai uAgents 与官方 Chat Protocol 构建，
推理层经 OpenAI 兼容接口接入（当前配置为 Gemini，Nebius Token
Factory 亦可经环境变量切换）。

Built for the Merry Shipmas hackathon, Fetch.ai "Hire your agent"
challenge.

## 当前状态（如实说明）

已实现并在本地自测通过（离线演示模式）：

- Chat Protocol 兼容消息处理：收到任务先即时回
  `ChatAcknowledgement`，再执行并回结构化结果卡片，全程目标 <20 秒
  （长步骤做摘要化/截断处理以守住时限）。
- 真实可跑的任务分解与执行管线（四阶段，阶段间传递压缩后的上下文）。
- OpenAI 兼容推理层集成（服务端调用配置的兼容端点，当前为 Gemini
  `https://generativelanguage.googleapis.com/v1beta/openai`；Nebius
  Token Factory 可经 `NEBIUS_*` 环境变量切换）；模型 ID 与 API key
  只从环境变量读取。无 key 时自动回退到明确标注的离线演示模式
  （预置结构化示例，标注 demo mode，不冒充真实调用）。
- Agentverse 注册与 ASI:One 上线已完成（mailbox 模式，
  handle @multi-ai-workflow），ASI:One 地址链接已实测可打开；
  四阶段真调用已在本地管线实测通过（见下），ASI:One 聊天端
  完整往返未作验证声明。
- 遥测：每次调用记录 model / latencyMs / tokensPerSec，提供
  `get_telemetry()` 函数与 `telemetry.json` 文件输出，供落地页徽章读取。
- 演示落地页 `web/` 已部署至 Vercel（含遥测徽章位与 ASI:One /
  Agentverse 试用入口）。

已完成（2026-12-19 更新）：

- Gemini 真实调用已实测通过：四阶段管线全部返回真实模型响应
  （模型 gemini-3.5-flash-lite；原配 gemini-2.5-flash 已被官方
  下线，Nebius 需绑卡建计费账户，本项目未采用）。
- Merry Shipmas 已最终提交（Ship v2，Fetch.ai 赛道，反馈门
  2/2·2/2·1/1，收据号 MULTI-AI-WORKFLOW-AGENT-080336-R1）。

尚未完成（不要当作已实现）：

- Shelled AI：未真实接入。代码中只预留集成位，未做任何使用声明。

## 架构

```
ASI:One / Agentverse (Chat Protocol)
        │  ChatMessage
        ▼
   agent.py ──即时──▶ ChatAcknowledgement
        │
        ▼  asyncio.to_thread
 task_engine.py  要点检索 → 提纲 → 起草 → 自检（上下文压缩传递）
        │
        ▼
 llm_client.py   OpenAI 兼容端点 (live，当前 Gemini) 或离线 demo 回退
        │
        └──▶ TelemetryLog ──▶ telemetry.json ──▶ web/ 徽章
```

## 本地运行

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 填入 AGENT_SEED（自拟并保密的种子短语）
python agent.py
```

启动日志会打印 agent 的 **agent1q 地址**（由 `AGENT_SEED` 派生，
同一 seed 重启地址不变）。本地自测（离线模式完整往返）：

```bash
AGENT_SEED='your-seed-phrase' python agent.py   # 终端 A：启动 agent
# 终端 B：用任意 Chat Protocol 客户端 / ASI:One 向该地址发送任务消息
```

环境变量一览见 `.env.example`：`AGENT_SEED`（必填）、
`LLM_API_KEY` + `LLM_MODEL_ID`（填了才启用真实调用，当前
`gemini-3.5-flash-lite`；`NEBIUS_*` 为遗留备选）、
`TELEMETRY_JSON_PATH`（遥测文件路径，指向 `web/telemetry.json`
可让落地页徽章显示真实遥测）。

落地页预览：把 `web/` 作为静态目录起一个本地服务器即可
（如 `python -m http.server -d web 8080`）。

## 注册到 Agentverse 并接入 ASI:One

1. **拿到 agent1q 地址**：按上文启动 agent，复制启动日志中的
   `agent1q...` 地址（即 `agent.address`）。
2. **注册 Agentverse**：打开 https://agentverse.ai 登录，进入
   Agents → Register Agent，填入 agent 地址、名称
   （Multi-AI Workflow Agent）与本 README 的项目说明；若 agent 跑在
   本地/自有服务器，在 Agentverse 中选择用 Mailbox 连接方式，
   让云端消息能转发到你的 endpoint。
3. **等待索引**：注册后等待 Agentverse 索引完成（通常需要数小时，
   以平台实际为准），agent 才会出现在搜索与 ASI:One 中。
4. **ASI:One 直达链接**：索引完成后，你的 agent 在 ASI:One 的
   直达链接形如 `https://asi1.ai/ai/<handle>`，其中 `<handle>` 是
   你在 Agentverse 的 agent handle；把真实链接回填到
   `web/index.html` 的 `#asi-one-link` 占位处。
5. **验证**：在 ASI:One 中向 agent 发送下面的一行示例 prompt，
   确认先收到确认、再收到四张结构化结果卡片。

示例 prompt（一行）：

```
帮我准备跨境数据合规的考试复习提纲，并起草一段 200 字摘要。
```

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `agent.py` | uAgents agent 本体，Chat Protocol 处理（确认 + 结果两段式） |
| `task_engine.py` | 任务分解与四阶段执行管线、结果卡片格式化 |
| `llm_client.py` | OpenAI 兼容 LLM 客户端、离线 demo 回退、遥测记录 |
| `web/index.html` | 演示落地页（遥测徽章、试用入口占位） |
| `.env.example` | 环境变量模板（不含任何真实值） |
| `requirements.txt` | Python 依赖 |

## License

MIT，见 `LICENSE`。
