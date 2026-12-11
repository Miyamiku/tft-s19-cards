#!/usr/bin/env python3
"""生成「热门阵容图」单张 PNG。

国服热门（腾讯官方阵容榜，按登场率）+ 外服热门（tactics.tools Diamond+），
按棋子集合匹配后合并成一张图，每套阵容含站位、核心装备、双服数据。

输出：热门阵容图_S19.png
运行：python make_hot_comp_image.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import make_card_images as M
from fetch_multi_sources import load_tactics, load_lolchess
from versions import APP_VERSION, tactics_version, guide_version

BASE = Path(__file__).resolve().parent
OUT = BASE / "热门阵容图_S19.png"

CHAMP = M.CHAMP
ROWS, COLS = M.ROWS, M.COLS


def load(name):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 数据准备

def unit_info(ch):
    return {
        "name": ch["displayName"],
        "img": CHAMP + ch["name"],
        "cost": int(ch.get("price") or 1),
        "range": int(ch.get("attackRange") or 1),
    }


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def official_pool(by_key):
    """官方阵容：复用 make_card_images.prepare() 的整理结果。"""
    comps, raw = M.prepare()

    # 等级节奏：按 (主C 棋子名, 成型等级, 样本数) 从原始 detail 里回查
    lvl_index = {}
    for r in raw["comps"]:
        rk = r["rank"]
        lv = (r.get("detail") or {}).get("level_data") or []
        if not lv:
            continue
        ch = by_key.get(rk.get("lineup", {}).get("main_c_chess_id"))
        key = (ch["displayName"] if ch else None,
               int(rk.get("final_level") or 0), int(rk.get("comp_s") or 0))
        lvl_index[key] = [{"lv": int(x["degree"]),
                           "avg": float((x.get("info") or {}).get("avg_rank") or 0),
                           "pct": float((x.get("info") or {}).get("use_num_percent") or 0)}
                          for x in lv]

    for c in comps:
        c["_src"] = "official"
        # 星级：只标记有三星要求的棋子（3 星占比 >= 15%），其余不显示星标
        star_map = {}
        for k in c.get("keys") or []:
            if k["s3"] >= 0.15:
                star_map[k["name"]] = 3
                k["_star"] = 3
            else:
                k["_star"] = 0
        for u in c["board"]:
            u["star"] = star_map.get(u["name"], 0)
        for v in c.get("variants") or []:
            for u in v["board"]:
                u["star"] = star_map.get(u["name"], 0)
        c["levels"] = lvl_index.get((c["carry"], c["finalLevel"], c["useNum"])) or []
    return comps, raw


def foreign_pool(by_id, by_key):
    """tactics.tools Diamond+ 阵容。"""
    tt = load_tactics()
    rank = next(r for r in tt["ranks"] if r["rank_key"] == 1)
    rank["display_patch"] = tactics_version(tt, rank["comps"]["patch"])
    out = []
    for c in rank["comps"]["comps"]:
        pool = {u["id"]: u for u in c.get("unit_pool") or []}
        lineup = [x for x in (c.get("lineup") or [])]
        units = []
        for uid in lineup:
            u = pool.get(uid)
            ch = by_id.get(uid) or by_key.get(uid)
            if u:
                units.append({"name": u["name"], "img": u["img"],
                              "cost": int(u.get("cost") or 1),
                              "range": int(u.get("range") or 1),
                              "star": 3 if int(u.get("star") or 0) >= 3 else 0})
            elif ch:
                info = unit_info(ch)
                info["star"] = 0
                units.append(info)
        if not units:
            continue
        carries = [x["name"] for x in (c.get("carries") or [])][:2]
        items = {}
        for it in c.get("items") or []:
            items.setdefault(it["unit"], []).append(it["item"])
        out.append({
            "name": c["name"],
            "tier": "",
            "tag": "外服",
            "carry": carries[0] if carries else units[0]["name"],
            "carries": carries,
            "units": units,
            "rosterIds": lineup,
            "carryIds": {x["id"].casefold() for x in (c.get("carries") or [])[:2]},
            "unitNames": {u["name"] for u in units},
            "avg": float(c["avg_place"]),
            "top4": min(1.0, float(c["top4_rate"])),
            "win": min(1.0, float(c["win_rate"])),
            "useRate": float(c["play_rate"]),
            "useNum": int(c["count"]),
            "lpDelta": float(c.get("lp_delta") or 0),
            "trend": [{"date": d.get("date", ""),
                       "rate": float(d.get("play_rate") or 0),
                       "avg": float(d.get("avg_place") or 0)}
                      for d in (c.get("date_stats") or [])],
            "items": items,
            "traits": [{"id": t["id"], "name": t["name"], "level": int(t.get("level") or 1)}
                       for t in (c.get("traits") or []) if int(t.get("level") or 0) >= 1],
            "unitPool": sorted(
                [{"name": u["name"], "img": u.get("img", ""),
                  "avg": float(u.get("avg_place") or 0), "count": int(u.get("count") or 0),
                  "star": 3 if int(u.get("star") or 0) >= 3 else 0}
                 for u in (c.get("unit_pool") or [])
                 if int(u.get("count") or 0) >= max(5, int(c.get("count") or 0) * 0.05)],
                key=lambda x: x["avg"])[:6],
            "winCons": sorted(
                [{"units": w.get("units") or [], "avg": float(w.get("avg_place") or 0),
                  "count": int(w.get("count") or 0)}
                 for w in (c.get("win_cons") or []) if w.get("units")],
                key=lambda x: x["avg"]),
            "_src": "foreign",
            "patch": rank["comps"]["patch"],
            "totalGames": rank["comps"]["total_games"],
        })
    return out, rank


def aug_index():
    """站点键 → 同赛季游戏 ID → 腾讯国服图鉴；缺项再查 Riot 简中图鉴。"""
    from fetch_multi_sources import OUT as sources
    ids_file = sources / "lolchess_augment_ids.json"
    refs = load(ids_file) if ids_file.is_file() else {}
    ids = refs.get("ids", {}) if refs.get("season") == "set19" else {}
    entries = {x["augments"].casefold(): x for x in load("hex.js")["data"].values() if x.get("augments")}
    zh_file = sources / "ddragon_augments_zh.json"
    if zh_file.is_file():
        zh = load(zh_file)
        for key, item in zh["data"].items():
            if re.search(r"[一-鿿]", item.get("name", "")):
                entries.setdefault(key.casefold(), {"name": item["name"], "augments": key,
                    "imgUrl": f"https://ddragon.leagueoflegends.com/cdn/{zh['version']}/img/tft-augment/{key}.png"})

    def find(value):
        return entries.get(ids.get(value, "").casefold())
    return find


def lolchess_pool():
    """lolchess.gg 阵容：站位、星级、装备、强化符文。"""
    data = load_lolchess()
    find = aug_index()
    out = []
    for d in data["decks"]:
        augs = []
        for a in d.get("augments") or []:
            x = find(a)
            if x:
                augs.append({"key": a, "name": x["name"], "img": x.get("imgUrl") or ""})
        out.append({
            "name": d["name"],
            "version": guide_version(data["version"]),
            "tier": d.get("tier") or "",
            "units": {str(k).casefold() for k in d["unit_ids"]},
            "slots": d.get("slots") or [],
            "augments": augs,
        })
    return out


def match_lolchess(comp, decks):
    """按棋子集合 Jaccard 匹配 lolchess.gg 阵容。"""
    mine = {str(k).casefold() for k in comp["rosterIds"]}
    best, score = None, 0.0
    for d in decks:
        s = jaccard(mine, d["units"])
        if s > score:
            best, score = d, s
    return (best, score) if score >= 0.6 else (None, score)


def merge(official, foreign):
    """把外服阵容挂到官方阵容上（棋子集合 Jaccard >= 0.6）。"""
    for o in official:
        best, score = None, 0.0
        roster = {str(k).casefold() for k in o["rosterIds"]}
        for f in foreign:
            if f["carryIds"] and o["carryId"].casefold() not in f["carryIds"]:
                continue
            s = jaccard(roster, {k.casefold() for k in f["rosterIds"]})
            if s > score:
                best, score = f, s
            elif s == score:
                best = None
        o["foreign"] = best if score >= 0.6 else None
        o["matchScore"] = score

    used = {id(o["foreign"]) for o in official if o["foreign"]}
    extra = [f for f in foreign if id(f) not in used]
    return extra


def pick_hot(official, foreign, extra, n_cn=10, n_extra=4):
    """国服按登场率取前 n_cn；外服未匹配的高登场率阵容补 n_extra。"""
    cn = sorted(official, key=lambda c: (-c["useRate"], c["avg"]))[:n_cn]
    cn.sort(key=lambda c: c["avg"])
    ex = sorted(extra, key=lambda c: (-c["useRate"], c["avg"]))[:n_extra]
    ex.sort(key=lambda c: c["avg"])
    return cn, ex


def board_for(o):
    """站位：官方站位优先，否则按射程示意。"""
    if o.get("board"):
        return o["board"], o.get("autoBoard", False)
    return M.auto_layout(o["units"], o["carry"]), True


def eq_icons(names, eq_by_name):
    out = []
    for nm in names or []:
        e = eq_by_name.get(nm)
        if e and e.get("imagePath"):
            out.append({"name": e["name"], "img": e["imagePath"]})
    return out


def trait_icon(tid, traits_map):
    t = traits_map.get(tid) or {}
    return t.get("imagePath")


# ---------------------------------------------------------------- 渲染

CSS = M.CSS + """
.hotwrap{padding:28px 26px 24px}
.hothead{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;
  margin-bottom:18px;padding-bottom:14px;border-bottom:2px solid var(--line)}
