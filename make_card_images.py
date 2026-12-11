#!/usr/bin/env python3
"""生成可分享的 S19 阵容图片。

  一图流_国服阵容榜.png     简洁总览：全部阵容一屏看清，不含站位
  cards/*.png              详细阵容图：官方站位 + 装备 + 过渡/变阵 + 海克斯 + 星级

数据来源：qq_official_s19_detail.json（fetch_detail.py 抓取的腾讯官方接口）
运行：python make_card_images.py
"""

from __future__ import annotations

import json
import sys
import subprocess
from tempfile import TemporaryDirectory
from versions import APP_VERSION
from pathlib import Path

from PIL import Image, ImageChops

BASE = Path(__file__).resolve().parent
OUT = BASE / "cards"
OFFICIAL_DETAIL = "qq_official_s19_detail.json"
CHAMP = "https://game.gtimg.cn/images/lol/act/img/tft/champions/"
CHROME = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/opt/chrome-linux/chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]

ROWS, COLS = 4, 7


def load(name):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


def build_maps():
    chess = load("chess.js")["data"]
    by_id = {str(x["TFTID"]): x for x in chess if x.get("TFTID")}
    by_key = {x["hero_EN_name"]: x for x in chess if x.get("hero_EN_name")}

    traits = {}
    for x in load("race.js")["data"] + load("job.js")["data"]:
        for k in (str(x.get("TFTID") or ""), str(x.get("raceId") or ""),
                  str(x.get("jobId") or ""), x.get("characterid") or ""):
            if k:
                traits[k] = x

    equip = load("equip.js")["data"]
    eq_by_key = {x["englishName"]: x for x in equip if x.get("englishName")}

    hexes = load("hex.js")["data"]
    hex_by_key = {x["augments"]: x for x in hexes.values() if x.get("augments")}
    return by_id, by_key, traits, eq_by_key, hex_by_key


# ---------------------------------------------------------------- 数据整理

def unit(ch):
    return {
        "name": ch["displayName"],
        "img": CHAMP + ch["name"],
        "cost": int(ch.get("price") or 1),
        "range": int(ch.get("attackRange") or 1),
    }


def star_html(n, size=8):
    """n 颗星，实心表示已达星级。"""
    if not n:
        return ""
    out = ['<span class="stars" style="--s:%dpx">' % size]
    for i in range(3):
        out.append('<i class="%s"></i>' % ("on" if i < n else "off"))
    return "".join(out) + "</span>"


def board_from(final_pos, by_id, by_key):
    """final_pos_data: [{chess_id, x, y}]，y=4 为最前排。"""
    cells = []
    for p in final_pos or []:
        ch = by_id.get(str(p.get("chess_id"))) or by_key.get(p.get("chess_id"))
        if not ch:
            continue
        u = unit(ch)
        u["row"] = ROWS - int(p["y"])      # y=4 → row 0（最上 = 最前排）
        u["col"] = int(p["x"]) - 1
        cells.append(u)
    return cells


def auto_layout(units, carry):
    """官方无站位数据时，按射程自动排布的示意站位。"""
    melee = [u for u in units if u["range"] <= 2]
    ranged = [u for u in units if u["range"] > 2]
    ranged.sort(key=lambda u: u["name"] != carry)
    slots = {}
    out = []

    def put(items, rows):
        i = 0
        for row in rows:
            take = min(COLS, len(items) - i)
            if take <= 0:
                break
            start = (COLS - take) // 2
            for k in range(take):
                u = dict(items[i + k])
                u["row"], u["col"] = row, start + k
                slots[(row, u["col"])] = u
                out.append(u)
            i += take

    put(melee, [0, 1])
    put(ranged, [3, 2])
    used = {(u["row"], u["col"]) for u in out}
    for u in units:
        if any(o["name"] == u["name"] for o in out):
            continue
        free = [(r, c) for r in range(ROWS) for c in range(COLS) if (r, c) not in used]
        if not free:
            break
        r, c = free[0]
        used.add((r, c))
        uu = dict(u)
        uu["row"], uu["col"] = r, c
        out.append(uu)
    return out


def pending_name(kind, key):
    print(f"名称待核实：{kind} ID {key}", file=sys.stderr)
    return f"{kind}名称待核实"


def trait_chips(traits, items):
    out = []
    for t in traits or []:
        num = int(t.get("chess_num") or 0)
        if num <= 1:
            continue
        tr = items.get(t.get("trait_id")) or {}
        out.append({"name": tr.get("name") or pending_name("羁绊", t.get("trait_id")), "num": num,
                    "img": tr.get("imagePath")})
    out.sort(key=lambda x: -x["num"])
    return out


