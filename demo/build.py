"""Build the public demo in a new SQLite file from public sources and fictional records."""

import argparse
import os
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "papertrail"))

import activity
import branches
import comparisons
import followups
import journal
import libraries
import projects
import reading
import tags
from library import capture, library

# A deliberately fictional absolute path keeps public snapshots portable and free of local paths.
WORKSPACE = "/demo/PaperTrail/问答证据实验室"
PLATFORM = "demo"
BASELINE = "开放域检索基线"
EVIDENCE = "多跳问答证据链"
AUDIT = "长上下文引用核查"

PAPERS = {
    "dpr": (
        "2004.04906",
        "Dense Passage Retrieval for Open-Domain Question Answering",
        "Vladimir Karpukhin, Barlas Oguz, Sewon Min, Patrick Lewis, Ledell Wu, Sergey Edunov, Danqi Chen, Wen-tau Yih",
        "2020",
        "EMNLP",
        "10.18653/v1/2020.emnlp-main.550",
        "https://aclanthology.org/2020.emnlp-main.550/",
        "稠密检索",
    ),
    "beir": (
        "2104.08663",
        "BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models",
        "Nandan Thakur, Nils Reimers, Andreas Rücklé, Abhishek Srivastava, Iryna Gurevych",
        "2021",
        "NeurIPS Datasets and Benchmarks",
        None,
        "https://arxiv.org/abs/2104.08663",
        "基准评测",
    ),
    "colbert": (
        "2004.12832",
        "ColBERT: Efficient and Effective Passage Search via Contextualized Late Interaction over BERT",
        "Omar Khattab, Matei Zaharia",
        "2020",
        "SIGIR",
        None,
        "https://arxiv.org/abs/2004.12832",
        "稠密检索",
    ),
    "hotpot": (
        "1809.09600",
        "HotpotQA: A Dataset for Diverse, Explainable Multi-hop Question Answering",
        "Zhilin Yang, Peng Qi, Saizheng Zhang, Yoshua Bengio, William W. Cohen, Ruslan Salakhutdinov, Christopher D. Manning",
        "2018",
        "EMNLP",
        "10.18653/v1/D18-1259",
        "https://aclanthology.org/D18-1259/",
        "多跳证据",
    ),
    "rag": (
        "2005.11401",
        "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
        "Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio Petroni, Vladimir Karpukhin, Naman Goyal, Heinrich Küttler, Mike Lewis, Wen-tau Yih, Tim Rocktäschel, Sebastian Riedel, Douwe Kiela",
        "2020",
        "NeurIPS",
        None,
        "https://arxiv.org/abs/2005.11401",
        "检索增强",
    ),
    "lost": (
        "2307.03172",
        "Lost in the Middle: How Language Models Use Long Contexts",
        "Nelson F. Liu, Kevin Lin, John Hewitt, Ashwin Paranjape, Michele Bevilacqua, Fabio Petroni, Percy Liang",
        "2024",
        "TACL",
        "10.1162/tacl_a_00638",
        "https://aclanthology.org/2024.tacl-1.9/",
        "上下文位置",
    ),
    "alce": (
        "2305.14627",
        "Enabling Large Language Models to Generate Text with Citations",
        "Tianyu Gao, Howard Yen, Jiatong Yu, Danqi Chen",
        "2023",
        "EMNLP",
        None,
        "https://arxiv.org/abs/2305.14627",
        "引用核查",
    ),
    "selfrag": (
        "2310.11511",
        "Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection",
        "Akari Asai, Zeqiu Wu, Yizhong Wang, Avirup Sil, Hannaneh Hajishirzi",
        "2024",
        "ICLR",
        None,
        "https://arxiv.org/abs/2310.11511",
        "检索增强",
    ),
}


def at(day, hour):
    # UTC; the sample reports are displayed in Asia/Shanghai.
    return f"2026-{day}T{hour}:00+00:00"


def dated(db, timestamp, action, /, *args, **kwargs):
    # Production writes use the current time. Backdate only records emitted by this fixture step.
    clocks = {
        "activity_events": "at",
        "branch_changes": "at",
        "followup_history": "at",
        "notes": "recorded_at",
    }
    rows = {
        table: db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
        for table in clocks
    }
    result = action(db, *args, **kwargs)
    for table, before in rows.items():
        db.execute(
            f"UPDATE {table} SET {clocks[table]}=? WHERE rowid>?", (timestamp, before)
        )
    return result


