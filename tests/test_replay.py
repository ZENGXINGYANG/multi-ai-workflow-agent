"""Paired replay. Endpoints and chat transport are never invoked."""
from collections import Counter
import unittest

from task_engine import STAGES, run_task_pipeline
from tests.fixtures import fixtures
from tests.test_pipeline import Recorder


def replay(seed=1217):
    stats = Counter()
    for case in fixtures(seed):
        client = Recorder(case.cards)
        result = run_task_pipeline(case.text, client)
        if case.protected:
            if result["mode"]!="hold" or result["task"]!=case.text or client.calls:
                raise AssertionError(case.cid)
            stats["holds"] += 1
            continue
        if len(client.calls)!=4 or any(r["topic"]!=case.text for r in client.calls):
            raise AssertionError(case.cid)
        if any(c["routeAdvice"]["applied"] or c["model"]!="fixed-mock" for c in result["cards"]):
            raise AssertionError("model changed")
        old = ""
        for stage, item in zip(STAGES,case.cards[:3]):
            old = (old+f"\n[{stage[1]}] "+item)[:1200]
        new = client.calls[-1]["context"]
        prefix = "stress" if case.band=="stress" else "main"
        stats[prefix+"_cases"]+=1
        stats[prefix+"_old"]+=sum(f in old for g in case.gold for f in g)
        stats[prefix+"_new"]+=sum(f in new for g in case.gold for f in g)
        stats[prefix+"_old_stale"]+=int(case.gold[0][0] in old and case.gold[2][0] not in old)
        stats[prefix+"_new_stale"]+=int(case.gold[0][0] in new and case.gold[2][0] not in new)
        stats[prefix+"_constraint"]+=int(case.constraint in client.calls[-1]["topic"])
        stats["observed"]+=len(client.calls)
        stats["compressed"]+=sum(c["inputContext"]["compressed"] for c in result["cards"])
    return stats


class ReplayTests(unittest.TestCase):
    def test_paired_152(self):
        s = replay()
        print("Synthetic paired replay:",dict(s))
        self.assertEqual((s["main_cases"],s["stress_cases"],s["holds"]),(96,32,24))
        self.assertEqual((s["main_constraint"],s["stress_constraint"]),(96,32))
        self.assertEqual(s["observed"],512)
        self.assertGreaterEqual(s["main_new"],863)
        self.assertGreater(s["stress_new"],s["stress_old"])
        self.assertEqual(s["main_new_stale"],0)

    def test_more_seeds(self):
        for seed in (1,2,3,4,5):
            s = replay(seed)
            self.assertEqual(s["holds"],24)
            self.assertGreater(s["main_new"],s["main_old"])
            self.assertEqual(s["main_constraint"],96)

    def test_dense_unrelated_list_cannot_be_lossless(self):
        # Different dense records can all matter. No claim of lossless compression.
        lines=[f"编号{i}的行程第{i+2}站，时间待核。" for i in range(300)]
        client=Recorder(("\n".join(lines),"方案待核。","更正为次日出发。","自检。"))
        r=run_task_pipeline("整理社团行程",client)
        self.assertTrue(r["cards"][-1]["inputContext"]["compressed"])
        ctx=client.calls[-1]["context"]
        self.assertLess(sum(l in ctx for l in lines),len(lines))
        self.assertIn("更正为次日出发。",ctx)