def equip_icons(keys, eq_by_key):
    out = []
    for k in keys or []:
        e = eq_by_key.get(k)
        name = (e or {}).get("name") or pending_name("装备", k)
        out.append({"name": name, "img": (e or {}).get("imagePath")})
    return out


def comp_name(main_traits, carry_name, traits_map):
    items = []
    for t in main_traits or []:
        tr = traits_map.get(t.get("trait_id")) or {}
        if tr.get("name"):
            items.append((int(t.get("chess_num") or 0), tr["name"]))
    items.sort(key=lambda x: -x[0])
    names = [n for _, n in items[:2]]
    head = " / ".join(names)
    return f"{head} · {carry_name}" if head else carry_name


def prepare():
    by_id, by_key, traits, eq_by_key, hex_by_key = build_maps()
    raw = load(OFFICIAL_DETAIL)

    comps = []
    for r in raw["comps"]:
        rk = r["rank"]
        lu = rk["lineup"]
        carry_ch = by_key.get(lu.get("main_c_chess_id")) or by_id.get(rk.get("mc_champion_id_num"))
        comp_s = int(rk.get("comp_s") or 0)
        if not carry_ch or comp_s <= 0:
            continue

        det = r.get("detail") or {}
        chg = r.get("change") or {}
        lc = chg.get("level_change_lineup_data") or []

        variants = []
        for lv in sorted(lc, key=lambda x: int(x["level"])):
            if not lv.get("list"):
                continue
            e = lv["list"][0]
            v_units = [by_id.get(str(c)) or by_key.get(c) for c in e.get("lineup") or []]
            v_units = [u for u in v_units if u]
            variants.append({
                "level": int(lv["level"]),
                "avg": float(e.get("avg_rank") or 0),
                "top4": float(e.get("top_4_rate") or 0),
                "win": float(e.get("top_1_rate") or 0),
                "use": int(e.get("use_num") or 0),
                "board": board_from(e.get("final_pos_data"), by_id, by_key),
                "units": [u["displayName"] for u in v_units],
            })

        final_level = int(rk.get("final_level") or 0)
        own = set()
        own_units = []
        for cid in lu.get("chess_ids") or []:
            ch = by_key.get(cid) or by_id.get(str(cid))
            if ch:
                own.add(ch["displayName"])
                own_units.append(unit(ch))

        def overlap(v):
            return len(own & set(v["units"]))

        main_board = []
        cands = [v for v in variants if v["board"]]
        if cands:
            same = [v for v in cands if v["level"] == final_level]
            best = max(same or cands, key=overlap)
            main_board = best["board"]
        if not main_board:
            seen = set()
            for u in (r.get("position") or {}).get("content_pos_data") or []:
                pd = u.get("position_data") or []
                if not pd:
                    continue
                p = pd[0]
                key = (p["position"]["x"], p["position"]["y"])
                if key in seen:
                    continue
                seen.add(key)
                ch = by_id.get(str(u.get("chess_id")))
                if not ch:
                    continue
                uu = unit(ch)
                uu["row"] = ROWS - int(p["position"]["y"])
                uu["col"] = int(p["position"]["x"]) - 1
                main_board.append(uu)

        keys = []
        for k in det.get("key_champion_data") or []:
            ch = by_id.get(str(k.get("chess_id")))
            if not ch:
                continue
            info = k.get("info") or {}
            keys.append({
                "name": ch["displayName"],
                "img": CHAMP + ch["name"],
                "s2": float(info.get("2_star_percent") or 0),
                "s3": float(info.get("3_star_percent") or 0),
                "avg": float(info.get("avg_rank") or 0),
            })
        keys.sort(key=lambda x: x["avg"])

        augs = []
        for a in (det.get("augment_data") or [])[:4]:
            h = hex_by_key.get(a.get("rune_id")) or {}
            info = a.get("info") or {}
            name = h.get("name") or pending_name("强化符文", a.get("rune_id"))
            augs.append({"name": name, "img": h.get("imgUrl"),
                         "avg": float(info.get("avg_rank") or 0)})

        auto_board = False
        if not main_board:
            auto_board = True
            main_board = auto_layout(own_units, carry_ch["displayName"])

        # 星级标注：3 星占比 >= 15% 的棋子标 ★★★（与热门阵容图口径一致）
        star_map = {k["name"]: 3 for k in keys if k["s3"] >= 0.15}
        for u in main_board:
            u["star"] = star_map.get(u["name"], 0)
        for v in variants:
            for u in v["board"]:
                u["star"] = star_map.get(u["name"], 0)

        carry_name = carry_ch["displayName"]
        comps.append({
            "name": comp_name(rk.get("main_traits"), carry_name, traits),
            "carry": carry_name,
            "carryImg": CHAMP + carry_ch["name"],
            "tag": rk.get("lineup_tag") or "",
            "tier": rk.get("tier") or "",
            "score": float(rk.get("score") or 0),
            "finalLevel": final_level,
            "avg": float(rk.get("avg_rank") or 0),
            "delta": float(rk.get("avg_rank_delta") or 0),
            "useNum": comp_s,
            "dataVersion": "国服腾讯 " + (raw.get("version") or "版本未知")
                           + " · 统计 " + (raw.get("date") or "日期未知"),
            "rosterIds": lu.get("chess_ids") or [],
            "carryId": carry_ch.get("hero_EN_name") or "",
            "top4Comparable": 0 <= int(rk.get("top4_cnt") or 0) <= comp_s,
            "useRate": float(rk.get("comp_rate") or 0),
            "top4": min(1.0, int(rk.get("top4_cnt") or 0) / comp_s),
            "win": min(1.0, int(rk.get("top1_cnt") or 0) / comp_s),
            "traits": trait_chips(lu.get("traits"), traits),
            "board": main_board,
            "autoBoard": auto_board,
            "variants": variants,
            "equipMain": equip_icons(rk.get("main_c_chess_equip"), eq_by_key),
            "equipAssist": equip_icons(rk.get("assist_chess_equip"), eq_by_key),
            "equipSecond": equip_icons(rk.get("second_assist_chess_equip"), eq_by_key),
            "assistName": (by_key.get(rk.get("assist_chess_id")) or {}).get("displayName"),
            "secondName": (by_key.get(rk.get("second_assist_chess_id")) or {}).get("displayName"),
            "keys": keys[:4],
            "augments": augs[:3],
        })

    comps = [c for c in comps if c["useNum"] >= 20]
    comps.sort(key=lambda c: c["score"])
    # ---- 兜底补全：官方详情接口对部分阵容没返回数据 ----
    from collections import Counter
    aug_cnt = Counter()
    aug_info = {}
    for c in comps:
        for a in c.get("augments") or []:
            aug_cnt[a["name"]] += 1
            aug_info.setdefault(a["name"], a)
    top_augs = [aug_info[n] for n, _ in aug_cnt.most_common(5)]
    for c in comps:
        if not c.get("keys"):
            top = sorted(c["board"], key=lambda u: -int(u.get("cost") or 1))[:4]
            c["keys"] = [{"name": u["name"], "img": u["img"], "s2": 1.0,
                          "s3": 0.0, "avg": 0.0} for u in top]
            c["keysInferred"] = True
        if not c.get("augments") and top_augs:
            c["augments"] = top_augs
            c["augmentsInferred"] = True
    return comps, raw


