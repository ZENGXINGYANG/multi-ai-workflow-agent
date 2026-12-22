"""Run production functions with recording clients, never a model endpoint."""
import json
import os
import random
import sys
import types
import unittest
from unittest.mock import Mock, patch

from llm_client import LLMClient, LLMResult, TELEMETRY
from task_engine import STAGES, format_result_text, run_task_pipeline
from tests.fixtures import fixtures
from workflow_policy import build_context


class Recorder:
    provider_name = "synthetic"

    def __init__(self, outputs=("要点", "提纲", "草稿", "检查")):
        self.calls = []
        self.outputs = outputs

    def complete(self, **kwargs):
        text = self.outputs[len(self.calls)]
        self.calls.append(kwargs)
        return LLMResult(text, "demo", "fixed-mock", 1, None)


def response(text="回答", finish="stop"):
    reply = Mock()
    reply.json.return_value = {"choices": [{"message": {"content": text}, "finish_reason": finish}]}
    return reply


class ContextTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(build_context([]).text, "")

    def test_threshold_includes_headers(self):
        prefix = "\n[检索] "
        for n in (1199, 1200, 1201):
            body = "甲" * (n-len(prefix)-4) + "尾句。\n"
            with self.subTest(n=n), patch("workflow_policy._units", return_value=["尾句。"]) as units:
                c = build_context([("检索", body)])
                self.assertEqual(c.raw_chars, n)
                self.assertEqual(c.compressed, n > 1200)
                self.assertEqual(units.call_count, int(n > 1200))
                if n <= 1200:
                    self.assertEqual(c.text, prefix + body)
                self.assertLessEqual(len(c.text), 1200)

    def test_exact_whitespace(self):
        c = build_context([("A", " x \r\n\t "), ("B", "\n 乙  ")])
        self.assertEqual(c.text, "\n[A]  x \r\n\t \n[B] \n 乙  ")

    def test_oversize_run_and_late_reversal(self):
        history = [("一", "旧版在北门。" + "甲" * 4200 + "更正为东门。"),
                   ("二", "长" * 3750 + "尾部条件"), ("三", "初稿不得遗漏。")]
        c = build_context(history)
        for item in ("[一]", "[二]", "[三]", "旧版在北门。", "更正为东门。", "尾部条件", "初稿不得遗漏。"):
            self.assertIn(item, c.text)
        self.assertLessEqual(len(c.text), 1200)

    def test_latest_reinstatement(self):
        c = build_context([("一", "改为西门。改为东门。改为西门。" + "备注。" * 600)])
        self.assertLess(c.text.rindex("东门"), c.text.rindex("西门"))

    def test_rebuild_uses_full_history(self):
        cards = ("一。" * 900, "二。" * 600, "改为下周。", "完成")
        client = Recorder(cards)
        with patch("task_engine.build_context", wraps=build_context) as build:
            result = run_task_pipeline("提取主题", client)
        self.assertEqual(build.call_count, 4)
        self.assertEqual(result["cards"][3]["inputContext"]["rawChars"],
                         sum(len(c)+len(s[1])+4 for s,c in zip(STAGES,cards[:3])))
        self.assertIn("改为下周", client.calls[-1]["context"])
        self.assertIn("节选", client.calls[-1]["instruction"])
        self.assertEqual(tuple(c["content"] for c in result["cards"]), cards)

    def test_generated_boundaries(self):
        rng = random.Random(211)
        for i in range(100):
            history = [(str(k), "".join(rng.choices("一A。12；\n 📝3", k=rng.randrange(1, 2100))))
                       for k in range(i%3+1)]
            raw = "".join(f"\n[{k}] {t}" for k,t in history)
            c = build_context(history)
            self.assertLessEqual(len(c.text), 1200)
            self.assertEqual(c.raw_chars, len(raw))
            self.assertEqual(c, build_context(history))
            if len(raw) <= 1200:
                self.assertEqual(c.text, raw)


class GateTests(unittest.TestCase):
    def test_gate_before_any_pipeline_operation(self):
        with patch("task_engine.LLMClient") as client, patch("task_engine.extract_topic") as label, \
                patch("task_engine.route_advice") as route, patch("task_engine.build_context") as build:
            for trigger in ("终审", "哈希", "原句", "逐字", "材料门", "法条", "证据链", "金额",
                            "日期", "附件", "复 核", "ＳＨＡ－２５６", "高精度", "核对", "字节",
                            "精确核算", "verbatim", "複核", "锁定", "段号", "防串稿"):
                task = "  整理资料\r\n" + "不可回显" * 370 + trigger + "  "
                r = run_task_pipeline(task, task_kind="ordinary")
                self.assertEqual(r["task"], task)
                self.assertEqual((r["mode"],r["cards"],r["telemetry"]), ("hold",[],{}))
                self.assertNotIn("不可回显", format_result_text(r))
                self.assertNotIn("任务完成", format_result_text(r))
            for fn in (client,label,route,build):
                fn.assert_not_called()

    def test_unknown_and_manual(self):
        for text, kind in [("整理笔记","precision"),("整理笔记","unknown"),("整理笔记",None),
                           ("待处理","auto"),(" \n","ordinary")]:
            client = Recorder()
            self.assertEqual(run_task_pipeline(text, client, task_kind=kind)["status"], "hold")
            self.assertFalse(client.calls)

    def test_label_and_full_task(self):
        task = "  整理读书卡\t" + "要点。 " * 600 + "\r\n只列两项。  "
        client = Recorder()
        result = run_task_pipeline(task, client)
        self.assertEqual(len(result["topic"]),61)
        self.assertEqual(result["task"],task)
        self.assertEqual([q["topic"] for q in client.calls],[task]*4)
        self.assertEqual([q["stage"] for q in client.calls],[s[0] for s in STAGES])
        self.assertEqual(client.calls[0]["context"], "")

    def test_no_advice_in_prompt(self):
        client = Recorder()
        r = run_task_pipeline("整理卡片", client)
        self.assertEqual([c["routeAdvice"]["suggestedTier"] for c in r["cards"]],
                         ["light","light","large","large"])
        for c,q in zip(r["cards"],client.calls):
            self.assertIs(c["routeAdvice"]["applied"], False)
            self.assertEqual(set(q), {"topic","context","instruction","stage"})
            self.assertEqual(c["model"], "fixed-mock")

    def test_hard_task_never_advises_light(self):
        r = run_task_pipeline("翻译双关诗并保留韵脚", Recorder())
        self.assertTrue(all(c["routeAdvice"]["suggestedTier"]=="large" for c in r["cards"]))


class TransportTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.post = Mock(return_value=response())
        transport = patch.dict(sys.modules, {"requests": types.SimpleNamespace(post=self.post)})
        transport.start()
        self.addCleanup(transport.stop)
        # Only the HTTP serializer runs. No requests module, DNS or real keys.
        self.client = LLMClient("synthetic-only", "unchanged", "https://fixture.invalid", allow_live=True)

    def test_default_local_even_with_environment(self):
        os.environ.update(LLM_API_KEY="dummy",LLM_MODEL_ID="sample",WORKFLOW_ALLOW_LIVE="1")
        r = run_task_pipeline("整理卡片")
        self.assertEqual(r["mode"], "demo")
        self.assertEqual(r["provider"], "offline")
        self.assertNotIn("任务完成",format_result_text(r))
        self.assertIn("未调用模型",format_result_text(r))
        self.post.assert_not_called()

    def test_concrete_http_payload_and_one_model(self):
        task = "整理\r\n  读书卡。\t"
        outputs = [" 一  \r\n", "二。" * 1200, "三。改为星期五。", "四。"]
        self.post.side_effect = [response(x) for x in outputs]
        r = run_task_pipeline(task, self.client)
        self.assertEqual(r["mode"], "live")  # Protocol branch under a mocked transport.
        self.assertEqual(self.post.call_count, 4)
        self.assertEqual(self.client.model, "unchanged")
        self.assertEqual([c["content"] for c in r["cards"]],outputs)
        for i,call in enumerate(self.post.call_args_list):
            payload = call.kwargs["json"]
            self.assertEqual(payload["model"], "unchanged")
            self.assertEqual(payload["max_tokens"],350)
            msg = payload["messages"][1]["content"]
            self.assertIn("完整任务: "+task+"\n阶段:",msg)
            self.assertNotIn("suggestedTier",msg)
            context = msg.split("前序阶段材料: \n",1)[1]
            self.assertEqual(len(context), r["cards"][i]["inputContext"]["sentChars"])
            self.assertLessEqual(len(context),1200)
            if i==3:
                self.assertIn("改为星期五。",context)

    def test_long_task_at_wire(self):
        task = "生成摘要" + "甲" * 3600 + "\n尾部限制  "
        run_task_pipeline(task,self.client)
        self.assertEqual(self.post.call_count,4)
        for call in self.post.call_args_list:
            self.assertIn(task,call.kwargs["json"]["messages"][1]["content"])

    def test_direct_overflow_rejected(self):
        with self.assertRaises(ValueError):
            self.client.complete("review","文本","", "z"*1201)
        self.post.assert_not_called()

    def test_no_mixed_demo_after_error(self):
        self.post.side_effect=[response(),RuntimeError("私密错误示例")]
        r=run_task_pipeline("分析两者差异",self.client)
        self.assertEqual((r["mode"],self.post.call_count),("failed",2))
        self.assertNotIn("私密错误示例",json.dumps(r,ensure_ascii=False))
        self.assertNotIn("任务完成",format_result_text(r))

    def test_empty_and_truncated_output(self):
        for answer in (response(" "),response("不完整","length"),response("内容","content_filter")):
            self.post.reset_mock()
            self.post.return_value=answer
            self.assertEqual(run_task_pipeline("整理笔记",self.client)["status"],"failed")
            self.assertEqual(self.post.call_count,1)

    def test_telemetry_no_text_or_keys(self):
        run_task_pipeline("整理蓝色展台样例",self.client)
        log=json.dumps(TELEMETRY.records,ensure_ascii=False)
        self.assertNotIn("蓝色展台样例",log)
        self.assertNotIn("synthetic-only",log+repr(self.client))
        before=len(TELEMETRY.records)
        r=run_task_pipeline("终审蓝色展台样例",self.client)
        self.assertEqual(len(TELEMETRY.records),before)
        self.assertEqual(r["telemetry"],{})
        self.assertEqual(self.post.call_count,4)
