"""Offline example using fabricated cards, never a provider or the chat SDK."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from llm_client import LLMResult
    from task_engine import format_result_text, run_task_pipeline

    class Replay:
        provider_name = "offline"

        def __init__(self):
            self.inputs = []

        def complete(self, *, stage, topic, instruction, context):
            self.inputs.append((topic, context))
            outputs = {
                "research": "原定北门集合。\n" + "周末阅读活动的背景资料供讨论。\n" * 80,
                "outline": "先签到，后讨论。发言每人三分钟。",
                "draft": "更正为东门集合，北门安排作废。",
                "review": "仅观察传入内容，不生成判断。",
            }
            return LLMResult(outputs[stage], "demo", "offline-replay", 0, None)

    client = Replay()
    task = ("整理读书会讨论安排。请按抵达、签到、阅读、发言四个环节给出简明建议，"
            "说明每个环节的准备工作并区分已知信息和推测。\n末条要求为只交付三条。")
    result = run_task_pipeline(task, client)
    print("合成卡片回放，未调用模型。\n")
    for c in result["cards"]:
        info = c["inputContext"]
        tier = {"light":"轻量档", "large":"大模型档"}[c["routeAdvice"]["suggestedTier"]]
        print(f"{c['title']}   前序材料 {info['rawChars']} → {info['sentChars']} 字符"
              f"   建议{tier}，未切换")
    print("\n完整任务抵达四个阶段", sum(t == task for t, _ in client.inputs), "/ 4")
    print("复核阶段可见后续更正", "是" if "更正为东门集合" in client.inputs[-1][1] else "否")
    print("\n高精度任务拦截示例")
    print(format_result_text(run_task_pipeline("逐字复核锁定原句。", client)))