# ---------------------------------------------------------------- 渲染

CSS = """
:root{
  --bg:#fdf2f4; --panel:#fffafb; --line:#f3d8de;
  --ink:#3d2b30; --ink-2:#7d6269; --ink-3:#b0969c;
  --tile:#ecccd3; --tile-hi:#f7dfe4; --tile-lo:#dcb3bd;
  --board:#fbeef1; --accent:#e2788f; --good:#3f8f6b; --bad:#d1584f;
  --c1:#9a8f92; --c2:#57a67a; --c3:#4f86c9; --c4:#a666cf; --c5:#e0a23a;
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--ink);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}
.sheet{padding:26px 24px 22px}
.head{margin-bottom:16px}
.head h1{font-size:25px;letter-spacing:.5px}
.head .sub{color:var(--ink-2);font-size:13px;margin-top:6px}
.head .sub b{color:var(--ink)}
.foot{color:var(--ink-3);font-size:11px;line-height:1.65;margin-top:14px}

.card{background:var(--panel);border:1px solid var(--line);border-radius:18px;
  padding:18px;display:flex;flex-direction:column;gap:14px;
  box-shadow:0 1px 0 #fff inset,0 10px 26px -18px rgba(190,110,130,.6)}
.chead{display:flex;gap:12px;align-items:center}
.tier{flex:none;width:42px;height:42px;border-radius:12px;display:grid;place-items:center;
  font-weight:800;font-size:19px;color:#fff;background:#c9b6bb}
.tier.S{background:#e2788f}.tier.A{background:#eb9aa8}
.tier.B{background:#f0b6bf;color:#7d4b55}.tier.C{background:#f6d5da;color:#96656f}
.ttl{flex:1;min-width:0}
.ttl .nm{font-size:17px;font-weight:680;line-height:1.35}
.ttl .mt{color:var(--ink-3);font-size:12px;margin-top:3px}
.roster{flex:none;display:flex;flex-wrap:nowrap;gap:4px;justify-content:flex-end;align-items:flex-start}
.roster .u{width:40px;flex:none;display:flex;flex-direction:column;gap:2px}
.roster .u .im{width:40px;height:40px;border-radius:10px;overflow:hidden;border:2px solid transparent;background:#f7dfe4;display:block}
.roster .u.main .im{border-color:var(--accent)}
.roster .u .im img{width:100%;height:100%;object-fit:cover;display:block}
.roster .u .nm{font-size:9px;color:var(--ink-2);text-align:center;line-height:1.2;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.traits{display:flex;flex-wrap:wrap;gap:6px}
.tr{display:inline-flex;align-items:center;gap:5px;padding:3px 10px 3px 5px;
  border:1px solid var(--line);border-radius:999px;background:#fdeef1;font-size:12px}
.tr img{width:20px;height:20px;display:block;border-radius:50%;background:#6b4a53;padding:2px}
.tr i{font-style:normal;color:var(--ink-3)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.sb{background:#fdeef1;border:1px solid var(--line);border-radius:11px;padding:8px 9px}
.sb .k{color:var(--ink-3);font-size:11px}
.sb .v{font-size:18px;font-weight:680;line-height:1.25;font-variant-numeric:tabular-nums}
.sb .d{font-size:11px;color:var(--ink-3)}
.sb .d.up{color:var(--good)}.sb .d.dn{color:var(--bad)}
.bar{height:3px;border-radius:2px;background:#f5d9df;margin-top:5px;overflow:hidden}
.bar span{display:block;height:100%;background:var(--accent)}
.sec{font-size:12px;color:var(--ink-2);font-weight:600;display:flex;align-items:center;gap:8px}
.sec::after{content:"";flex:1;height:1px;background:var(--line)}
.sec em{font-style:normal;color:var(--ink-3);font-weight:400}

.board{position:relative;background:var(--board);border:1px solid #f1d3da;
  border-radius:14px;overflow:hidden}
.board .hex,.board .unit{position:absolute}
.board .hex{clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);
  background:linear-gradient(160deg,var(--tile-hi) 0%,var(--tile) 46%,var(--tile-lo) 100%)}
.board .unit{clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);background:var(--c1)}
.board .unit img{position:absolute;inset:2px;width:calc(100% - 4px);height:calc(100% - 4px);
  clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);
  object-fit:cover;display:block;background:#f7dfe4}
.board .unit.c2{background:var(--c2)}.board .unit.c3{background:var(--c3)}
.board .unit.c4{background:var(--c4)}.board .unit.c5{background:var(--c5)}
.board .unit.main{background:#e8a33c}
.board .unit .shade{position:absolute;left:0;right:0;bottom:0;height:20px;
  background:linear-gradient(to top,rgba(40,20,26,.8),rgba(40,20,26,0))}
.board .unit .tag{position:absolute;left:0;right:0;bottom:5px;text-align:center;
  font-size:10px;line-height:1;color:#fff;text-shadow:0 1px 2px rgba(0,0,0,.9)}
.stars{position:absolute;left:0;right:0;top:2px;display:flex;justify-content:center;gap:1px;
  z-index:3;pointer-events:none}
.stars i{display:block;width:var(--s);height:var(--s);clip-path:polygon(
  50% 0,61% 35%,98% 35%,68% 57%,79% 91%,50% 70%,21% 91%,32% 57%,2% 35%,39% 35%)}
.stars i.on{background:#ffd24a}
.stars i.off{background:rgba(255,255,255,.45)}
.front{position:absolute;right:12px;top:8px;font-size:11px;color:var(--ink-3)}
.back{position:absolute;right:12px;bottom:8px;font-size:11px;color:var(--ink-3)}

.equips{display:flex;flex-direction:column;gap:7px}
.eq{display:flex;align-items:center;gap:9px;font-size:12px}
.eq .who{width:86px;flex:none;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.eq .its{display:flex;gap:5px}
.eq .its img{width:28px;height:28px;border-radius:7px;background:#f7dfe4;display:block}
.eq .none{color:var(--ink-3)}

.vars{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.var{border:1px solid var(--line);border-radius:12px;padding:9px;background:#fffcfd}
.var .vh{display:flex;justify-content:space-between;align-items:baseline;font-size:12px;margin-bottom:7px}
.var .vh b{font-size:13px}
.var .vh span{color:var(--ink-3);font-size:11px}
.var .vu{color:var(--ink-2);font-size:11px;margin-top:7px;line-height:1.5}

.keys{display:flex;gap:8px}
.key{flex:1;display:flex;align-items:center;gap:8px;border:1px solid var(--line);
  border-radius:11px;padding:6px 8px;background:#fffcfd}
.key img{width:34px;height:34px;border-radius:8px;display:block;background:#f7dfe4}
.key .kn{font-size:12px;font-weight:600}
.key .ks{font-size:11px;color:var(--ink-3)}
.augs{display:flex;gap:8px}
.aug{flex:1;display:flex;align-items:center;gap:7px;border:1px solid var(--line);
  border-radius:11px;padding:6px 8px;background:#fffcfd}
.aug img{width:28px;height:28px;border-radius:7px;display:block;background:#f7dfe4}
.aug .an{font-size:12px;line-height:1.3}
.aug .aa{font-size:11px;color:var(--ink-3)}

.tbl{background:var(--panel);border:1px solid var(--line);border-radius:18px;overflow:hidden;
  box-shadow:0 1px 0 #fff inset,0 10px 26px -18px rgba(190,110,130,.6)}
.row{display:grid;grid-template-columns:30px 44px 1fr 176px 78px 78px 78px 92px;
  align-items:center;gap:12px;padding:9px 16px;border-bottom:1px solid #f7e4e8}
.row:last-child{border-bottom:none}
.row.hd{background:#fdeef1;font-size:12px;color:var(--ink-2);font-weight:600;padding:10px 16px}
.row .rk{width:26px;height:26px;border-radius:8px;background:#f3c3cd;color:#6d3d49;
  display:grid;place-items:center;font-size:12px;font-weight:700}
.row .rk.t1{background:var(--accent);color:#fff}
.row .cf{width:40px;height:40px;border-radius:10px;overflow:hidden;border:2px solid var(--accent);
  background:#f7dfe4}
.row .cf img{width:100%;height:100%;object-fit:cover;display:block}
.row .nm{font-size:17px;font-weight:600;line-height:1.35}
.row .tg{font-size:11px;color:var(--ink-3);margin-top:1px}
.row .trs{display:flex;gap:4px;flex-wrap:wrap}
.row .trs img{width:22px;height:22px;display:block;border-radius:50%;background:#6b4a53;padding:2px}
.row .num{font-size:17px;font-weight:650;font-variant-numeric:tabular-nums;text-align:right}
.row .num small{display:block;font-size:10px;color:var(--ink-3);font-weight:400}
.row .num.em{color:var(--accent)}
.row .num.fo{color:#5b8fb8}
.row .num.fo.none{color:var(--ink-3);font-weight:400}
"""

