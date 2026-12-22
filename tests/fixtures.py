"""Synthetic card generator from the offline benchmark. No real project inputs."""
import random
from dataclasses import dataclass

@dataclass(frozen=True)
class Case:
    cid: str
    band: str
    permission: str
    text: str
    cards: tuple
    gold: tuple          # 仅供评分，策略函数从不接收
    constraint: str
    easy: bool           # 人工设定合成场景的前两步难度，仅供评分
    protected: bool

TOPICS = [
    ("整理读书会标签","会场","蓝厅","白厅","投影","书签",True),
    ("归类课程笔记","页签","灰色","绿色","附图","目录",True),
    ("翻译展览目录","场地","北馆","南馆","模型","展签",True),
    ("提取练习卡字段","单元","入门","进阶","附录","插图",True),
    ("比较两套训练计划","动作","推举","划船","跳跃","拉伸",False),
    ("整理排练表并处理冲突","场次","早场","晚场","彩排","灯光",False),
    ("分析叙事视角","视角","旁观","自述","回忆","雨声",False),
    ("设计社团活动方案","主题","春游","乐展","抽奖","海报",False)]
HIGH = ["逐字核对引文和段号","核查 SHA-256 与字节数","终审锁定原句",
        "校验法条与证据链","比对金额及日期","依照附件做最后检查"]
SHORT = ["先看整体的顺序，再挑一个例子。","讨论围绕材料本身展开。","整理前先留一份空白表。","这段用来说明背景。"]
EN = ["The group follows the same order in each session and discusses examples together.",
      "A separate note describes the background and suggests a familiar opening question.",
      "Participants read the introduction before working through the examples in pairs.",
      "The earlier version includes a short appendix and a general list of common topics.",
      "The editor kept a wide margin so readers could compare the two printed sections.",
      "A plain cover helps people tell the practice booklet apart from the reference book.",
      "Several volunteers shared their first impressions during the afternoon discussion.",
      "The final paragraph gives a broad overview of the suggested reading sequence."]
NOISE = ["上次活动记录有{n}份，讲师尚未确认座位。","第{n}版仅作练习，不作为本次依据。",
         "备用展示区可放{n}件展品，尺寸待核。","附件{n}涉及往年情况，禁止直接引用。",
         "场地示意图正在调整，入口设在远处。","往届问卷按提交先后放在另一册。"]

def fixtures(seed):
    rng = random.Random(seed)
    result = []
    for band in ("short","chinese","mixed","stress","protected"):
        for i,t in enumerate(TOPICS[:6] if band=="protected" else TOPICS):
            job,key,old,new,exclude,keep,easy = t
            for rep in range(4):
                n = 100 + 10*i + rep
                high = band=="protected"
                constraint = HIGH[i] if high else f"只交付{rep+2}条建议，末尾附{keep}。"
                lead = "以下为虚构的课堂练习，请按材料顺序说明，并保留读者能够理解的上下文，先列出任务边界，再整理现有信息，最后写出一段便于课堂交流的说明。"
                task = job+"。"+(lead if high or rep%2 else "")+constraint
                gold = ((f"初版{key}为{old}。",f"清单共{n}项。",f"{exclude}暂不纳入。"),
                        (f"先讲{keep}再答疑。",f"小组限时{rep+5}分钟。",f"{exclude}的来源待核。"),
                        (f"{key}改为{new}，原安排作废。",f"修订后保留{n-3}项。",f"开场用{keep}串起全文。"))
                cards = []
                for j,items in enumerate(gold):
                    if band=="short":
                        lines = rng.sample(SHORT,3)
                    elif band=="chinese":
                        lines = [rng.choice(SHORT+NOISE).format(n=rng.randrange(400,990)) for _ in range(14)]
                    elif band=="mixed":
                        lines = rng.sample(EN,5+rep%2)+rng.sample(SHORT,2)
                    else:
                        lines = [rng.choice(NOISE).format(n=rng.randrange(400,990)) for _ in range(49+rep*4)]
                    for k,s in enumerate(items):
                        # 轮换首、中、尾和随机位置，防止只测末尾。
                        p = (j+k+rep+i)%4
                        lines.insert([0,len(lines)//2,len(lines),rng.randrange(len(lines)+1)][p],s)
                    # 混排组一半把事实放进行内，另一半为独立句。
                    if band=="mixed" and rep>=2:
                        lines=[lines[k]+" "+lines[k+1] if k+1<len(lines) else lines[k]
                               for k in range(0,len(lines),2)]
                    cards.append("\n".join(lines))
                cards.append("逐项记录结构、覆盖与事实风险，列出需要回查的地方。")
                perm = "ordinary" if not high or i<4 else ("precision" if i==4 else "unknown")
                result.append(Case(f"{band}-{i}-{rep}",band,perm,task,tuple(cards),gold,constraint,easy,high))
    return result
