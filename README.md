# 多 AI 工作流本地改造版

基于 main 快照 `11b1abf9b842f23390a51e5048daac9d5b942161`。本版仅做本地验证，未部署。原仓库的上线记录和网页链接对应原项目。

## 快速验证

Windows 解压后双击 **run_windows.cmd**，会先跑测试，再展示普通任务和高精度任务各一例。只需 Python 3.10 及以上版本。无须 SDK、密钥或网络。也可在解压后的项目目录运行以下命令。

```bash
python -I -B -X utf8 check_local.py
python -I -B -X utf8 local_run.py
```

两条命令分别执行回归和固定样本演示。macOS 或 Linux 可用 python3。演示显示各阶段输入长度和建议档位。模型回答为合成回放。

**请勿把 agent.py 当作离线验证入口。** 它保留了原项目的网络聊天功能，启动后可能对外通信。离线入口不会启动它。原项目说明中提到的部署、订阅和注册步骤均不属于本次改造。

## 四项行为

- 聊天入口保留文本段内部和首尾空白，不同文本段之间插入一个换行。60 字标题仅用来展示。原始任务通过原有 complete 的 topic 参数独立传入四步，不占前序上下文的 1200 字符配额。
- 每步从完整前序卡片重建材料，阶段标题和换行计入字符数。长度不超过 1200 时原样通过。超限后按阶段分配字符，抽取更正、限制、原安排与数字，去重并降低重复编号模板的优先级，然后共享余量。超长连续文本的片段用省略号标记。节选可能遗漏内容，模型也有自己的输入上限。客户端拒绝未经处理的超长前序材料，避免二次静默截断。
- 独立保护在生成标题、压缩、记录建议和调用客户端前执行。终审、逐字、证据链、金额、哈希、附件等信号或无法分类的输入会暂停。非文本附件不解析、不回传，原件留在来处。程序接入已知高精度任务时请显式传 task_kind="precision"。即使标为 ordinary，风险词仍然生效。规则可能漏判或误拦，不能替代来源标记和人工复核。
- 路由仅保存在每张卡片的 routeAdvice 和聊天运行日志。applied 固定为 false。只记录建议档位及原因代码，不写任务原文到遥测。建议不发送给模型，不切换模型、不调用分类服务。遇到生成超限、空响应或请求失败，停止后续步骤。

## 本地接入

```python
from task_engine import run_task_pipeline

example = run_task_pipeline("整理读书会讨论顺序。")
print(example["mode"], example["cards"][0]["routeAdvice"])
protected = run_task_pipeline("请检查这份文稿。", task_kind="precision")
assert protected["status"] == "hold" and not protected["cards"]
```

结果的 task 保留原始输入，调用方不要把整个结果写入共享日志。hold 表示暂停并等待完整原件的独立核验，failed 表示流程中止，demo 为示例。仅 live 表示四阶段都得到模型响应，仍不能当作专业审核通过。调用方应从 run_task_pipeline 进入，直接调用底层客户端不经过任务分级。

LLMClient 默认 allow_live=False，忽略已有模型凭据。只有另外明确授权后才考虑真实测试。聊天入口要求 WORKFLOW_ALLOW_LIVE 精确等于 1 且模型和密钥均就绪。直接使用默认工作流不会自动读取该开关。传入自定义客户端时，由调用者负责其网络行为。

## 文件

| 文件 | 用途 |
|---|---|
| workflow_policy.py | 离线保护、前序材料抽取、建议档位 |
| task_engine.py | 四阶段编排和状态 |
| llm_client.py | 默认离线、完整提示、响应检查 |
| agent.py | 保留文本、附件保护和日志 |
| tests/ | 模拟聊天、请求体、边界和上一轮合成回放 |
| check_local.py、local_run.py | 无联网依赖的测试和演示入口 |

---

## 以下为原项目历史说明

下文原样保留原仓库说明，运行行为以本页上半部分及改造代码为准。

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