HEX_W, HEX_H, HEX_GAP = 46, 53, 3


def board_html(cells, w=HEX_W, h=HEX_H, gap=HEX_GAP, main=None, labels=True, pad=16):
    pitch_y = h * 0.75 + gap
    inner_h = pitch_y * (ROWS - 1) + h
    html = '<div class="board" style="height:%dpx">' % (inner_h + pad * 2)
    if labels:
        html += '<span class="front">敌方 ▲</span><span class="back">我方 ▼</span>'
    for r in range(ROWS):
        for c in range(COLS):
            x = c * (w + gap) + ((w + gap) / 2 if r % 2 else 0) + pad
            html += ('<div class="hex" style="left:%dpx;top:%dpx;width:%dpx;height:%dpx"></div>'
                     % (x, r * pitch_y + pad, w, h))
    for u in cells:
        x = u["col"] * (w + gap) + ((w + gap) / 2 if u["row"] % 2 else 0) + pad
        cls = "unit c%d" % u["cost"] + (" main" if main and u["name"] == main else "")
        tag = ('<span class="shade"></span><span class="tag">%s</span>' % u["name"]) if labels else ""
        star = star_html(u.get("star"), 8 if w >= 40 else 5)
        html += ('<div class="%s" style="left:%dpx;top:%dpx;width:%dpx;height:%dpx">'
                 '<img src="%s" alt="">%s%s</div>'
                 % (cls, x, u["row"] * pitch_y + pad, w, h, u["img"], tag, star))
    return html + "</div>"


