"""Pure local policy. No client, credentials, disk I/O or model selection."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re
import unicodedata

CONTEXT_LIMIT = 1200

_PRECISION = re.compile(
    r"附件|最后检查|最终检查|审校|审稿|验收|对照原稿|检查原稿|复查|校对|高精度|精确(?:核|比|校|复)|终审|复审|复核|核对|核验|校验|逐字|逐句|逐项比对|"
    r"锁定|原句|引文|原文|原件|照录|哈希值|禁查|逐段|逐行|审阅证据|段落编号|原样|不得改动|一字不差|材料门|身份门|段号|双锚|"
    r"防串稿|哈希|散列值|字节|复算|法条|证据链|金额|日期|保密|审计|"
    r"sha[-‐‑–—_]?256|checksum|verbatim|exactmatch|exactreview|byteforbyte|"
    r"highprecision|proofread|finalreview|hashcheck|精密审校|定点审校|"
    r"終審|複核|復核|核對|驗證碼|逐條比對|字節|證據鏈|金額"
)
_ROUTINE = re.compile(
    r"整理|梳理|归类|分类|总结|提纲|摘要|起草|翻译|改写|提取|练习|计划|"
    r"比较|对比|分析|设计|写作|写一|生成|介绍|解释|讲解|列出|复习|学习|"
    r"阅读|清单|准备|概括|课程|草稿|构思|笔记|创作|写篇|撰写|"
    r"summarize|outline|draft|translate|classify|explain|organize|write"
)


def hold_reason(text: str, kind: str = "auto") -> str | None:
    """Only inspect a normalized copy. A manual flag can tighten, never override risk."""
    if kind == "precision":
        return "precision_requested"
    if kind not in ("auto", "ordinary") or not text.strip():
        return "unclassified"
    scan = re.sub(r"[\s\u200b-\u200f\ufeff]+", "", unicodedata.normalize("NFKC", text)).lower()
    if _PRECISION.search(scan):
        return "precision_signal"
    if kind == "auto" and not _ROUTINE.search(scan):
        return "unclassified"
    return None


def route_advice(task: str, stage: str) -> dict:
    """For observation only. No model ID or executable routing action is returned."""
    if stage not in ("research", "outline"):
        tier, reason = "large", "writing_or_review"
    elif len(task) > 150 or re.search("冲突|比较|复杂|分析|隐含|矛盾|因果|争议|双关|推理", task):
        tier, reason = "large", "complex"
    elif re.match(r"\s*(整理|归类|提取|翻译|分类)", task):
        tier, reason = "light", "simple_candidate"
    else:
        tier, reason = "large", "uncertain"
    return {"suggestedTier": tier, "reason": reason, "applied": False}


@dataclass(frozen=True)
class Context:
    text: str
    raw_chars: int

    @property
    def compressed(self) -> bool:
        return self.raw_chars > CONTEXT_LIMIT


_CHANGE = re.compile(r"改为|更正|修订|作废|撤销|替换|取消|勘误|更新为|纠正|调整为|corrected|supersedes", re.I)
_RULE = re.compile(r"不|禁止|待核|尚未|仅限|限时|必须|不得|除外|例外|保留|须|截止|除非|注意|never|must|except|pending", re.I)
_NUMBER = re.compile(r"\d+")
_ORIGINAL = re.compile(r"初版|原定|原先|原为|原方案|旧版|previously", re.I)
_BREAK = re.compile(r"(?<=[。！？!?；;])|(?<=\.)\s+")


def _units(body: str, quota: int):
    """Prefer intact sentences. Mark fragments of oversized unbroken text."""
    for line in body.splitlines():
        if not line.strip():
            continue
        for sentence in _BREAK.split(line):
            if not sentence.strip():
                continue
            if len(sentence) <= quota:
                yield sentence
                continue
            # Small windows leave room for both ends and a correction. Never join
            # non-contiguous snippets into what looks like a continuous quotation.
            width = max(32, (quota - 12) // 3)
            for pos in range(0, len(sentence), width):
                yield (("…" if pos else "") + sentence[pos:pos + width]
                       + ("…" if pos + width < len(sentence) else ""))


def build_context(history: list[tuple[str, str]]) -> Context:
    """Always rebuild from complete preceding cards, including the draft for review."""
    headers = [f"\n[{title}] " for title, _ in history]
    raw = "".join(h + body for h, (_, body) in zip(headers, history))
    if len(raw) <= CONTEXT_LIMIT:
        return Context(raw, len(raw))

    room = CONTEXT_LIMIT - sum(map(len, headers))
    quota = room // len(history)
    if quota < 48:
        raise ValueError("stage headings exceed context budget")
    ranked = []
    selected = [{} for _ in history]
    used = [0] * len(history)
    for i, (_, body) in enumerate(history):
        # Keep the last instance: a later reinstatement must follow its reversal.
        pieces = list(_units(body, quota))
        pieces = list(dict.fromkeys(reversed(pieces)))[::-1]
        # Deprioritize repeated list templates that differ only in numbers.
        forms = [_NUMBER.sub("#", part) for part in pieces]
        counts = Counter(forms)
        for j, part in enumerate(pieces):
            priority = (10 * bool(_CHANGE.search(part)) + 4 * bool(_RULE.search(part))
                        + 2 * bool(_NUMBER.search(part)) + (j in (0, len(pieces) - 1))
                        + 2 * bool(_ORIGINAL.search(part)))
            if counts[forms[j]] >= 3 and not _CHANGE.search(part):
                priority -= 7
            # Later corrections win ties. Render in original stage and source order.
            ranked.append((-priority, -i, -j if priority >= 10 else j, j, part))
    ranked.sort()
    remaining = room
    for shared in (False, True):
        for _, neg_i, _, j, part in ranked:
            i = -neg_i
            cost = len(part) + int(bool(selected[i]))
            if j in selected[i] or cost > remaining or (not shared and used[i] + cost > quota):
                continue
            selected[i][j] = part
            used[i] += cost
            remaining -= cost
    text = "".join(h + "\n".join(parts[j] for j in sorted(parts))
                   for h, parts in zip(headers, selected))
    if len(text) > CONTEXT_LIMIT:
        raise ValueError("invalid context budget")
    return Context(text, len(raw))