.hothead h1{font-size:28px;letter-spacing:.5px}
.hothead .sub{color:var(--ink-2);font-size:13px;margin-top:7px;line-height:1.7}
.hothead .sub b{color:var(--ink)}
.legend{display:flex;gap:14px;flex:none;font-size:12px;color:var(--ink-2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend i{width:11px;height:11px;border-radius:4px;display:block}
.legend .cn{background:var(--accent)}
.legend .fo{background:#8fb8d8}

.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:14px}
.hc{background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:15px;
  display:flex;flex-direction:column;gap:11px;
  box-shadow:0 1px 0 #fff inset,0 10px 26px -18px rgba(190,110,130,.6)}
.hc .hd{display:flex;gap:10px;align-items:center;height:58px}
.hc .rk{flex:none;width:30px;height:30px;border-radius:9px;background:#f3c3cd;color:#6d3d49;
  display:grid;place-items:center;font-size:13px;font-weight:700}
.hc .rk.t1{background:var(--accent);color:#fff}
.hc .ttl{flex:none;width:318px;height:52px;display:flex;flex-direction:column;
  justify-content:center}
.hc .ttl .nm{font-size:15px;font-weight:680;line-height:1.35;max-height:41px;overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.hc .ttl .mt{color:var(--ink-3);font-size:11px;margin-top:2px;white-space:nowrap}
.hc .roster{flex:1;min-width:0;display:flex;justify-content:flex-end;gap:4px}
.hc .ru{position:relative;width:40px;flex:none}
.hc .ru .im{width:40px;height:40px;border-radius:10px;overflow:hidden;display:block;
  border:1.5px solid var(--line);background:#f7dfe4}
.hc .ru .im.c1{border-color:#9a8f92}.hc .ru .im.c2{border-color:#57a67a}
.hc .ru .im.c3{border-color:#4f86c9}.hc .ru .im.c4{border-color:#a666cf}
.hc .ru .im.c5{border-color:#e0a23a}
.hc .ru .im.main{border-color:var(--accent);border-width:2px}
.hc .ru .im img{width:100%;height:100%;object-fit:cover;display:block}
.hc .ru .nm{font-size:9px;color:var(--ink-2);text-align:center;margin-top:2px;
  line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.hc .ru .stars{top:-3px}
.hc .ru .stars i{filter:drop-shadow(0 0 1px rgba(60,30,40,.75))}
.hc .traits{display:flex;flex-wrap:wrap;gap:5px;height:54px;align-content:flex-start;overflow:hidden}
.hc .tr{display:inline-flex;align-items:center;gap:4px;padding:2px 8px 2px 4px;
  border:1px solid var(--line);border-radius:999px;background:#fdeef1;font-size:11px;
  white-space:nowrap}
.hc .tr img{width:17px;height:17px;display:block;border-radius:50%;background:#6b4a53;padding:2px}
.hc .tr i{font-style:normal;color:var(--ink-3)}
.hc .mid{display:flex;gap:15px;align-items:stretch;height:322px}
.hc .boardcol{flex:none;width:358px;display:flex;flex-direction:column;gap:6px}
.hc .infocol{flex:1;min-width:0;display:flex;flex-direction:column;gap:8px;
  justify-content:space-between}
.hc .src{font-size:10px;color:var(--ink-3);text-align:center;line-height:1.4;
  height:14px;white-space:nowrap}
.hc .src.warn{color:#c98a4b}
.hc .board .tag{font-size:9px}
.hc .sec{font-size:11px;height:17px;flex:none}
.hc .equips{gap:5px;height:86px;flex:none}
.hc .eq .who{width:74px;font-size:11px}
.hc .eq .its img{width:24px;height:24px;border-radius:6px}

.ph{border:1px dashed var(--line);border-radius:10px;background:#fffcfd;color:var(--ink-3);
  font-size:11px;display:grid;place-items:center;text-align:center;line-height:1.5}
.ph.tall{height:100%}

.mini{display:grid;grid-template-columns:repeat(2,1fr);gap:6px;height:92px;flex:none}
.mk{display:flex;align-items:center;gap:7px;border:1px solid var(--line);
  border-radius:10px;padding:5px 7px;background:#fffcfd}
.mk img{width:30px;height:30px;border-radius:7px;display:block;background:#f7dfe4;flex:none}
.mk .kn{font-size:11px;font-weight:600;line-height:1.3}
.mk .ks{font-size:10px;color:var(--ink-3);white-space:nowrap}
.nos3{font-size:11px;color:var(--ink-3);border:1px dashed var(--line);border-radius:10px;
  padding:9px 10px;background:#fffcfd;text-align:center}

.lvbox{display:flex;flex-direction:column;gap:5px;flex:1;min-height:0;justify-content:center}
.lv{display:flex;align-items:center;gap:8px;font-size:11px;color:var(--ink-2)}
.lv b{flex:none;width:36px;font-weight:600;color:var(--ink-3)}
.lv.on b{color:var(--accent)}
.lv .bar{flex:1;height:5px;border-radius:3px;background:#f5d9df;overflow:hidden}
.lv .bar span{display:block;height:100%;background:#f0b6bf}
.lv.on .bar span{background:var(--accent)}
.lv .pc{flex:none;width:34px;text-align:right;font-variant-numeric:tabular-nums}
.lv .av{flex:none;width:62px;text-align:right;font-size:10px;color:var(--ink-3);
  font-variant-numeric:tabular-nums}
.augs{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;height:38px;flex:none}
.ag{display:flex;align-items:center;gap:6px;border:1px solid var(--line);
  border-radius:10px;padding:5px 7px;background:#fffcfd}
.ag img{width:24px;height:24px;border-radius:6px;display:block;background:#f7dfe4;flex:none}
.ag .an{font-size:11px;line-height:1.25}
.ag .aa{font-size:10px;color:var(--ink-3)}
.duo{display:flex;flex-wrap:wrap;gap:5px}
.duo .d{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);
  border-radius:999px;padding:2px 9px 2px 4px;background:#fffcfd;font-size:11px}
.duo .d img{width:20px;height:20px;border-radius:50%;display:block;background:#f7dfe4;flex:none}
.duo .d b{font-weight:650;font-variant-numeric:tabular-nums}
.duo .d em{font-style:normal;color:var(--ink-3);font-size:10px}

.vars{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.var{border:1px solid var(--line);border-radius:11px;padding:7px;background:#fffcfd}
.var .vh{display:flex;justify-content:space-between;align-items:baseline;
  font-size:11px;margin-bottom:5px;white-space:nowrap}
.var .vh b{font-size:11px}
.var .vh span{color:var(--ink-3);font-size:10px}
.var .vu{color:var(--ink-2);font-size:10px;margin-top:5px;line-height:1.45;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.var .board{border-radius:9px}
.var .board .tag{display:none}

.stars{position:absolute;left:0;right:0;top:3px;display:flex;justify-content:center;gap:1.5px;
  z-index:3;pointer-events:none}
.stars i{display:block;width:var(--s);height:var(--s);clip-path:polygon(
  50% 0,61% 35%,98% 35%,68% 57%,79% 91%,50% 70%,21% 91%,32% 57%,2% 35%,39% 35%)}
.stars i.on{background:#ffd24a}
.stars i.off{background:rgba(255,255,255,.45)}

.s3{display:flex;flex-direction:column;gap:6px}
.s3 .r{display:flex;align-items:center;gap:9px;border:1px solid var(--line);
  border-radius:10px;padding:6px 8px;background:#fffcfd}
.s3 .r.hot{border-color:#f0b6bf;background:#fdeef1}
.s3 .r img{width:32px;height:32px;border-radius:8px;display:block;background:#f7dfe4;flex:none}
.s3 .r .nm{font-size:12px;font-weight:600;width:62px;flex:none}
.s3 .r .st{flex:none;width:34px;position:relative;height:12px}
.s3 .r .st .stars{top:1px}
.s3 .r .bar{flex:1;height:5px;border-radius:3px;background:#f5d9df;overflow:hidden}
.s3 .r .bar span{display:block;height:100%;background:#e0a23a;min-width:2px}
.s3 .r .pc{flex:none;width:74px;text-align:right;font-size:11px;color:var(--ink-2);
  font-variant-numeric:tabular-nums}
.s3 .r .tip{flex:none;font-size:10px;color:#c98a4b;width:52px;text-align:right}
.s3 .hd{display:flex;align-items:center;gap:9px;font-size:10px;color:var(--ink-3);
  padding:0 8px}
.s3 .hd .nm{width:62px;flex:none}
.s3 .hd .st{width:30px;flex:none}
.s3 .hd .bar{flex:1}
.s3 .hd .pc{width:74px;flex:none;text-align:right}
.s3 .hd .tip{width:52px;flex:none;text-align:right}

.dual{display:grid;grid-template-columns:1fr 1fr;gap:8px;height:100px;flex:none}
.dcol{border:1px solid var(--line);border-radius:12px;padding:8px 10px;background:#fffcfd;
  display:flex;flex-direction:column}
.dcol .dh{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--ink-2);
  font-weight:600;margin-bottom:6px;white-space:nowrap}
.dcol .dh i{width:8px;height:8px;border-radius:3px;display:block;flex:none}
.dcol.cn .dh i{background:var(--accent)}
.dcol.fo .dh i{background:#8fb8d8}
.dcol .dh em{font-style:normal;color:var(--ink-3);font-weight:400;margin-left:auto;
  font-size:10px;white-space:nowrap}
.dcol .nums{display:grid;grid-template-columns:repeat(3,1fr);gap:4px}
.dcol .n .k{font-size:10px;color:var(--ink-3);white-space:nowrap}
.dcol .n .v{font-size:15px;font-weight:680;line-height:1.25;font-variant-numeric:tabular-nums}
.dcol .bar{height:3px;border-radius:2px;background:#f5d9df;margin-top:5px;overflow:hidden}
.dcol .bar span{display:block;height:100%;background:var(--accent)}
.dcol.fo .bar span{background:#8fb8d8}
.dcol .none{color:var(--ink-3);font-size:11px;padding:8px 0;line-height:1.5;flex:1;
  display:grid;place-items:center;text-align:center}
.foot{color:var(--ink-3);font-size:11px;line-height:1.7;margin-top:14px}
.foot b{color:var(--ink-2)}
"""

HEX_W, HEX_H, HEX_GAP = 41, 47, 3


def star_html(n, size=9):
    """n 颗星，实心表示已达星级。"""
    if not n:
        return ""
    out = ['<span class="stars" style="--s:%dpx">' % size]
    for i in range(3):
        out.append('<i class="%s"></i>' % ("on" if i < n else "off"))
    return "".join(out) + "</span>"


def board_html(cells, main=None, labels=False):
    """带星级标记的棋盘。cells 里可带 star 字段。"""
    w, h, gap, pad = HEX_W, HEX_H, HEX_GAP, 13
    pitch_y = h * 0.75 + gap
    inner_h = pitch_y * (ROWS - 1) + h
    html = '<div class="board" style="height:%dpx">' % (inner_h + pad * 2)
    for r in range(ROWS):
        for c in range(COLS):
            x = c * (w + gap) + ((w + gap) / 2 if r % 2 else 0) + pad
            html += ('<div class="hex" style="left:%dpx;top:%dpx;width:%dpx;height:%dpx"></div>'
                     % (x, r * pitch_y + pad, w, h))
    for u in cells:
        x = u["col"] * (w + gap) + ((w + gap) / 2 if u["row"] % 2 else 0) + pad
        cls = "unit c%d" % u["cost"] + (" main" if main and u["name"] == main else "")
        star = star_html(u.get("star"), 8)
        name = u["name"]
        html += ('<div class="%s" style="left:%dpx;top:%dpx;width:%dpx;height:%dpx">'
                 '<img src="%s" alt="">'
                 '<span class="shade"></span><span class="tag">%s</span>%s</div>'
                 % (cls, x, u["row"] * pitch_y + pad, w, h, u["img"], name, star))
    return html + "</div>"


def chips(traits, traits_map):
    out = ['<div class="traits">']
    for t in traits:
        img = t.get("img") or trait_icon(t.get("id") or t.get("trait_id"), traits_map)
        icon = '<img src="%s" alt="">' % img if img else ""
        num = t.get("num") or t.get("level") or 0
        out.append('<span class="tr">%s%s<i>%s</i></span>' % (icon, t["name"], num))
    return "".join(out) + "</div>"


def dual_col(kind, label, note, avg, top4, win, rate, num):
    if avg is None:
        return ('<div class="dcol %s"><div class="dh"><i></i>%s<em>%s</em></div>'
                '<div class="none">该服暂无对应阵容数据</div></div>' % (kind, label, note))
    return (
        '<div class="dcol %s"><div class="dh"><i></i>%s<em>%s</em></div>'
        '<div class="nums">'
        '<div class="n"><div class="k">平均名次</div><div class="v">%.2f</div></div>'
        '<div class="n"><div class="k">前四率</div><div class="v">%.1f%%</div></div>'
        '<div class="n"><div class="k">登顶率</div><div class="v">%.1f%%</div></div>'
        '</div>'
        '<div class="bar"><span style="width:%.1f%%"></span></div>'
        '<div class="k" style="font-size:10px;color:var(--ink-3);margin-top:4px">'
        '登场率 %.2f%%　样本 %s 局</div></div>'
    ) % (kind, label, note, avg, top4 * 100, win * 100,
         min(100, top4 * 100), rate * 100, f"{num:,}")


def roster_html(board, carry):
    """标题行右侧：本阵容全部棋子图标 + 名称 + 星级。"""
    items = []
    for u in board:
        cls = "im c%d" % u["cost"] + (" main" if u["name"] == carry else "")
        items.append(
            '<div class="ru"><span class="%s"><img src="%s" alt=""></span>'
            '%s<div class="nm">%s</div></div>'
            % (cls, u["img"], star_html(u.get("star"), 8), u["name"])
        )
    return '<div class="roster">%s</div>' % "".join(items)


def hot_card(c, idx, traits_map, eq_by_name, unit_img):
    board, auto = board_for(c)
    carry = c["carry"]

    equips = []
    if c["_src"] == "official":
        equips.append(("主C " + carry, c["equipMain"]))
        if c.get("assistName"):
            equips.append(("副C " + c["assistName"], c["equipAssist"]))
        if c.get("secondName"):
            equips.append(("副C " + c["secondName"], c["equipSecond"]))
    else:
        for nm in c.get("carries") or [carry]:
            equips.append(("主C " + nm, eq_icons(c["items"].get(nm), eq_by_name)))
    # 固定 3 行，缺的补空行保证对齐
    while len(equips) < 3:
        equips.append(("", []))
    eq_html = '<div class="equips">' + "".join(
        M.eq_row(who, items) if who else '<div class="eq"></div>'
        for who, items in equips[:3]) + "</div>"

    if c["_src"] == "official":
        cn = dual_col("cn", "国服 · 官方", c.get("tier") or "--",
                      c["avg"], c["top4"], c["win"], c["useRate"], c["useNum"])
        f = c.get("foreign")
        fo = dual_col("fo", "外服 · Diamond+", "匹配 %.0f%%" % (c["matchScore"] * 100),
                      f["avg"], f["top4"], f["win"], f["useRate"], f["useNum"]) if f else \
            dual_col("fo", "外服 · Diamond+", "未匹配", None, 0, 0, 0, 0)
        meta = "%s　·　成型 %d 级　·　第 %d 位" % (c["tag"], c["finalLevel"], idx + 1)
        face = c["carryImg"]
        traits = c["traits"]
    else:
        cn = dual_col("cn", "国服 · 官方", "未匹配", None, 0, 0, 0, 0)
        fo = dual_col("fo", "外服 · Diamond+", "外服热门",
                      c["avg"], c["top4"], c["win"], c["useRate"], c["useNum"])
        meta = "外服热门　·　第 %d 位" % (idx + 1)
        face = next((u["img"] for u in c["units"] if u["name"] == carry), c["units"][0]["img"])
        traits = c["traits"][:6]

    src_note = ('<div class="src%s">%s</div>'
                % (" warn" if auto else "", "示意站位 · 按射程自动排布"
                   if auto else "官方推荐站位"))

    # 关键棋子星级（官方）/ 核心棋子表现（外服）——固定 2×2，缺的用 lolchess.gg 补
    lc = c.get("lolchess")
    keys_title = "关键棋子星级" if c["_src"] == "official" else "核心棋子表现"
    keys_src = ""
    cells = []
    if c["_src"] == "official" and c.get("keys"):
        for k in c["keys"][:4]:
            cells.append(
                '<div class="mk"><img src="%s" alt=""><div><div class="kn">%s</div>'
                '<div class="ks">2星 %.0f%%　3星 %.0f%%</div></div></div>'
                % (k["img"], k["name"], k["s2"] * 100, k["s3"] * 100))
    elif c["_src"] == "foreign" and c.get("unitPool"):
        for u in c["unitPool"][:4]:
            cells.append(
                '<div class="mk"><img src="%s" alt="">%s<div><div class="kn">%s</div>'
                '<div class="ks">均名 %.2f　%d 局</div></div></div>'
                % (unit_img.get(u["name"], ""), star_html(u.get("star", 0), 7), u["name"],
                   u["avg"], u["count"]))
    elif lc:
        # 官方无星级数据时，用 lolchess.gg 的推荐星级 + 出装
        keys_title = "关键棋子星级"
        keys_src = "lolchess.gg"
        slots = sorted(lc["slots"], key=lambda s: (-len(s.get("items") or []), s.get("star") or 0))
        for s in slots[:4]:
            cells.append(
                '<div class="mk"><img src="%s" alt="">%s<div><div class="kn">%s</div>'
                '<div class="ks">推荐 %d 星　%d 件装备</div></div></div>'
                % (unit_img.get(s["unit"], ""), star_html(s.get("star") or 2, 7),
                   s["unit"], int(s.get("star") or 2), len(s.get("items") or [])))
    if not cells:
        extra_html = ('<div class="sec">%s</div>'
                      '<div class="mini"><div class="ph" style="grid-column:1/-1">'
                      '暂无该阵容的关键棋子数据</div></div>' % keys_title)
    else:
        while len(cells) < 4:
            cells.append('<div class="mk ph"></div>')
        extra_html = '<div class="sec">%s%s</div><div class="mini">%s</div>' % (
            keys_title,
            '<em>%s</em>' % keys_src if keys_src else "", "".join(cells))

    # 等级节奏（官方）：各等级均名与占比，填补棋盘下方
    lvl_html = '<div class="sec">等级节奏 <em>各等级成型占比与均名</em></div>'
    rows = ""
    if c.get("levels"):
        rows = "".join(
            '<div class="lv%s"><b>%d 级</b>'
            '<div class="bar"><span style="width:%.0f%%"></span></div>'
            '<span class="pc">%.0f%%</span><span class="av">均名 %.2f</span></div>'
            % (" on" if x["lv"] == c["finalLevel"] else "", x["lv"],
               min(100.0, x["pct"] * 100), x["pct"] * 100, x["avg"])
            for x in c["levels"] if x["pct"] > 0.001)
    if rows:
        lvl_html += '<div class="lvbox">%s</div>' % rows
    else:
        # 官方无等级分布时，用外服近两日登场率与均名趋势补齐
        f = c.get("foreign") or (c if c["_src"] == "foreign" else None)
        tr = (f or {}).get("trend") or []
        if tr:
            lvl_html = '<div class="sec">外服趋势 <em>tactics.tools 近 %d 日</em></div>' % len(tr)
            top = max(x["rate"] for x in tr) or 1.0
            lvl_html += '<div class="lvbox">%s</div>' % "".join(
                '<div class="lv"><b>%s</b>'
                '<div class="bar"><span style="width:%.0f%%"></span></div>'
                '<span class="pc">%.1f%%</span><span class="av">均名 %.2f</span></div>'
                % (x["date"][5:], min(100.0, x["rate"] / top * 100),
                   x["rate"] * 100, x["avg"])
                for x in tr)
        else:
            lvl_html += ('<div class="lvbox"><div class="ph tall">'
                         '暂无等级分布数据</div></div>')

    # 推荐强化符文（官方）——固定 3 格，官方缺失时用 lolchess.gg
    aug_cells = []
    aug_src = ""
    if c["_src"] == "official" and c.get("augments") and not c.get("augmentsInferred"):
        for a in c["augments"][:3]:
            aug_cells.append(
                '<div class="ag">%s<div><div class="an">%s</div>'
                '<div class="aa">均名 %.2f</div></div></div>'
                % ('<img src="%s" alt="">' % a["img"] if a.get("img") else "",
                   a["name"], a["avg"]))
    elif lc and lc.get("augments"):
        # 只显示能映射到国服官方中文名的符文，避免图上出现英文 ID
        picked = lc["augments"][:3]
        if picked:
            aug_src = "lolchess.gg"
            for a in picked:
                aug_cells.append(
                    '<div class="ag">%s<div><div class="an">%s</div>'
                    '<div class="aa">外服推荐</div></div></div>'
                    % ('<img src="%s" alt="">' % a["img"] if a.get("img") else "", a["name"]))
    if not aug_cells:
        aug_html = ('<div class="sec">推荐强化符文</div>'
                    '<div class="augs"><div class="ph" style="grid-column:1/-1">'
                    '暂无强化符文数据</div></div>')
    else:
        while len(aug_cells) < 3:
            aug_cells.append('<div class="ag ph"></div>')
        aug_html = '<div class="sec">推荐强化符文%s</div><div class="augs">%s</div>' % (
            '<em>%s</em>' % aug_src if aug_src else "", "".join(aug_cells))

    # 吃鸡条件（外服）
    win_html = ""
    if c["_src"] == "foreign" and c.get("winCons"):
        ws = "".join(
            '<span class="d">%s<b>%.2f</b><em>%d 局</em></span>'
            % ('<img src="%s" alt="">' % unit_img.get(w["units"][0], "")
               if unit_img.get(w["units"][0]) else "", w["avg"], w["count"])
            for w in c["winCons"][:4] if w.get("units"))
        if ws:
            win_html = ('<div class="sec">吃鸡关键棋子 <em>带上这些时均名更低</em></div>'
                        '<div class="duo">%s</div>' % ws)

    return (
        '<article class="hc">'
        '<div class="hd"><div class="rk%s">%d</div>'
        '<div class="ttl"><div class="nm">%s</div><div class="mt">%s</div></div>'
        '%s</div>'
        '%s'
        '<div class="mid">'
        '<div class="boardcol">%s%s%s</div>'
        '<div class="infocol">'
        '<div class="sec">核心装备</div>%s'
        '%s%s'
        '</div></div>'
        '<div class="sec">双服表现</div>'
        '<div class="dual">%s%s</div>'
        '</article>'
    ) % (" t1" if idx == 0 else "", idx + 1, c["name"], meta,
         roster_html(board, carry),
         chips(traits, traits_map),
         board_html(board, main=carry), src_note, lvl_html,
         eq_html, extra_html, aug_html, cn, fo)


def page(body, width):
    return ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<style>%s</style></head><body style='width:%dpx'>%s</body></html>"
            % (CSS, width, body))


def build_hot(n_total=12, out=None, title="云顶之弈 S19 热门阵容图", per_page=6):
    """生成热门阵容图。n_total 为卡片总数（国服 + 外服补充）。

    per_page 为每张图的卡片数（默认 6，即 2 列 × 3 行）；超过一页时
    输出多张图：热门阵容图_S19_p1.png、_p2.png……返回路径列表。
    """
    out = Path(out) if out else OUT
    by_id, by_key, traits_map, eq_by_key, _ = M.build_maps()
    eq = load("equip.js")["data"]
    eq_by_name = {x["name"]: x for x in eq if x.get("name")}

    official, raw = official_pool(by_key)
    foreign, rank = foreign_pool(by_id, by_key)
    extra = merge(official, foreign)
    n_extra = min(n_total - 1, max(2, round(n_total / 4)), len(extra))
    n_cn = max(1, n_total - n_extra)
    cn, ex = pick_hot(official, foreign, extra, n_cn=n_cn, n_extra=n_extra)

    # lolchess.gg 补齐：官方缺详情时提供星级、出装、站位、强化符文
    lc_decks = lolchess_pool()
    for c in cn + ex:
        c["lolchess"], c["lcScore"] = match_lolchess(c, lc_decks)
    print("lolchess.gg 匹配:", sum(1 for c in cn + ex if c.get("lolchess")), "/", len(cn + ex))

    unit_img = {x["displayName"]: CHAMP + x["name"]
                for x in load("chess.js")["data"] if x.get("displayName") and x.get("name")}
    for f in foreign:
        for u in f["units"]:
            unit_img.setdefault(u["name"], u["img"])

    print("国服热门:", len(cn), "外服补充:", len(ex))
    matched = sum(1 for c in cn if c.get("foreign"))
    print("国服热门中已匹配外服:", matched)

    date = raw.get("date", "")
    patch = rank["display_patch"]
    date = f"{raw.get('version') or '版本未知'} · {date}"
    lc_version = lc_decks[0]["version"] if lc_decks else "版本未知"
    total = rank["comps"]["total_games"]

    head_tpl = (
        '<div class="hothead"><div>'
        '<h1>%s</h1>'
        '<div class="sub">国服 <b>腾讯官方阵容榜</b>（%s，按登场率取 Top %d）　·　'
        '外服 <b>tactics.tools Diamond+</b>（%s，样本 %s 局）　·　'
        '棋子集合匹配度 ≥ 60%% 才做双服对比</div></div>'
        '<div class="legend"><span><i class="cn"></i>国服官方</span>'
        '<span><i class="fo"></i>外服统计</span></div></div>'
    )

    cards = [hot_card(c, i, traits_map, eq_by_name, unit_img) for i, c in enumerate(cn)]
    offset = len(cn)
    cards += [hot_card(c, offset + i, traits_map, eq_by_name, unit_img)
              for i, c in enumerate(ex)]

    foot = (
        '<div class="foot">'
        '<b>数据来源</b>　国服：腾讯官方云顶之弈主题站阵容榜（样本日期 %s）。'
        '外服：tactics.tools 团队阵容统计，%s，Diamond+ 段位，样本 %s 局。'
        f'外服攻略 LoLCHESS {lc_version} · 程序 {APP_VERSION}。'
        '站位与装备均为各自来源的统计推荐；标注「示意站位」的阵容官方暂无站位数据，'
        '按棋子射程自动排布，仅供参考。<br>'
        '<b>口径说明</b>　双服为不同服务器、不同版本节奏，数值只做趋势参考，不可直接横比。'
        '前四率与登顶率已做 100%% 截断。外服阵容按棋子集合与国服阵容匹配，'
        '匹配度不足 60%% 的不强行对比。'
        '</div>'
    ) % (date, patch, f"{total:,}")

    # 按 per_page 分页，每页一张图
    per_page = max(1, per_page)
    pages = [cards[i:i + per_page] for i in range(0, len(cards), per_page)] or [[]]
    total_pages = len(pages)

    W = 1720
    results = []
    for pi, page_cards in enumerate(pages, 1):
        ptitle = title if total_pages == 1 else "%s（%d/%d）" % (title, pi, total_pages)
        head = head_tpl % (ptitle, date, len(cn), patch, f"{total:,}")
        body = '<div class="hotwrap">%s<div class="grid">%s</div>%s</div>' % (
            head, "".join(page_cards), foot)
        if total_pages == 1:
            png = out
        else:
            png = out.with_name("%s_p%d%s" % (out.stem, pi, out.suffix))
        M.render_png(page(body, W), png, W, 2600 if total_pages > 1 else 4200)
        results.append(png)
        print("输出:", png)

    return results[0] if len(results) == 1 else results


def main():
    build_hot()


if __name__ == "__main__":
    main()
