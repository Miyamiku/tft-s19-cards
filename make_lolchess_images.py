#!/usr/bin/env python3
"""渲染 lolchess.gg 阵容详细图（41 套，含站位/装备/星级）。

站位坐标直接来自 lolchess.gg slots（row 0=最前排，row<0 为备战席）。
输出到 cards_lolchess/。
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import make_card_images as M
from versions import guide_version

OUT = BASE / "cards_lolchess"
OUT.mkdir(exist_ok=True)


def load_lc():
    return json.load(open(BASE / "sources" / "lolchess_gg.json", encoding="utf-8"))


def eq_lookup(eq_by_key):
    by_name = {}
    for k, v in eq_by_key.items():
        n = v.get("name")
        if n and v.get("imagePath"):
            by_name[n] = {"name": n, "img": v["imagePath"]}
    return by_name


def calc_traits(unit_ids, by_id, by_key, traits_map):
    """按 chess.js 的 raceIds/jobIds 统计羁绊数量。"""
    counts = {}
    for uid in unit_ids:
        ch = by_id.get(uid) or by_key.get(uid)
        if not ch:
            continue
        rj = str(ch.get("raceIds") or "") + "," + str(ch.get("jobIds") or "")
        for k in rj.split(","):
            k = k.strip()
            if k:
                counts[k] = counts.get(k, 0) + 1
    out = []
    for tid, num in counts.items():
        tr = traits_map.get(tid) or {}
        if tr.get("name") and (num >= 2 or "Collab" in tid):
            out.append({"name": tr["name"], "num": num, "img": tr.get("imagePath")})
    out.sort(key=lambda x: -x["num"])
    return out[:8]


def build_comps():
    lc = load_lc()
    by_id, by_key, traits_map, eq_by_key, hex_by_key = M.build_maps()
    eq_by_name = eq_lookup(eq_by_key)
    comps = []
    for dk in lc.get("decks") or []:
        slots = dk.get("slots") or []
        cells = []
        carries = []
        for s in slots:
            uid = s.get("unit_id")
            row, col = s.get("row"), s.get("col")
            if not uid or row is None or col is None or int(row) < 0:
                continue  # 跳过克隆体 / 备战席
            ch = by_id.get(uid) or by_key.get(uid)
            if not ch:
                continue
            u = M.unit(ch)
            u["row"] = int(row)
            u["col"] = int(col)
            u["star"] = 3 if int(s.get("star") or 0) >= 3 else 0  # 只标三星
            u["_items"] = [eq_by_name[n] for n in (s.get("items") or []) if n in eq_by_name]
            cells.append(u)
            if u["_items"]:
                carries.append(u)
        if not cells:
            continue
        # 主C：带装备最多、同数时取费最高；含娑娜（合奏）时娑娜优先
        carries.sort(key=lambda u: (-len(u["_items"]), -u["cost"]))
        sona = next((u for u in cells if u["name"] == "娑娜"), None)
        carry = sona["name"] if sona else (carries[0]["name"] if carries else cells[0]["name"])
        # 名字：中文名 + 主C（deck name 是韩文，改用「羁绊 · 主C」）
        traits = calc_traits(dk.get("unit_ids") or [], by_id, by_key, traits_map)
        head = " / ".join(t["name"] for t in traits[:2])
        name = (head + " · " + carry) if head else carry
        carry_img = next((u["img"] for u in cells if u["name"] == carry), cells[0]["img"])
        # 其余带装备棋子做副C（排除主C）
        assist = [u for u in carries[1:2] if u["name"] != carry]
        # 装备映射
        for u in cells:
            u["items"] = u.pop("_items", [])
        comps.append({
            "name": name,
            "dataVersion": "外服 LoLCHESS " + guide_version(lc.get("version")),
            "carry": carry,
            "carryImg": carry_img,
            "tag": "lolchess",
            "tier": dk.get("tier") or "",
            "finalLevel": len(cells),
            "avg": 0.0,
            "delta": 0.0,
            "useNum": 0,
            "useRate": 0.0,
            "top4": 0.0,
            "win": 0.0,
            "traits": traits,
            "board": cells,
            "autoBoard": False,
            "boardSource": "LoLCHESS 攻略站位",
            "variants": [],
            "equipMain": next((u["items"] for u in cells if u["name"] == carry), []),
            "equipAssist": assist[0]["items"] if assist else [],
            "equipSecond": [],
            "assistName": assist[0]["name"] if assist else None,
            "secondName": None,
            "keys": [{"name": u["name"], "img": u["img"],
                      "s2": 1.0 if u["star"] >= 2 else 0.0,
                      "s3": 1.0 if u["star"] >= 3 else 0.0,
                      "avg": 0.0} for u in cells[:4]],
            "augments": [],
        })
    return comps


def main():
    comps = build_comps()
    print(f"lolchess 阵容: {len(comps)} 套")
    foot = "数据来源：lolchess.gg（外服）。站位为 lolchess 官方站位，星级/装备为其统计推荐。"
    ok = 0
    for i, c in enumerate(comps):
        try:
            out = OUT / ("L%02d_%s.png" % (i + 1, M.safe(c["name"])))
            M.render_detail(c, i, out, foot)
            ok += 1
            print(f"[{i+1}/{len(comps)}] {out.name}")
        except Exception as e:
            print(f"[{i+1}] 失败 {c['name']}: {e}")
    print(f"完成 {ok}/{len(comps)}")


if __name__ == "__main__":
    main()