def session(db, key, title, summary, observations):
    sid = f"demo-{key}"
    entries = {}
    for idx, (
        day,
        hour,
        paper,
        topic,
        relation,
        category,
        heading,
        body,
        stage,
    ) in enumerate(observations, 1):
        identifier, real_title, authors, year, venue, alias, source, label = PAPERS[
            paper
        ]
        timestamp = at(day, hour)
        event = f"{key}-turn-{idx}"
        link = (
            {"topic": topic, "relation": relation, "reason": heading} if topic else {}
        )
        kinds = (
            "project_reference"
            if topic
            else ("reading_note" if category else "mention")
        )
        note = dated(
            db,
            timestamp,
            capture,
            paper=f"arXiv:{identifier}",
            alias=alias,
            title=real_title,
            authors=authors,
            year=year,
            venue=venue,
            cwd=WORKSPACE,
            platform=PLATFORM,
            session_id=sid,
            turn_id=event,
            event_key=event,
            timestamp=timestamp,
            note=body,
            category=category,
            note_title=heading if category else None,
            kind=kinds,
            stage=stage,
            finished_confirmed=stage == "finished",
            locator=source,
            **link,
        )
        tags.add(db, "paper", int(note["paper"].split(":")[1]), label)
        if category:
            entry = db.execute(
                "SELECT id FROM reading_entries WHERE note_id=?", (note["note_id"],)
            ).fetchone()[0]
            tags.add(db, "note", entry, "演示笔记")
            entries[paper] = entry
    dated(
        db,
        timestamp,
        reading.summarize_session,
        PLATFORM,
        sid,
        key + "-summary",
        title,
        "【虚构会话】" + summary,
        turn_id=event,
    )
    return entries


def point(paper, claim):
    identifier, _, _, _, _, _, source, _ = PAPERS[paper]
    return {
        "paper": "arXiv:" + identifier,
        "claim": claim,
        "origin": "paper",
        "url": source,
    }


def question(
    db, timestamp, session_id, key, topic, text, pending, impact, next_step, entry_id
):
    result = dated(
        db,
        timestamp,
        branches.save,
        PLATFORM,
        {
            "cwd": WORKSPACE,
            "session_id": session_id,
            "event_key": key,
            "turn_id": key,
            "topic": topic,
            "question": text,
            "reason": "虚构会话从论文阅读形成待验证问题",
            "scope": "仅记录公开演示中的评测设计和证据口径",
            "pending": pending,
            "follow_up": {"impact": impact, "next_step": next_step},
            "evidence": [
                {
                    "entry_id": entry_id,
                    "observation": "以会话阅读笔记作为问题的起点",
                    "impact": impact,
                    "origin": "discussion",
                }
            ],
        },
    )
    branch_id = result["branch_id"]
    db.execute(
        "UPDATE followups SET updated_at=? WHERE source=?",
        (timestamp, f"branch:{branch_id}"),
    )
    return branch_id


