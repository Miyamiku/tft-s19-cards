#!/usr/bin/env python3
"""合并三个外服数据源（tactics.tools / lolchess.gg / TFT Codex），输出外服共识胜率榜。

归并规则：阵容棋子集合 Jaccard >= 0.7 视为同一套阵容。
排序规则：多源共现优先（覆盖源数），再按共识分（各源前四率百分位均值）。
用法：python3 merge_foreign_rank.py [--md 输出路径]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SRC = BASE / "sources"


def norm(u) -> str:
    return "".join(ch for ch in str(u).lower() if ch.isalnum())


def key(ids) -> frozenset:
    return frozenset(norm(i) for i in ids if i)


def load(name):
    return json.loads((SRC / name).read_text(encoding="utf-8"))


def pct(x):
    return "--" if x is None else f"{x * 100:.1f}%"


def main() -> None:
    out_md = SRC / "foreign_merged.md"
    args = sys.argv[1:]
    if "--md" in args:
        out_md = Path(args[args.index("--md") + 1])

    tt = load("tactics_tools.json")
    lc = load("lolchess_gg.json")
    cx = load("tft_codex.json")

    # tactics.tools Diamond+ 作为主统计
    tt_rows = []
    for r in tt.get("ranks") or []:
        if r.get("rank_key") != 1:
            continue
        for c in (r.get("comps") or {}).get("comps") or []:
            tt_rows.append({
                "key": key(c.get("lineup")),
                "name": c.get("name"),
                "carry": (c.get("carries") or [{}])[0].get("name"),
                "n": int(c.get("count") or 0),
                "avg": c.get("avg_place"),
                "top4": c.get("top4_rate"),
                "win": c.get("win_rate"),
                "traits": [t.get("name") for t in (c.get("traits") or [])][:3],
            })

    lc_rows = [{"key": key(d.get("unit_ids")), "name": d.get("name"),
                "tier": d.get("tier"), "cost": d.get("cost")} for d in lc.get("decks") or []]
    cx_rows = [{"key": key(c.get("units")), "tier": c.get("tier"),
                "samples": int(c.get("samples") or 0), "avg": c.get("avg"),
                "top4": (c.get("top4_pct") or 0) / 100 if c.get("top4_pct") is not None else None,
                "win": (c.get("win_pct") or 0) / 100 if c.get("win_pct") is not None else None,
                "carry": c.get("carry_id")} for c in cx.get("comps") or []]

    def best_match(target, pool, thresh=0.7):
        best, score = None, 0.0
        for p in pool:
            if not p["key"]:
                continue
            j = len(target & p["key"]) / len(target | p["key"])
            if j > score:
                best, score = p, j
        return best if score >= thresh else None

    # 百分位（前四率越高越好）
    tt_top4 = sorted([x["top4"] for x in tt_rows if x["top4"] is not None])
    cx_top4 = sorted([x["top4"] for x in cx_rows if x["top4"] is not None])

    def pctl(val, arr):
        if val is None or not arr:
            return None
        below = sum(1 for v in arr if v < val)
        return below / max(1, len(arr) - 1)

    merged = []
    for row in tt_rows:
        m_lc = best_match(row["key"], lc_rows)
        m_cx = best_match(row["key"], cx_rows)
        scores = []
        p_tt = pctl(row["top4"], tt_top4)
        if p_tt is not None:
            scores.append(p_tt)
        if m_cx:
            p_cx = pctl(m_cx["top4"], cx_top4)
            if p_cx is not None:
                scores.append(p_cx)
        consensus = sum(scores) / len(scores) if scores else 0.0
        sources = 1 + (1 if m_lc else 0) + (1 if m_cx else 0)
        merged.append({**row, "lc": m_lc, "cx": m_cx,
                       "consensus": consensus, "sources": sources})

    merged.sort(key=lambda x: (-x["sources"], -x["consensus"], x["avg"] or 9))

    lines = [
        "# 外服阵容共识胜率榜（合并版）",
        "",
        f"合并源：tactics.tools（Diamond+，{tt.get('patch')}）+ lolchess.gg（{lc.get('version')}）+ TFT Codex（{cx.get('patch')}，{cx.get('period')}）。",
        "归并口径：棋子集合重合度 ≥70% 视为同一套阵容；排序按「覆盖源数 → 共识分（各源前四率百分位均值）→ 均名」。",
        "主数值列取 tactics.tools Diamond+ 样本；Codex 为七日滚动窗口，仅作交叉验证。",
        "",
        "| # | 阵容 | 主C | 源 | 共识分 | 均名 | 前四率 | 登顶率 | 局数 | Codex | lolchess |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, m in enumerate(merged, 1):
        cx_txt = f"{m['cx']['tier']}（{m['cx']['samples']}局, {pct(m['cx']['top4'])}）" if m["cx"] else "--"
        lc_txt = (m["lc"].get("tier") or "--") if m["lc"] else "--"
        lines.append(
            f"| {i} | {m['name']} | {m['carry'] or '--'} | {m['sources']}/3 | "
            f"{m['consensus'] * 100:.0f} | {m['avg']:.2f} | {pct(m['top4'])} | {pct(m['win'])} | "
            f"{m['n']} | {cx_txt} | {lc_txt} |"
        )
    lines.append("")
    lines.append(f"共 {len(merged)} 套；三源共现 {sum(1 for m in merged if m['sources'] == 3)} 套，"
                 f"双源 {sum(1 for m in merged if m['sources'] == 2)} 套。")
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"写入 {out_md}（{len(merged)} 套）")
    for m in merged[:10]:
        print(f"{m['sources']}/3 {m['consensus']*100:3.0f} {m['avg']:.2f} {pct(m['top4'])} {m['name']}")


if __name__ == "__main__":
    main()