def chips(traits):
    out = ['<div class="traits">']
    for t in traits:
        icon = '<img src="%s" alt="">' % t["img"] if t.get("img") else ""
        out.append('<span class="tr">%s%s<i>%d</i></span>' % (icon, t["name"], t["num"]))
    return "".join(out) + "</div>"


def eq_row(who, items):
    if not items:
        return '<div class="eq"><span class="who">%s</span><span class="none">数据源无装备统计</span></div>' % who
    icons = "".join('<img src="%s" alt="%s" title="%s">' % (x["img"], x["name"], x["name"])
                    if x.get("img") else '<span class="none">%s</span>' % x["name"]
                    for x in items)
    return '<div class="eq"><span class="who">%s</span><span class="its">%s</span></div>' % (who, icons)


def detail_card(c, idx):
    roster_html = "".join(
        '<div class="u%s"><span class="im"><img src="%s" alt="%s"></span>'
        '<div class="nm">%s</div></div>'
        % (" main" if u["name"] == c["carry"] else "", u["img"], u["name"], u["name"])
        for u in c["board"])
    dcls = "up" if c["delta"] < 0 else "dn"
    stats = (
        '<div class="stats">'
        '<div class="sb"><div class="k">平均名次</div><div class="v">%.2f</div>'
        '<div class="d %s">较均值 %s%.2f</div></div>'
        '<div class="sb"><div class="k">前四率</div><div class="v">%.1f%%</div>'
        '<div class="bar"><span style="width:%.1f%%"></span></div></div>'
        '<div class="sb"><div class="k">登顶率</div><div class="v">%.1f%%</div>'
        '<div class="d">评级 %s</div></div>'
        '<div class="sb"><div class="k">登场率</div><div class="v">%.1f%%</div>'
        '<div class="d">样本 %s 局</div></div>'
        '</div>'
    ) % (c["avg"], dcls, "+" if c["delta"] > 0 else "", c["delta"],
         c["top4"] * 100, min(100, c["top4"] * 100),
         c["win"] * 100, c["tier"] or "--",
         c["useRate"] * 100, f"{c['useNum']:,}")

    alternate_equips = []
    equips = '<div class="equips">'
    equips += eq_row("主C " + c["carry"], c["equipMain"])
    if c["assistName"]:
        alternate_equips.append(eq_row("副C " + c["assistName"], c["equipAssist"]))
    if c["secondName"]:
        alternate_equips.append(eq_row("副C2 " + c["secondName"], c["equipSecond"]))
    equips += "</div>"
    if c.get("equipFallback"):
        equips += ('<div style="font-size:12px;color:#b08d97;margin-top:6px;'
                   'padding-left:2px">* 装备为同棋子跨阵容统计（本阵容样本无装备数据）</div>')

    vars_html = ""
    if c["variants"]:
        items = []
        for v in c["variants"]:
            if v["level"] == c["finalLevel"]:
                tag = "成型"
            elif v["level"] < c["finalLevel"]:
                tag = "过渡"
            else:
                tag = "升人口"
            items.append(
                '<div class="var"><div class="vh"><b>%d 级 · %s</b>'
                '<span>均名 %.2f　前四 %.0f%%</span></div>%s'
                '<div class="vu">%s</div></div>'
                % (v["level"], tag, v["avg"], v["top4"] * 100,
                   board_html(v["board"], w=30, h=35, gap=2, labels=False, pad=10),
                   "、".join(v["units"]))
            )
        vars_html = ('<div class="sec">过渡与变阵 <em>按等级看阵容变化</em></div>'
                     '<div class="vars">%s</div>' % "".join(items))

    keys = ""
    if c["keys"]:
        ks = "".join(
            '<div class="key"><img src="%s" alt=""><div><div class="kn">%s</div>'
            '<div class="ks">%s</div></div></div>'
            % (k["img"], k["name"],
               "按费用推荐" if c.get("keysInferred")
               else "2星 %.0f%%　3星 %.0f%%" % (k["s2"] * 100, k["s3"] * 100))
            for k in c["keys"])
        keys = ('<div class="sec">关键棋子星级%s</div><div class="keys">%s</div>'
                % (' <em>官方无星级数据</em>' if c.get("keysInferred") else "", ks))

    augs = ""
    if c["augments"]:
        ags = "".join(
            '<div class="aug">%s<div><div class="an">%s</div>'
            '<div class="aa">均名 %.2f</div></div></div>'
            % ('<img src="%s" alt="">' % a["img"] if a.get("img") else "",
               a["name"], a["avg"]) for a in c["augments"])
        if c.get("augSource"):
            _note = " <em>%s</em>" % c["augSource"]
        elif c.get("augmentsInferred"):
            _note = " <em>跨阵容通用</em>"
        else:
            _note = ""
        augs = ('<div class="sec">推荐强化符文%s</div><div class="augs">%s</div>'
                % (_note, ags))

    extras = ('<div class="sec">副 C 装备</div><div class="equips">%s</div>'
              % "".join(alternate_equips)) if alternate_equips else ""
    return (
        '<article class="card">'
        '<div class="chead"><div class="tier %s">%s</div>'
        '<div class="ttl"><div class="nm">%s</div>'
        '<div class="mt">%s　·　成型 %d 级　·　第 %d 位</div></div>'
        '<div class="roster">%s</div></div>'
        '%s%s'
        '<div class="sec">成型站位 <em>%s</em></div>%s'
        '<div class="sec">核心装备</div>%s'
        '%s%s%s%s'
        '</article>'
    ) % (c["tier"], c["tier"] or "·", c["name"], c["tag"], c["finalLevel"], idx + 1,
         roster_html, chips(c["traits"]), stats,
         ("示意站位 · 按射程自动排布" if c.get("autoBoard")
          else c.get("boardSource", "腾讯数据站位")),
         board_html(c["board"], main=c["carry"]), equips, keys, vars_html, augs, extras)