def seed(db):
    activity.save_settings(
        db, {"timezone": "Asia/Shanghai", "platform_breakdown": True}
    )
    db.execute("UPDATE journal_start SET at=? WHERE id=1", (at("11-23", "00:00"),))
    libraries.save_rules(
        db,
        "这是可公开分发的虚构演示库。保留公开出处，把论文结论、演示假设和模拟决策分开。",
        0,
    )

    baseline = session(
        db,
        "baseline",
        "确定检索基线与对照口径",
        "从 BM25 基线读起，比较双编码器和后交互。把召回质量、延迟、索引大小留作三个独立指标。",
        [
            (
                "11-24",
                "01:30",
                "beir",
                BASELINE,
                "reference",
                "conclusion",
                "先看分任务结果，再看平均值",
                "BEIR 将多类检索任务放在同一评测框架里。演示中保留各任务的指标和难例，汇总表只用于概览，避免一个平均值盖住领域差异。",
                "reading",
            ),
            (
                "11-24",
                "02:05",
                "dpr",
                BASELINE,
                "adopt",
                "method",
                "离线编码段落，在线计算问题向量",
                "DPR 用双编码器分别表示问题与段落，段落向量可离线构建索引。虚构方案固定文档切分和候选预算，再比较 BM25 与稠密召回的覆盖差异。",
                "reading",
            ),
            (
                "11-24",
                "02:35",
                "colbert",
                BASELINE,
                "compare",
                "limitation",
                "后交互比较要记录索引成本",
                "ColBERT 保留词元层表示并延迟交互。这个粒度适合观察专名和短语匹配，但演示会单独记录索引体积与查询阶段开销，不以准确率单项决定采用。",
                "reading",
            ),
        ],
    )
    q_budget = question(
        db,
        at("11-24", "03:00"),
        "demo-baseline",
        "budget",
        BASELINE,
        "不同检索器怎样共享候选预算？",
        "段落切分后相同的 K 是否对应同样多的候选证据？",
        "将决定基线表是否可以直接对照。",
        "整理去重前后候选计数并写入指标说明。",
        baseline["dpr"],
    )

    evidence = session(
        db,
        "evidence",
        "把答案正确和证据齐备拆开",
        "用 HotpotQA 梳理支持句与回答的关系。由 DPR 的候选召回出发，明确证据覆盖与生成结论应分开记录。",
        [
            (
                "12-02",
                "01:30",
                "hotpot",
                EVIDENCE,
                "adopt",
                "method",
                "用两段文本标注同一条证据链",
                "HotpotQA 除答案外还提供支持事实。图 1 适合讲解如何先用一个段落消解实体，再从另一个段落找所问属性。\n\n虚构课题把证据链拆成两个可检查的支持点，并给每处来源单独编号。",
                "finished",
            ),
            (
                "12-02",
                "02:00",
                "dpr",
                EVIDENCE,
                "reference",
                "limitation",
                "检回一段不代表证据链完整",
                "对两跳问题，含答案词的段落和支撑跳转的段落可能不同。虚构评测记录完整支持集覆盖，以及只取回其中一跳的失败情形。",
                "reading",
            ),
            (
                "12-02",
                "02:25",
                "rag",
                EVIDENCE,
                "compare",
                "insight",
                "把候选集和生成答案一并保留",
                "RAG 将参数化生成器与检索结果结合。演示保存原始候选、实际送入生成器的段落和最终答案，以便回看漏证据发生在哪一阶段。",
                "reading",
            ),
        ],
    )
    q_chain = question(
        db,
        at("12-02", "03:00"),
        "demo-evidence",
        "chain",
        EVIDENCE,
        "怎样判断两跳支持句齐备？",
        "同一答案可由不同来源支持时，严格匹配和人工核查如何衔接？",
        "影响证据覆盖判定和失败案例归类。",
        "为图 1 样例逐条标记支持句，再检查三个同义改写。",
        evidence["hotpot"],
    )

    audit = session(
        db,
        "context",
        "用重排对照分离位置与引用问题",
        "先读长上下文位置效应，再对照带引用生成的评价方式。拟定固定候选证据、只改变排列的虚构对照。",
        [
            (
                "12-07",
                "00:55",
                "lost",
                AUDIT,
                "adopt",
                "method",
                "同一证据放到首、中、尾",
                "论文通过改变相关信息的位置比较模型表现。虚构对照固定问题、证据和干扰段，只移动支持段的位置，随后核对回答和引用有无同时变差。",
                "finished",
            ),
            (
                "12-07",
                "01:20",
                "alce",
                AUDIT,
                "adopt",
                "conclusion",
                "引用有两种典型失败",
                "ALCE 将带引用的生成纳入评价。虚构笔记把「结论无来源支撑」和「引用与结论不相干」分开，避免把有引文标记当作核查通过。",
                "reading",
            ),
            (
                "12-07",
                "02:00",
                "rag",
                AUDIT,
                "reference",
                "insight",
                "固定检索候选，只改变拼接顺序",
                "同一批候选在不同排列下可能得到不同回答。虚构课题先锁定候选清单，确保两组比较的干扰文档和证据内容完全相同。",
                "reading",
            ),
            (
                "12-07",
                "02:30",
                "hotpot",
                AUDIT,
                "reference",
                "limitation",
                "支持句清单不覆盖生成的所有断言",
                "数据集的支持句可用来标注已知证据。生成答案如果新增解释，仍需逐句核查出处，不能只测是否命中标注句。",
                "reading",
            ),
        ],
    )
    question(
        db,
        at("12-07", "03:00"),
        "demo-context",
        "position",
        AUDIT,
        "位置扰动会怎样改变引用核查结果？",
        "支持段放到中间时，错误主要来自证据未被使用还是引用指错？",
        "会影响下一轮优先调整上下文排列还是加引用核查。",
        "拿同一组公开段落做首、中、尾对照，并人工核查引用。",
        audit["lost"],
    )
    q_citations = question(
        db,
        at("12-07", "03:20"),
        "demo-context",
        "citations",
        AUDIT,
        "是否先比较自动引用核查器？",
        "自动核查测试集尚未确定。",
        "关系到后续能否批量核查。",
        "先准备一小批人工标注的句子与引用对。",
        audit["alce"],
    )

    revisit = session(
        db,
        "revisit",
        "复核候选集与多跳支持句",
        "复看 DPR 的取样口径与 BEIR 的跨任务汇总，随后检查 HotpotQA 的支持句例子。虚构小组确认先做可复查基线。",
        [
            (
                "12-08",
                "01:15",
                "dpr",
                BASELINE,
                "adopt",
                "conclusion",
                "复核表格口径并固定检索基线",
                "读者在虚构会话中确认看完 DPR。后续用固定段落索引和分任务候选预算，分别记录原论文数据设定和演示计划。",
                "finished",
            ),
            (
                "12-08",
                "01:50",
                "beir",
                BASELINE,
                "reference",
                "limitation",
                "领域差异需要单列样例",
                "演示周报将保留各领域的召回和失败类型，对没有统一切分的比较项标记待复核。这里没有运行真实检索实验。",
                "reading",
            ),
            (
                "12-08",
                "02:20",
                "hotpot",
                EVIDENCE,
                "adopt",
                "insight",
                "把两跳核查拆成可判定的两行",
                "虚构审阅人把桥接实体与目标属性分别落实到支持句。先复查示例，再把判定规则用于其他样例。",
                "reading",
            ),
            (
                "12-08",
                "02:55",
                "rag",
                BASELINE,
                "compare",
                "method",
                "只从检索阶段开始做基线",
                "RAG 同时包含取证和生成。虚构基线先测候选段覆盖，生成准确率和引用质量留在各自课题。",
                "reading",
            ),
        ],
    )
    dated(
        db,
        at("12-08", "03:00"),
        branches.save,
        PLATFORM,
        {
            "cwd": WORKSPACE,
            "session_id": "demo-revisit",
            "event_key": "budget-update",
            "topic": BASELINE,
            "branch_id": q_budget,
            "expected_revision": 1,
            "reason": "模拟复核后补充候选计数约定",
            "understanding": "段落去重后统一记录文档和支持句覆盖，K 单独写进设置列。",
            "evidence": [
                {
                    "entry_id": revisit["dpr"],
                    "origin": "discussion",
                    "observation": "已把候选单位写进指标说明",
                    "impact": "建立可复核的比较口径",
                }
            ],
        },
    )

    last = session(
        db,
        "plan",
        "汇总证据缺口并安排下一轮",
        "虚构小组将可执行的句子级复核留下。把评测器比较暂缓，避免在样本还没定时做大规模运行。",
        [
            (
                "12-09",
                "02:00",
                "colbert",
                EVIDENCE,
                "compare",
                "insight",
                "词元级匹配可辅助观察桥接实体",
                "演示将检查高匹配候选里出现的同名实体与别名。匹配分数高只提示应检查的段落，不能作为证据链完整的判定。",
                "reading",
            ),
            (
                "12-10",
                "01:00",
                "alce",
                EVIDENCE,
                "compare",
                "method",
                "分别核查支持句和最终断言",
                "虚构工作流把证据链追踪用于检索侧，并对生成侧新增的每个断言单独核对。两份检查表可以互相引用。",
                "reading",
            ),
            (
                "12-10",
                "01:35",
                "lost",
                AUDIT,
                "reference",
                "insight",
                "三种排列共用一份人工标注",
                "复用同一份支持句和断言标注，只有候选顺序改变。此处是模拟实验设计，尚无测量结果。",
                "reading",
            ),
            (
                "12-10",
                "01:55",
                "selfrag",
                None,
                None,
                None,
                None,
                "虚构会话将 Self-RAG 加入候选阅读清单，预备对照何时检索与何时复核。尚未阅读，本轮不形成结论。",
                "undiscussed",
            ),
        ],
    )
    timestamp = at("12-10", "02:10")
    dated(
        db,
        timestamp,
        capture,
        paper="arXiv:2305.14627",
        cwd=WORKSPACE,
        platform=PLATFORM,
        session_id="demo-plan",
        turn_id="plan-attribution",
        event_key="plan-attribution",
        timestamp=timestamp,
        kind="project_reference",
        stage="reading",
        relation="reference",
        ambiguous=True,
        note="虚构小组讨论了同一批引用核查样例应由哪个课题负责，暂时保留待归属。",
        reason="样例同时涉及多跳证据与长上下文引用，需确认由哪个课题维护人工核查表。",
    )
    q_shortcut = question(
        db,
        at("12-10", "02:15"),
        "demo-plan",
        "shortcut",
        EVIDENCE,
        "自动生成的解释能否替代支持句标注？",
        "要不要做两种标注方式的对照？",
        "关系到后续样本需要人工标注哪些字段。",
        "先用既有支持事实标注复查少量公开样本。",
        last["alce"],
    )
    for branch, timestamp, state, reason in (
        (
            q_chain,
            at("12-08", "03:10"),
            "done",
            "虚构审阅已给首批样例标出两跳支持句，保留判定表。",
        ),
        (
            q_citations,
            at("12-09", "02:25"),
            "deferred",
            "等人工样本稳定后再选自动核查器。",
        ),
        (
            q_shortcut,
            at("12-10", "02:40"),
            "dropped",
            "证据链仍采用支持句，解释文本作为补充，不另开评测。",
        ),
    ):
        source = f"branch:{branch}"
        dated(db, timestamp, followups.dispose, source, state, "open", reason)
        db.execute(
            "UPDATE followups SET updated_at=? WHERE source=?", (timestamp, source)
        )

    for topic, summary, sid, timestamp in (
        (
            BASELINE,
            "【演示课题】建立可复查的开放域检索对照，固定文档划分和候选预算，分开记录覆盖、耗时与索引大小。",
            "demo-baseline",
            at("11-24", "02:45"),
        ),
        (
            EVIDENCE,
            "【演示课题】拆开回答正确与支持完整这两个判断，逐条标出桥接实体、目标属性和证据出处。",
            "demo-evidence",
            at("12-02", "02:45"),
        ),
        (
            AUDIT,
            "【演示课题】在相同候选集合上比较证据排列，人工检查回答断言与引用的对应关系。",
            "demo-context",
            at("12-07", "02:40"),
        ),
    ):
        dated(
            db,
            timestamp,
            projects.describe_topic,
            WORKSPACE,
            topic,
            summary,
            platform=PLATFORM,
            session_id=sid,
            event_key=sid + "-topic",
        )

    baseline_card = dated(
        db,
        at("12-08", "03:30"),
        comparisons.save,
        PLATFORM,
        {
            "cwd": WORKSPACE,
            "session_id": "demo-revisit",
            "turn_id": "review-baseline",
            "card_key": "retrieval-baselines",
            "event_key": "review-baseline",
            "kind": "review",
            "title": "开放域检索基线综述",
            "topic": BASELINE,
            "overview": "【虚构综述】沿着表示粒度、候选预算和跨任务评估整理三篇论文，形成可比较的实验设计。",
            "decision": "虚构试跑先固定段落和 K，以 BM25 为对照，分别记录候选覆盖和运行成本。",
            "dimensions": [
                {
                    "name": "表示粒度",
                    "synthesis": "双编码器与词元后交互在离线索引和在线匹配之间有不同取舍。",
                    "points": [
                        point("dpr", "问题与段落分别编码后计算相似度。"),
                        point("colbert", "保留词元表示，在查询时执行后交互。"),
                    ],
                },
                {
                    "name": "评估单位",
                    "synthesis": "论文的评估用途不同，演示只比较已明确对齐的任务和候选预算。",
                    "points": [
                        point("dpr", "开放域问答实验比较是否召回含答案的段落。"),
                        point("beir", "以多样化检索数据集检验零样本任务泛化。"),
                    ],
                },
            ],
        },
    )
    tags.add(db, "card", baseline_card["id"], "基准评测")
    audit_card = dated(
        db,
        at("12-10", "03:00"),
        comparisons.save,
        PLATFORM,
        {
            "cwd": WORKSPACE,
            "session_id": "demo-plan",
            "turn_id": "review-audit",
            "card_key": "evidence-and-citations",
            "event_key": "review-audit",
            "kind": "comparison",
            "title": "证据完整性与引用正确性",
            "topic": AUDIT,
            "overview": "【虚构对比】用支持事实、信息位置和引用质量建立三个彼此独立的检查列。",
            "dimensions": [
                {
                    "name": "证据与引用",
                    "synthesis": "找到支持句、使用支持句以及为生成断言给出合适引用需要分别检查。",
                    "points": [
                        point("hotpot", "数据集提供句子级支持事实。"),
                        point("alce", "面向带引用的长文本生成与评价。"),
                    ],
                },
                {
                    "name": "上下文位置",
                    "synthesis": "先做位置对照，再检查引用失配发生在哪种排列。",
                    "points": [
                        point("lost", "评估相关信息在长上下文不同位置时的模型表现。"),
                        point("rag", "将检索到的文档与生成过程结合。"),
                    ],
                },
            ],
        },
    )
    tags.add(db, "card", audit_card["id"], "引用核查")

    bodies = {
        "total": "### 公开演示说明\n\n这是一间虚构的**问答证据实验室**。论文与出处真实，课题、会话、记录时间和决策均为示例。\n\n- 查看[文献](/?tab=papers)的分类笔记与来源会话。\n- 打开[课题](/?tab=topics)查看证据链。\n- 在「事务清单」查看四种处理状态。",
        "week": "### 本周阅读回顾\n\n- **检索基线**已补上候选预算说明。\n- **多跳证据链**已完成首批示例的支持句核查。\n- **引用核查**下次先做证据位置对照。\n\n以上进展均为虚构演示。",
        "month": "### 十二月工作回顾\n\n模拟讨论从多跳证据链切到长上下文引用质量，补上了候选、支持句和生成断言的检查口径。",
        "year": "### 年度演示记录\n\n从十一月的检索基线到十二月的证据核查，形成三个交叉课题和两份跨论文对比。",
    }
    for view, body in bodies.items():
        bounds = journal.period(view, date(2026, 12, 10), "monday")
        ident = journal.report_id(view, *bounds)
        journal.save_report_text(db, ident, 0, body, platform=PLATFORM)
        db.execute(
            "UPDATE report_text SET updated_at=? WHERE report_id=?",
            (at("12-10", "03:30"), ident),
        )
    db.execute(
        "UPDATE papers SET edited_at=(SELECT max(recorded_at) FROM notes WHERE notes.paper_id=papers.id)"
    )
    # Insert aliases in a fixed order so the shipped file is reproducible across hash seeds.
    identifiers = db.execute(
        "SELECT identifier,paper_id FROM identifiers ORDER BY identifier"
    ).fetchall()
    db.execute("DELETE FROM identifiers")
    db.executemany("INSERT INTO identifiers VALUES (?,?)", identifiers)
    assert not db.execute("PRAGMA foreign_key_check").fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Path to a new SQLite file")
    output = parser.parse_args().output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        output.touch(exist_ok=False)
    except FileExistsError:
        parser.error(
            "choose a new path so existing demo assets and edits are preserved"
        )
    try:
        with TemporaryDirectory(prefix="papertrail-demo-catalogue-") as work:
            os.environ["PAPERTRAIL_CATALOGUE"] = str(Path(work) / "catalogue.sqlite3")
            with library(output) as db:
                seed(db)
    except BaseException:
        output.unlink()
        raise
    print(output)


if __name__ == "__main__":
    main()
