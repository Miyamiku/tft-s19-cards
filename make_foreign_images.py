#!/usr/bin/env python3
"""渲染 tactics.tools 外服阵容详细图（69 套，4 档段位去重）。

外服数据无官方站位坐标，站位按射程自动排布（标注「示意站位」）。
输出到 cards_foreign/。
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import make_card_images as M
from versions import tactics_version

OUT = BASE / "cards_foreign"

RANK_NAMES = {0: "Master+", 1: "Diamond+", 2: "Emerald+", 3: "Platinum+"}


def load_tt():
    from fetch_multi_sources import load_tactics
    return load_tactics()


def short_name(name, carry):
    """外服 name 形如「主宰 / 真实伤害 / 护卫 / 心之钢 · 奇亚娜」，取前2个羁绊+主C。"""
    head = name.split("·")[0].strip()
    parts = [p.strip() for p in head.split("/") if p.strip()]
    return (" / ".join(parts[:2]) + " · " + carry) if parts else carry


def build_comps(off_comps=None, rank_keys=None):
    tt = load_tt()
    if off_comps is None:
        off_comps = M.prepare()[0] if (BASE / M.OFFICIAL_DETAIL).is_file() else []
    off_idx = [({str(k).casefold() for k in c["rosterIds"]}, c) for c in off_comps]

    def match_off(units):
        a = {str(k).casefold() for k in units}
        best = (0.0, None)
        for b, oc in off_idx:
            j = len(a & b) / max(1, len(a | b))
            if j > best[0]:
                best = (j, oc)
        return best[1] if best[0] >= 0.7 else None
    by_id, by_key, traits_map, eq_by_key, hex_by_key = M.build_maps()
    eq_by_name = {e.get("name"): e for e in M.load("equip.js")["data"] if e.get("name")}
    agg = {}
    for r0 in tt.get("ranks") or []:
        if r0.get("rank_key") != 1:
            continue
        for c0 in (r0.get("comps") or {}).get("comps") or []:
            for it0 in c0.get("items") or []:
                k0 = (it0.get("unit"), it0.get("item"))
                r0v = agg.setdefault(k0, {"n": 0, "top4": 0})
                r0v["n"] += int(it0.get("count") or 0)
                r0v["top4"] += int(it0.get("top4") or 0)
    agg_top = {}
    for (unit, item), v in agg.items():
        agg_top.setdefault(unit, []).append((item, v["n"]))
    for unit in agg_top:
        agg_top[unit].sort(key=lambda x: -x[1])

    seen = {}
    for r in tt.get("ranks") or []:
        rk = r.get("rank_key")
        if rank_keys is not None and rk not in rank_keys:
            continue
        rank_name = RANK_NAMES.get(rk, "")
        pool = (r.get("comps") or {}).get("comps") or []
        for c in pool:
            key = tuple(sorted(c.get("lineup") or []))
            prev = seen.get(key)
            if prev is None or int(c.get("count") or 0) > int(prev[0].get("count") or 0):
                seen[key] = (c, rank_name)
    comps = []
    for key, (c, rank_name) in seen.items():
        if True:
            up = c.get("unit_pool") or []
            if not up:
                continue
            pool = {u["id"]: u for u in up}
            lineup_ids = c.get("lineup") or []
            lineup_units = [pool[uid] for uid in lineup_ids if uid in pool]
            if not lineup_units:
                continue
            carry = (c.get("carries") or [{}])[0].get("name") or lineup_units[0]["name"]
            units = []
            for u in lineup_units:
                units.append({
                    "name": (by_key.get(u.get("id")) or {}).get("displayName")
                            or M.pending_name("棋子", u.get("id")),
                    "img": u.get("img") or (M.CHAMP + u.get("id", "")),
                    "cost": int(u.get("cost") or 1),
                    "range": int(u.get("range") or 1),
                    "star": 3 if int(u.get("star") or 0) >= 3 else 0,
                })
            official_names = {u["name"]: mapped["name"] for u, mapped in zip(lineup_units, units)}
            carry = official_names.get(carry, units[0]["name"])
            board = M.auto_layout(units, carry)
            # 装备按单位聚合
            items = c.get("items") or []
            by_unit = {}
            for it in items:
                by_unit.setdefault(official_names.get(it.get("unit")), []).append(it)
            def eq(name):
                lst = (by_unit.get(name) or [])[:3]
                out = []
                for x in lst:
                    e = eq_by_key.get(x.get("item_id")) or {}
                    out.append({"name": e.get("name") or M.pending_name("装备", x.get("item_id")),
                                "img": e.get("imagePath")})
                if out:
                    return out, False
                # 兜底：同棋子跨阵容统计
                for iname, _n in (agg_top.get(name) or [])[:3]:
                    e = eq_by_name.get(iname) or {}
                    if e.get("imagePath"):
                        out.append({"name": iname, "img": e["imagePath"]})
                return out, bool(out)
            eq_map = {}
            fallback = False
            for u in lineup_units:
                name = official_names[u["name"]]
                lst, fb = eq(name)
                eq_map[name] = lst
                fallback = fallback or fb
            # traits chips（带 count）
            carries = c.get("carries") or []
            assist_name = official_names.get(carries[1].get("name")) if len(carries) > 1 else None
            # 羁绊人数按实际阵容统计（不用样本 count）
            name_trait = {}
            for tv in traits_map.values():
                if tv.get("name"):
                    name_trait.setdefault(tv["name"], tv)
            cnt = {}
            for u in lineup_units:
                ch = by_key.get(u.get("id")) or {}
                for nm in (ch.get("races") or "").split(",") + (ch.get("jobs") or "").split(","):
                    nm = nm.strip()
                    if nm:
                        cnt[nm] = cnt.get(nm, 0) + 1
            traits = [{"name": nm, "num": n,
                       "img": (name_trait.get(nm) or {}).get("imagePath")}
                      for nm, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
            # 副C 若为召唤物/无装备数据，换成下一个可装备的高费棋子
            if assist_name and not eq_map.get(assist_name):
                for u2 in sorted(lineup_units, key=lambda x: -int(x.get("cost") or 1)):
                    if u2["name"] != carry and eq_map.get(u2["name"]):
                        assist_name = u2["name"]
                        break
            # 国服同阵容补全：海克斯 / 装备用国服官方数据
            oc = match_off(lineup_ids)
            off_augs, aug_src = [], None
            if oc:
                if oc.get("augments") and not oc.get("augmentsInferred"):
                    off_augs = oc["augments"]
                    aug_src = "国服同阵容"
                if oc.get("carry") == carry and oc.get("equipMain"):
                    eq_map[carry] = oc["equipMain"]
                if assist_name and oc.get("assistName") == assist_name and oc.get("equipAssist"):
                    eq_map[assist_name] = oc["equipAssist"]

            comps.append({
                "name": ((" / ".join(t["name"] for t in traits[:2]) + " · " + carry)
                         if traits else carry),
                "nameForeign": c.get("name") or carry,
                "dataVersion": "外服 tactics.tools " + tactics_version(tt) +
                               (" · 国服参考 " + oc["dataVersion"] if oc else ""),
                "carry": carry,
                "carryImg": next((u["img"] for u in units if u["name"] == carry), units[0]["img"]),
                "tag": rank_name,
                "tier": "",
                "finalLevel": len(units),
                "avg": float(c.get("avg_place") or 0),
                "delta": 0.0,
                "useNum": int(c.get("count") or 0),
                "useRate": float(c.get("play_rate") or 0),
                "top4": float(c.get("top4_rate") or 0),
                "win": float(c.get("win_rate") or 0),
                "traits": traits,
                "board": board,
                "autoBoard": True,
                "variants": [],
                "equipMain": eq_map.get(carry, []),
                "equipAssist": eq_map.get(assist_name, []) if assist_name else [],
                "equipSecond": [],
                "equipFallback": fallback,
                "assistName": assist_name,
                "secondName": None,
                "keys": [{"name": u["name"], "img": u["img"],
                          "s2": 1.0 if u["star"] else 0.0,
                          "s3": 1.0 if u["star"] >= 3 else 0.0,
                          "avg": 0.0} for u in lineup_units[:4]],
                "augments": off_augs,
                "augSource": aug_src,
            })
    return comps


def main():
    OUT.mkdir(exist_ok=True)
    comps = build_comps()
    print(f"外服阵容（去重后）: {len(comps)} 套")
    foot = "数据来源：tactics.tools（外服，Master+~Platinum+ 四档去重）。站位为按射程自动排布的示意站位，仅供参考。"
    ok = 0
    for i, c in enumerate(comps):
        try:
            out = OUT / ("F%02d_%s.png" % (i + 1, M.safe(c["name"])))
            M.render_detail(c, i, out, foot)
            ok += 1
            print(f"[{i+1}/{len(comps)}] {out.name}")
        except Exception as e:
            print(f"[{i+1}] 失败 {c['name']}: {e}")
    print(f"完成 {ok}/{len(comps)}")


if __name__ == "__main__":
    main()