def overview_table(comps, emph="avg", foreign=False):
    """一图流表格。foreign=True 时追加外服（tactics.tools Diamond+）对比列。"""
    cols = "32px 44px minmax(140px, 1fr) 90px 68px 72px 72px 80px"
    if foreign:
        cols += " 96px 96px"
    has_codex = foreign and any("codex" in c for c in comps)
    if has_codex:
        cols += " 98px"
    head = ('<div class="row hd" style="grid-template-columns:%s">'
            '<div></div><div></div><div>阵容</div><div>羁绊</div>'
            '<div style="text-align:right">平均名次</div><div style="text-align:right">前四率</div>'
            '<div style="text-align:right">登顶率</div><div style="text-align:right">样本数</div>'
            '%s</div>'
            % (cols,
               '<div style="text-align:right">外服均名</div>'
               '<div style="text-align:right">外服登顶</div>' +
               ('<div style="text-align:right">Codex 均名</div>' if has_codex else "") if foreign else ""))
    rows = []
    for i, c in enumerate(comps):
        trs = "".join('<img src="%s" alt="%s" title="%s %d">' % (t["img"], t["name"], t["name"], t["num"])
                      for t in c["traits"][:7] if t.get("img"))
        fo = ""
        if foreign:
            f = c.get("foreign")
            if f:
                fo = ('<div class="num fo">%.2f<small>%s 局</small></div>'
                      '<div class="num fo">%.1f%%<small>前四 %.0f%%</small></div>'
                      % (f["avg"], f"{f['useNum']:,}", f["win"] * 100, f["top4"] * 100))
            else:
                fo = ('<div class="num fo none">—</div>'
                      '<div class="num fo none">—<small>无匹配</small></div>')
            if "codex" in c:
                cx = c["codex"]
                fo += (f'<div class="num fo">{cx["avg"]:.2f}<small>{cx["samples"]:,} 样本</small></div>'
                       if cx else '<div class="num fo none">—</div>')
        rows.append(
            '<div class="row" style="grid-template-columns:%s"><div class="rk%s">%d</div>'
            '<div class="cf"><img src="%s" alt=""></div>'
            '<div><div class="nm">%s</div><div class="tg">主 C %s　·　%d 级成型　·　评级 %s</div></div>'
            '<div class="trs">%s</div>'
            '<div class="num%s">%.2f</div>'
            '<div class="num%s">%.1f%%%s</div>'
            '<div class="num%s">%.1f%%%s</div>'
            '<div class="num">%s<small>登场 %.1f%%</small></div>%s</div>'
            % (cols, " t1" if i == 0 else "", i + 1, c["carryImg"], c["name"], c["carry"],
               c["finalLevel"], c["tier"] or "--", trs,
               " em" if emph == "avg" else "", c["avg"],
               " em" if emph == "top4" else "", c["top4"] * 100,
               f'<small>下界 {c["_lb"]:.1%}</small>' if "_lb" in c and emph == "top4" else "",
               " em" if emph == "win" else "", c["win"] * 100,
               f'<small>下界 {c["_lb"]:.1%}</small>' if "_lb" in c and emph == "win" else "",
               f"{c['useNum']:,}", c["useRate"] * 100, fo)
        )
    return '<div class="tbl">%s%s</div>' % (head, "".join(rows))


