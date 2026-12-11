#!/usr/bin/env python3
"""把 sources/*.json 汇总成一份跨源对比报告 sources/multi_source_report.md。

用法：python make_multi_report.py
"""

from __future__ import annotations

import json
from pathlib import Path
from versions import APP_VERSION, tactics_version

BASE = Path(__file__).resolve().parent
SRC = BASE / "sources"


def load(name: str):
    return json.loads((SRC / name).read_text(encoding="utf-8"))


def pct(x) -> str:
    return "--" if x is None else f"{x * 100:.1f}%"


def unit_key_set(ids) -> set:
    return {str(i).lower() for i in ids if i}


def best_match(target: set, pool: list, key_fn, min_jaccard: float = 0.6):
    best, best_score = None, 0.0
    for item in pool:
        s = key_fn(item)
        if not s:
            continue
        inter = len(target & s)
        union = len(target | s)
        score = inter / union if union else 0
        if score > best_score:
            best, best_score = item, score
    return (best, best_score) if best_score >= min_jaccard else (None, best_score)


def main() -> None:
    from fetch_multi_sources import load_lolchess, load_tactics
    tt = load_tactics()
    from make_hot_comp_image import aug_index
    lc = load_lolchess()
    find_aug = aug_index()
    qq = load("qq_official_extra.json")
    dd = load("ddragon_static.json")
    idx = load("index.json")

    lines: list[str] = []
    w = lines.append

    w(f"# 云顶之弈 S19 多源数据对比报告 · {APP_VERSION}\n")
    w(f"原多源快照时间：{idx.get('generated_at')}。TFT Codex 的统计窗口在表中单列。\n")
    w("## 一、数据源一览\n")
    w("| 源 | 性质 | 版本 | 覆盖 | 文件 |")
    w("| --- | --- | --- | --- | --- |")
    tt_ranks = tt["ranks"]
    w(
        f"| tactics.tools API | 外服对局统计 | {tactics_version(tt)} | "
        + "、".join(f"{r['rank_label']} {r['comps']['total_games']:,} 局" for r in tt_ranks)
        + f" | `tactics_tools.json` |"
    )
    w(f"| lolchess.gg | 外服阵容 tier 榜（含站位/装备/强化符文） | {lc['version']} | {len(lc['decks'])} 套 | `lolchess_gg.json` |")
    if (SRC / "tft_codex.json").is_file():
        cx = load("tft_codex.json")
        w(f"| TFT Codex | 外服钻石及以上七日分级榜 | {cx['patch']} | {cx['period']}，{len(cx['comps'])} 套 | `tft_codex.json` |")
    w(
        f"| 腾讯官方主题站 | 国服排位统计 | {qq['version']}（{qq['date']}） | "
        f"棋子 {len(qq['hero_rank'])} / 装备 {len(qq['equip_rank'])} / 羁绊 {len(qq['trait_rank'])}；"
        f"当日阵容榜 {len(qq['daily_lineups']['comps'])} 套，"
        f"{qq['daily_lineups_by_tier'][0]['tier_name']} {len(qq['daily_lineups_by_tier'][0]['comps'])} 套、"
        f"{qq['daily_lineups_by_tier'][1]['tier_name']} {len(qq['daily_lineups_by_tier'][1]['comps'])} 套 | `qq_official_extra.json` |"
    )
    w(
        f"| Riot Data Dragon | 官方静态数据（英文） | {dd['version']} | 棋子 {len(dd['champions'])} / "
        f"装备 {len(dd['items'])} / 羁绊 {len(dd['traits'])} / 强化符文 {len(dd['augments'])} | `ddragon_static.json` |"
    )
    w("")

    # ---- tactics.tools 各段位
    w("## 二、tactics.tools 阵容榜（外服）\n")
    w(f"当前 {tactics_version(tt)}，上一补丁数据 ID {tt.get('prev_patch')}。已过滤样本过小的阵容（阈值见 JSON 的 `min_count`）。\n")
    for r in tt_ranks:
        c = r["comps"]
        w(f"### {r['rank_label']}（样本 {c['total_games']:,} 局，{len(c['comps'])} 套）\n")
        w("| # | 阵容 | 均名 | 前四率 | 登顶率 | 登场率 | 局数 | 主 C |")
        w("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for i, comp in enumerate(c["comps"][:12], 1):
            carry = comp["carries"][0]["name"] if comp["carries"] else "--"
            w(
                f"| {i} | {comp['name']} | {comp['avg_place']:.2f} | {pct(comp['top4_rate'])} | "
                f"{pct(comp['win_rate'])} | {pct(comp['play_rate'])} | {comp['count']:,} | {carry} |"
            )
        w("")

    # ---- 上一补丁对比
    prev = tt.get("prev_patch_diamond")
    if prev:
        w(f"### 补丁趋势（上一补丁 {prev['patch']} Diamond+ 前 8）\n")
        w("| # | 阵容 | 均名 | 前四率 | 局数 |")
        w("| --- | --- | --- | --- | --- |")
        for i, comp in enumerate(prev["comps"][:8], 1):
            w(f"| {i} | {comp['name']} | {comp['avg_place']:.2f} | {pct(comp['top4_rate'])} | {comp['count']:,} |")
        w("")

    # ---- 棋子/羁绊/装备统计
    w("## 三、tactics.tools 棋子 / 羁绊 / 装备统计（Master+）\n")
    st = tt_ranks[0]["stats"]
    w(f"样本 {st['total_entries']:,} 局\n")
    w("**登场率最高的棋子**\n")
    w("| 棋子 | 费用 | 局数 | 均名 | 前四率 | 登顶率 | 常用装备 |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for u in st["units"][:12]:
        w(
            f"| {u['name']} | {u.get('cost') or '--'} | {u['count']:,} | {u['avg_place']} | "
            f"{pct(u['top4_rate'])} | {pct(u['win_rate'])} | {'、'.join(u['top_items'][:3])} |"
        )
    w("")
    w("**羁绊（按局数）**\n")
    w("| 羁绊 | 等级 | 局数 | 均名 | 前四率 |")
    w("| --- | --- | --- | --- | --- |")
    for t in st["traits"][:12]:
        w(f"| {t['name']} | {t['level']} | {t['count']:,} | {t['avg_place']} | {pct(t['top4_rate'])} |")
    w("")

    # ---- lolchess
    w("## 四、lolchess.gg 阵容 tier 榜（含站位）\n")
    w(f"版本 {lc['version']}，共 {len(lc['decks'])} 套。站位已换算为 4×7 棋盘坐标。\n")
    w("| Tier | 阵容 | 棋子 | 强化符文 |")
    w("| --- | --- | --- | --- |")
    for d in lc["decks"][:20]:
        names = [a["name"] for key in d["augments"] if (a := find_aug(key))]
        w(f"| {d['tier'] or '--'} | {d['name']} | {'、'.join(d['units'])} | {'、'.join(names[:3]) or '待核实'} |")
    w("")

    # ---- 官方维度
    w("## 五、腾讯官方国服维度\n")
    ov = qq["match_overview"]
    w(
        f"日期 {qq['date']}，版本 {qq['version']}，当日对局 {ov['total_games']:,} 局，"
        f"平均名次 {ov['avg_rank']}，平均等级 {ov['avg_level']}。\n"
    )
    w("**棋子榜 Top 12（按样本）**\n")
    w("| 棋子 | 评级 | 均名 | 环比 | 前四率 | 登顶率 | 登场率 |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for h in sorted(qq["hero_rank"], key=lambda x: -x["sample"])[:12]:
        w(
            f"| {h['name']} | {h['tier']} | {h['avg_rank']:.2f} | {h['avg_rank_delta']:+.2f} | "
            f"{pct(h['top4_rate'])} | {pct(h['win_rate'])} | {pct(h['play_rate'])} |"
        )
    w("")
    w("**装备榜 Top 12（按样本）**\n")
    w("| 装备 | 评级 | 均名 | 前四率 | 登顶率 | 合成率 |")
    w("| --- | --- | --- | --- | --- | --- |")
    for e in sorted(qq["equip_rank"], key=lambda x: -x["sample"])[:12]:
        w(
            f"| {e['name']} | {e['tier']} | {e['avg_rank']:.2f} | {pct(e['top4_rate'])} | "
            f"{pct(e['win_rate'])} | {pct(e['build_rate'])} |"
        )
    w("")
    w("**羁绊榜 Top 12（按样本）**\n")
    w("| 羁绊 | 等级 | 评级 | 均名 | 前四率 | 登场率 |")
    w("| --- | --- | --- | --- | --- | --- |")
    for t in sorted(qq["trait_rank"], key=lambda x: -x["sample"])[:12]:
        w(
            f"| {t['name']} | {t.get('level')} | {t['tier']} | {t['avg_rank']:.2f} | "
            f"{pct(t['top4_rate'])} | {pct(t['play_rate'])} |"
        )
    w("")
    w("**三件套组合 Top 10（按样本）**\n")
    w("| 棋子 | 装备 | 均名 | 前四率 | 局数 |")
    w("| --- | --- | --- | --- | --- |")
    for c in sorted(qq["three_equip_rank"], key=lambda x: -x["sample"])[:10]:
        w(f"| {c['unit']} | {'、'.join(c['items'])} | {c['avg_rank']:.2f} | {pct(c['top4_rate'])} | {c['sample']:,} |")
    w("")

    # ---- 国服当日阵容榜
    dl = qq["daily_lineups"]
    w(f"**国服当日阵容榜 Top 15（{dl['date']}，样本 {dl['total_games']:,} 局）**\n")
    w("| # | 评级 | 阵容 | 标签 | 均名 | 前四率 | 登顶率 | 局数 | 成型等级 |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, c in enumerate(dl["comps"][:15], 1):
        w(
            f"| {i} | {c['tier']} | {c['name']} | {c['lineup_tag'] or '--'} | {c['avg_rank']:.2f} | "
            f"{pct(c['top4_rate'])} | {pct(c['win_rate'])} | {c['games']:,} | {c['final_level']} |"
        )
    w("")

    # ---- 跨源对比
    w("## 六、跨源对比：同一套阵容在外服与国服的表现\n")
    w("以棋子集合做匹配（Jaccard ≥ 0.6）。外服用 tactics.tools Diamond+，国服用官方当日阵容榜。\n")
    qq_comps = dl["comps"]
    tt_diamond = next(r for r in tt_ranks if r["rank_label"] == "Diamond+")["comps"]["comps"]

    chess = json.loads((BASE / "chess.js").read_text(encoding="utf-8"))["data"]
    id2key = {str(x["TFTID"]): x["hero_EN_name"] for x in chess if x.get("TFTID") and x.get("hero_EN_name")}

    def qq_keys(comp):
        return unit_key_set(id2key.get(str(i)) for i in comp["lineup_ids"])

    def tt_keys(comp):
        return unit_key_set(comp.get("lineup") or [])

    w("| 外服阵容 | 外服均名 | 外服前四 | 国服对应阵容 | 国服均名 | 国服前四 | 匹配度 |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for comp in tt_diamond[:15]:
        match, score = best_match(tt_keys(comp), qq_comps, qq_keys)
        if match:
            w(
                f"| {comp['name']} | {comp['avg_place']:.2f} | {pct(comp['top4_rate'])} | {match['name']} | "
                f"{match['avg_rank']:.2f} | {pct(match['top4_rate'])} | {score:.2f} |"
            )
        else:
            w(f"| {comp['name']} | {comp['avg_place']:.2f} | {pct(comp['top4_rate'])} | 未匹配到 | -- | -- | {score:.2f} |")
    w("")

    # ---- lolchess 与 tactics.tools 对照
    w("### lolchess.gg tier 榜 vs tactics.tools 统计\n")
    w("| lolchess 阵容 | Tier | 对应 tactics.tools 阵容 | 外服均名 | 匹配度 |")
    w("| --- | --- | --- | --- | --- |")
    for d in lc["decks"][:15]:
        keys = unit_key_set(d.get("unit_ids") or [])
        match, score = best_match(keys, tt_diamond, tt_keys)
        if match:
            w(f"| {d['name']} | {d['tier'] or '--'} | {match['name']} | {match['avg_place']:.2f} | {score:.2f} |")
        else:
            w(f"| {d['name']} | {d['tier'] or '--'} | 未匹配到 | -- | {score:.2f} |")
    w("")

    w("## 七、使用说明\n")
    w("- 所有源都不需要 API key，直接 `python fetch_multi_sources.py` 即可刷新。")
    w("- tactics.tools 的段位 key：0=Master+、1=Diamond+、2=Emerald+、3=Platinum+。")
    w("- Data Dragon 的 `tft-augment.json` 偶发 403，脚本会自动跳过。")
    w("- 外服与国服是不同服务器、不同版本节奏，数值只做趋势参考，不能直接横比。")
    w("- 官方装备榜/羁绊榜的 `avg_rank` 与前四率口径不完全自洽（例如窃贼手套前四率会超过 100%），已做 100% 截断，解读时以前四率+评级为主。")

    out = SRC / "multi_source_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("输出:", out)


if __name__ == "__main__":
    main()
