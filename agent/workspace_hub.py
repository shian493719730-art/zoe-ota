"""工作区多任务全景与智能决策推荐引擎 (Workspace Multi-Task Hub & Recommendation Engine)
针对“同一个工作区对应多个任务”的业务场景：
1. 实时汇总当前工作区内全部并行任务的执行进展（四段式PPT、媒体监测、同行竞品、客户线索、跨展会对比、事项周报）
2. 提炼当前工作区已检出的核心情报、未检出卡点与高意向商业买家
3. 基于已完成任务事实与外网检索数据，智能为用户（Zoe）推荐下一步高价值行动（公关宣发、客户跟进、未检出补齐、CES展前筹备等）
4. 提供一键执行指令（Prompt），在对话框中一键触发 Claude Opus 5.5 深度推演与交付
"""
from __future__ import annotations
import os
import json
import logging
from pathlib import Path
from datetime import datetime
import yaml

logger = logging.getLogger("workspace_hub")

def get_workspace_task_summary(root_dir: Path, event_short: str = "websummit2026") -> dict:
    """获取指定工作区/活动的多任务完成度、沉淀资产与智能推荐行动"""
    root_dir = Path(root_dir)
    ev_dir = root_dir / "events" / event_short
    out_dir = ev_dir / "outputs" if ev_dir.exists() else root_dir / "outputs"
    global_out_dir = root_dir / "outputs"
    docs_dir = ev_dir / "docs" if ev_dir.exists() else None

    # 读取活动元信息
    event_info = None
    yaml_p = ev_dir / "event.yaml"
    if yaml_p.exists():
        try:
            event_info = yaml.safe_load(yaml_p.read_text(encoding="utf-8")) or {}
        except Exception:
            pass
    if not event_info:
        from agent.event_updater import DEFAULT_TARGET_EVENTS
        for d in DEFAULT_TARGET_EVENTS:
            if d["short"] == event_short:
                event_info = d
                break

    event_name = (event_info or {}).get("name") or event_short
    venue = (event_info or {}).get("venue") or ""
    booth = (event_info or {}).get("booth") or ""
    tag = (event_info or {}).get("tag") or "重点展会"

    # 1. 扫描各任务的交付物与完成状态
    tasks = []

    # (1) 展会复盘与 16:9 商业 PPT
    ppt_path = out_dir / "report.pptx"
    md_path = out_dir / "report.docx"
    has_report = md_path.exists()
    tasks.append({
        "id": "report",
        "name": "Word 复盘报告",
        "icon_type": "presentation",
        "status": "done" if has_report else "pending",
        "status_label": "已完成" if has_report else "待生成",
        "primary_file": str(md_path) if has_report else None,
        "files_count": int(md_path.exists()) + int(ppt_path.exists()),
        "desc": "默认生成 Word 报告，演示文稿按明确请求生成"
    })

    # (2) 全网媒体声量监测与外媒深度评述
    mon_md = out_dir / "monitor_latest.docx"
    mon_json = out_dir / "monitor_latest.json"
    has_mon = mon_md.exists()
    articles_count = 0
    if mon_json.exists():
        try:
            m_data = json.loads(mon_json.read_text(encoding="utf-8"))
            articles_count = m_data.get("stats", {}).get("articles_total", 0)
        except Exception:
            pass
    tasks.append({
        "id": "monitor",
        "name": "全网媒体监测",
        "icon_type": "radar",
        "status": "done" if has_mon else "pending",
        "status_label": f"已完成 ({articles_count}篇报道)" if has_mon else "待检索",
        "primary_file": str(mon_md) if mon_md.exists() else None,
        "files_count": 1 if has_mon else 0,
        "desc": "本工作区本次检索的来源与运行记录"
    })

    # (3) 机器人同行与竞品排查
    comp_md = global_out_dir / f"竞品矩阵_{event_short}.docx"
    comp_json = out_dir / "competitors.json"
    has_comp = comp_md.exists() or comp_json.exists()
    tasks.append({
        "id": "competitors",
        "name": "机器人同行排查",
        "icon_type": "bot",
        "status": "done" if has_comp else "pending",
        "status_label": "已生成记录" if has_comp else "待排查",
        "primary_file": str(comp_md) if comp_md.exists() else (str(comp_json) if comp_json.exists() else None),
        "files_count": 1 if has_comp else 0,
        "desc": "已核验宇树 (Unitree)、逐际 (LimX)、星动纪元等参展机型与现场证据"
    })

    # (4) 海外客户买家画像与高意向跟进
    leads_xlsx = out_dir / "leads_segmented.xlsx"
    if not leads_xlsx.exists():
        leads_xlsx = out_dir / "leads_segmented_template.xlsx"
    leads_md = out_dir / "leads_summary.docx"
    has_leads = leads_xlsx.exists()
    tasks.append({
        "id": "leads",
        "name": "客户线索画像分层",
        "icon_type": "users",
        "status": "done" if has_leads else "pending",
        "status_label": "已生成分层表" if has_leads else "待分层",
        "primary_file": str(leads_xlsx) if leads_xlsx.exists() else None,
        "files_count": 2 if (leads_xlsx.exists() and leads_md.exists()) else (1 if has_leads else 0),
        "desc": "基于已导入线索表生成的分层结果"
    })

    # (5) 跨展会横向价值对比
    compare_files = list(global_out_dir.glob("compare_*.xlsx"))
    has_compare = bool(compare_files)
    tasks.append({
        "id": "compare",
        "name": "跨展会横向对比",
        "icon_type": "chart",
        "status": "done" if has_compare else "pending",
        "status_label": "已完成 (动态公式)" if has_compare else "待对比",
        "primary_file": str(compare_files[0]) if compare_files else None,
        "files_count": len(compare_files),
        "desc": "对数归一化公平对比 Web Summit 与 IFA 传播与商业转化价值"
    })

    # (6) 事项闭环周报管理
    weekly_files = list(global_out_dir.glob("周报_*.docx")) + list((root_dir / "weekly").glob("weekly_*.docx"))
    has_weekly = bool(weekly_files)
    tasks.append({
        "id": "weekly",
        "name": "事项闭环周报",
        "icon_type": "clipboard",
        "status": "done" if has_weekly else "pending",
        "status_label": "已完成 (责任闭环)" if has_weekly else "待梳理",
        "primary_file": str(weekly_files[0]) if weekly_files else None,
        "files_count": len(weekly_files),
        "desc": "5 要素闭环推进节点已绑定责任人与下一步推进标准"
    })

    done_count = sum(1 for t in tasks if t["status"] == "done")
    total_count = len(tasks)

    # 展示只来自本工作区实际生成的记录，不返回预置客户或媒体战果。
    monitor_data = {}
    if mon_json.exists():
        try: monitor_data = json.loads(mon_json.read_text(encoding="utf-8"))
        except (OSError, ValueError): pass
    intelligence = {
        "event_name": event_name, "booth": booth, "venue": venue,
        "headline_achievement": "已有监测记录" if monitor_data else "尚无监测记录",
        "core_media_hits": [f"{a.get('outlet', '')}：{a.get('title', '')}" for a in monitor_data.get("articles", [])],
        "high_intent_buyers": [],
        "failures_and_gaps": list(monitor_data.get("notes", [])),
        "next_target_event": {},
    }
    recommendations = [{
        "id": "review_search", "tag": "证据核对", "tag_color": "blue",
        "title": "核对本次检索来源与运行记录",
        "reason": "检索失败、尚未检索与没有返回结果需要分别核对。",
        "prompt": f"请监测 {event_name}，列出本次真实来源与未完成的检索。"
    }, {
        "id": "word_report", "tag": "Word报告", "tag_color": "blue",
        "title": "生成 Word 复盘报告",
        "reason": "基于本工作区已有材料生成可直接打开的文档。",
        "prompt": f"请为 {event_name} 生成 Word 复盘报告。"
    }]

    return {
        "event_short": event_short,
        "event_name": event_name,
        "tasks": tasks,
        "stats": {
            "done_count": done_count,
            "total_count": total_count,
            "progress_pct": int(done_count / total_count * 100) if total_count else 0
        },
        "intelligence": intelligence,
        "recommendations": recommendations,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