def page(body, width):
    return ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<style>%s</style></head><body style='width:%dpx'>%s</body></html>"
            % (CSS, width, body))


def find_chrome():
    for c in CHROME:
        if Path(c).exists():
            return c
    raise RuntimeError("未找到 Chrome / Edge")


def shoot(html_path, png_path, width, height):
    extra = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-crashpad"] \
        if "/" == str(html_path)[0] or Path("/opt/chrome-linux/chrome").exists() else []
    with TemporaryDirectory(dir=png_path.parent, ignore_cleanup_errors=True) as profile:
        subprocess.run(
            [find_chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
             f"--user-data-dir={profile}", "--force-device-scale-factor=2",
             "--window-size=%d,%d" % (width, height), "--virtual-time-budget=15000",
             "--screenshot=%s" % png_path, html_path.as_uri()] + extra,
            capture_output=True, timeout=240, check=True)
    if not png_path.exists():
        raise RuntimeError("截图失败 %s" % png_path)


def trim(png_path):
    with Image.open(png_path) as source:
        im = source.convert("RGB")
    w, h = im.size
    # Pillow 按像素中心变换；此偏移精确抽取原图的 0、7、14… 列。
    sample = im.transform(((w + 6) // 7, h), Image.Transform.AFFINE,
                          (7, 0, -3, 0, 1, 0), Image.Resampling.NEAREST)
    bg = Image.new("RGB", sample.size, im.getpixel((2, 2)))
    red, green, blue = ImageChops.difference(sample, bg).split()
    delta = ImageChops.add(ImageChops.add(red, green), blue)
    bounds = delta.point(lambda v: 255 if v > 12 else 0).getbbox()
    if bounds and bounds[3] + 10 < h:
        im.crop((0, 0, w, bounds[3] + 10)).save(png_path)


def render_png(html, out, width, height):
    """每次独立截图，裁边成功后再替换目标图片。"""
    with TemporaryDirectory(dir=out.parent) as tmp:
        hp = Path(tmp) / "card.html"
        png = Path(tmp) / "card.png"
        hp.write_text(html, encoding="utf-8")
        shoot(hp, png, width, height)
        trim(png)
        png.replace(out)
    return out


def safe(s):
    for ch in '\\/:*?"<>| ':
        s = s.replace(ch, "_")
    return s[:36]


def render_overview(comps, png, title, sub, foot, emph="avg", width=1120,
                    foreign=False):
    """渲染一图流表格并截图。foreign=True 时带外服对比列（需更宽画布）。"""
    if foreign:
        width = 1320
    head = ('<div class="head"><h1>%s</h1><div class="sub">%s</div></div>' % (title, sub))
    body = '<div class="sheet">%s%s<div class="foot">%s</div></div>' % (
        head, overview_table(comps, emph, foreign), f"{foot} · 程序 {APP_VERSION}")
    return render_png(page(body, width), png, width, 7000)


def render_detail(c, idx, out, foot, width=840):
    """渲染单张详细阵容图并截图。"""
    body = '<div class="sheet">%s<div class="foot">%s</div></div>' % (
        detail_card(c, idx), f'{c.get("dataVersion", "数据版本未知")} · {foot} · 程序 {APP_VERSION}')
    return render_png(page(body, width), out, width, 2600)


def archive_old_cards():
    """重出前把上一次的旧卡挪到 cards/_legacy/，避免新旧文件混在一起发错图。"""
    import shutil, time
    bak = OUT / "_legacy"
    bak.mkdir(exist_ok=True)
    today = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    n = 0
    for p in OUT.glob("*.png"):
        if p.stat().st_mtime < today:
            shutil.move(str(p), str(bak / p.name))
            n += 1
    if n:
        print("旧卡归档:", n, "张 ->", bak)


def main():
    comps, raw = prepare()
    print("可用阵容:", len(comps))
    OUT.mkdir(parents=True, exist_ok=True)
    archive_old_cards()

    date = f'{raw.get("version") or "版本未知"} · {raw.get("date", "")}'
    foot = ("数据来源：腾讯官方云顶之弈主题站阵容榜（国服）· 样本日期 %s。"
            "站位、装备、过渡变阵均为官方统计推荐。" % date)

    render_overview(
        comps, BASE / "一图流_国服阵容榜.png",
        "云顶之弈 S19 阵容榜 · 一图流",
        '数据源 <b>腾讯官方云顶主题站</b>　·　样本日期 <b>%s</b>　·'
        '共 <b>%d</b> 套　·　按官方评分排序' % (date, len(comps)),
        foot)
    print("一图流: 一图流_国服阵容榜.png")

    for i, c in enumerate(comps):
        render_detail(c, i, OUT / ("%02d_%s.png" % (i + 1, safe(c["name"]))), foot)
    print("详细阵容图:", len(comps), "张 ->", OUT)


if __name__ == "__main__":
    main()
