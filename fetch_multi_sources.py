#!/usr/bin/env python3
"""多源抓取云顶之弈 S19 数据（全部已验证可直接访问，无需 API key）。

数据源：
  A. tactics.tools 官方 API
     - api.tft.tools/team-compositions/{rank}/{patch}   阵容榜（4 个段位档）
     - d3.tft.tools/stats2/general/{queue}/{patch}/{rank}  棋子/羁绊/装备统计
  B. lolchess.gg /meta        SSR 内嵌 JSON：阵容 tier、站位、装备、强化符文
  C. Riot Data Dragon         官方静态数据：棋子/装备/羁绊/强化符文（英文）
  D. 腾讯官方主题站扩展维度
     - tft_hero_rank / tft_equip_rank / tft_trait_rank
     - tft_two_equip_rank / tft_three_equip_rank / tft_match_overview
     - tft_lineup_group_list(time_type=v)  整个版本周期的阵容榜

输出：sources/*.json 与 sources/index.json
运行：python fetch_multi_sources.py
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from tempfile import NamedTemporaryFile
from datetime import date, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT = BASE / "sources"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
QQ_API = "https://mlol.qt.qq.com/go/exploit/proxy"
QQ_HEADERS = {"Content-Type": "application/json", "Referer": "https://lol.qq.com/tft/", "User-Agent": UA}

RANKS = [(0, "Master+"), (1, "Diamond+"), (2, "Emerald+"), (3, "Platinum+")]


# ---------------------------------------------------------------- HTTP


def http(url: str, timeout: int = 60, retries: int = 3) -> str:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:  # CDN 偶发 403/5xx，重试
            last = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"请求失败: {url} ({last})")


def get_json(url: str, timeout: int = 60):
    return json.loads(http(url, timeout))


def post_json(payload: dict, timeout: int = 60):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(QQ_API, data=body, headers=QQ_HEADERS, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def qq(alias: str, params: dict):
    resp = post_json(
        {"req_alias": alias, "is_return_source": 0, "version_id": "v1", "req_params": params}
    )
    return resp.get("data")


def next_data(page: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not m:
        raise RuntimeError("未找到 __NEXT_DATA__")
    return json.loads(m.group(1))["props"]["pageProps"]


# ---------------------------------------------------------------- 名称映射


class Maps:
    """把各站点的英文 ID 统一映射成国服中文名。"""

    def __init__(self) -> None:
        chess = json.loads((BASE / "chess.js").read_text(encoding="utf-8"))["data"]
        race = json.loads((BASE / "race.js").read_text(encoding="utf-8"))["data"]
        job = json.loads((BASE / "job.js").read_text(encoding="utf-8"))["data"]
        equip = json.loads((BASE / "equip.js").read_text(encoding="utf-8"))["data"]

        self.unit_by_key = {x["hero_EN_name"]: x for x in chess if x.get("hero_EN_name")}
        self.unit_by_key_lower = {k.lower(): v for k, v in self.unit_by_key.items()}
        self.unit_by_id = {str(x["TFTID"]): x for x in chess if x.get("TFTID")}
        self.trait_by_key = {x["characterid"]: x for x in race + job if x.get("characterid")}
        self.trait_by_id = {
            str(x.get("TFTID") or x.get("raceId") or x.get("jobId")): x for x in race + job
        }
        self.item_by_key = {x["englishName"]: x for x in equip if x.get("englishName")}

    def _unit(self, key: str):
        return (
            self.unit_by_key.get(key)
            or self.unit_by_key_lower.get(str(key).lower())
            or self.unit_by_id.get(str(key))
        )

    def unit_name(self, key: str) -> str:
        u = self._unit(key)
        return (u or {}).get("displayName") or "棋子名称待核实"

    def unit_info(self, key: str) -> dict:
        u = self._unit(key) or {}
        return {
            "id": key,
            "name": self.unit_name(key),
            "cost": int(u.get("price") or 0) or None,
            "range": int(u.get("attackRange") or 0) or None,
            "img": u.get("imagePath") or (
                f"https://game.gtimg.cn/images/lol/act/img/tft/champions/{u['name']}" if u.get("name") else None
            ),
        }

    def trait_name(self, key: str) -> str:
        t = self.trait_by_key.get(key) or self.trait_by_id.get(str(key)) or {}
        return t.get("name") or "羁绊名称待核实"

    def item_name(self, key: str) -> str:
        it = self.item_by_key.get(key) or {}
        return it.get("name") or "装备名称待核实"

    def item_img(self, key: str):
        return (self.item_by_key.get(key) or {}).get("imagePath")


# ---------------------------------------------------------------- A. tactics.tools


def tt_patch() -> tuple[int, int | None]:
    """返回 (当前补丁号, 上一补丁号)。"""
    pp = next_data(http("https://tactics.tools/trends"))
    curr = pp["currPatch"]
    prev = pp.get("prevPatch")
    cur_key = curr["_0"] if isinstance(curr, dict) else curr
    prev_key = (prev["_0"] if isinstance(prev, dict) else prev) if prev else None
    return int(cur_key), (int(prev_key) if prev_key else None)


def tt_patch_labels(patch):
    """在同一份页面中核对接口 ID 和显示补丁；缺少证据时只存 ID。"""
    try:
        page = http("https://tactics.tools/team-compositions/all", timeout=20, retries=2)
        key = next_data(page)["aperture"]["patch"]
        key = key["_0"] if isinstance(key, dict) else key
        label = re.search(r"\bPatch\s+(\d+\.\d+[a-z]?)\b", page)
        if str(key) == str(patch) and label:
            return {str(key): label[1]}
    except (RuntimeError, TypeError, KeyError, ValueError) as exc:
        print(f"tactics.tools 显示版本暂不可用：{exc}")
    return {}


def tt_comps(maps: Maps, patch: int, rank: int) -> dict:
    data = get_json(f"https://api.tft.tools/team-compositions/{rank}/{patch}")
    total = data.get("count") or 0
    comps = []
    for group in data.get("groups") or []:
        f = group["full"]
        count = int(f.get("count") or 0)
        if count <= 0:
            continue

        units = {}
        for uid, star, cnt, place in f.get("units") or []:
            cur = units.get(uid)
            if cur is None or cnt > cur["count"]:
                units[uid] = {"star": star, "count": cnt, "place": round(float(place), 3)}
        unit_list = []
        for uid, v in sorted(units.items(), key=lambda kv: -kv[1]["count"]):
            info = maps.unit_info(uid)
            info.update(star=v["star"], count=v["count"], avg_place=v["place"])
            unit_list.append(info)

        traits = []
        for tid, level, cnt, place in f.get("traits") or []:
            traits.append(
                {
                    "id": tid,
                    "name": maps.trait_name(tid),
                    "level": level,
                    "count": cnt,
                    "avg_place": round(float(place), 3),
                }
            )
        traits.sort(key=lambda t: (-t["count"], t["avg_place"]))

        carries = [
            {"id": uid, "name": maps.unit_name(uid), "score": round(float(score), 2)}
            for uid, score in (f.get("carryUnits") or [])[:5]
        ]

        variants = []
        for v in sorted(f.get("comps") or [], key=lambda c: -c.get("count", 0))[:5]:
            variants.append(
                {
                    "units": [maps.unit_name(u) for u in v.get("units") or []],
                    "unit_ids": v.get("units") or [],
                    "count": v.get("count"),
                    "avg_place": round(float(v.get("place") or 0), 3),
                    "top4": v.get("top4"),
                    "win": v.get("win"),
                }
            )

        items = []
        for it in sorted(f.get("unitItems") or [], key=lambda x: -x.get("count", 0))[:12]:
            items.append(
                {
                    "unit": maps.unit_name(it.get("unitId")),
                    "item": maps.item_name(it.get("itemId")),
                    "item_id": it.get("itemId"),
                    "count": it.get("count"),
                    "avg_place": round(float(it.get("place") or 0), 3),
                    "top4": it.get("top4"),
                    "win": it.get("won"),
                }
            )

        win_cons = []
        for wc in (f.get("winCons") or [])[:6]:
            if len(wc) >= 4:
                win_cons.append(
                    {
                        "units": [maps.unit_name(u.split("-")[0]) for u in wc[0]],
                        "count": wc[2],
                        "avg_place": round(float(wc[3]), 3),
                    }
                )

        comps.append(
            {
                "name": " / ".join(t["name"] for t in traits[:4]) + (" · " + carries[0]["name"] if carries else ""),
                "lineup": variants[0]["unit_ids"] if variants else [],
                "lineup_names": variants[0]["units"] if variants else [],
                "unit_pool": unit_list,
                "traits": traits[:8],
                "carries": carries,
                "count": count,
                "play_rate": round(count / total, 4) if total else None,
                "avg_place": round(float(f.get("place") or 0), 3),
                "top4_rate": round((f.get("top4") or 0) / count, 4),
                "win_rate": round((f.get("win") or 0) / count, 4),
                "lp_delta": round(float(f.get("lpDelta") or 0), 2),
                "variants": variants,
                "items": items,
                "win_cons": win_cons,
                "date_stats": [
                    {"date": d[0], "play_rate": round(float(d[1]), 4), "avg_place": round(float(d[2]), 3)}
                    for d in (f.get("dateStats") or [])[:7]
                ],
                "code": f.get("code"),
            }
        )

    comps.sort(key=lambda c: c["avg_place"])
    # 样本过小的阵容单独归档，避免小样本霸榜
    min_count = max(30, int(total * 0.002))
    main = [c for c in comps if c["count"] >= min_count]
    niche = [c for c in comps if c["count"] < min_count]
    return {
        "patch": patch,
        "rank_key": rank,
        "total_games": total,
        "min_count": min_count,
        "comps": main,
        "low_sample_comps": niche,
    }


def tt_stats(maps: Maps, patch: int, rank: int) -> dict:
    d = get_json(f"https://d3.tft.tools/stats2/general/1100/{patch}/{rank}")
    units = [
        {
            **maps.unit_info(uid),
            "count": v.get("count"),
            "avg_place": v.get("place"),
            "top4_rate": round((v.get("top4") or 0) / 100, 4),
            "win_rate": round((v.get("won") or 0) / 100, 4),
            "top_items": [maps.item_name(i) for i in v.get("topItems") or []],
            "star3_count": v.get("starCount"),
            "star3_avg_place": v.get("starPlace"),
        }
        for uid, v in (d.get("units") or {}).items()
    ]
    units.sort(key=lambda u: -(u["count"] or 0))
    traits = [
        {
            "id": tid,
            "name": maps.trait_name(tid.split("__")[0]),
            "level": int(tid.split("__")[1]) if "__" in tid else None,
            "count": v.get("count"),
            "avg_place": v.get("place"),
            "top4_rate": round((v.get("top4") or 0) / 100, 4),
            "win_rate": round((v.get("won") or 0) / 100, 4),
        }
        for tid, v in (d.get("traits") or {}).items()
    ]
    traits.sort(key=lambda t: -(t["count"] or 0))
    items = []
    for v in d.get("items") or []:
        iid = v.get("itemId")
        items.append(
            {
                "id": iid,
                "name": maps.item_name(iid),
                "img": maps.item_img(iid),
                "count": v.get("count"),
                "avg_place": v.get("place"),
                "top4_rate": round((v.get("top4") or 0) / 100, 4),
                "win_rate": round((v.get("won") or 0) / 100, 4),
            }
        )
    items.sort(key=lambda i: -(i["count"] or 0))
    return {
        "patch": patch,
        "rank_key": rank,
        "total_entries": d.get("totalEntries"),
        "last_updated": d.get("lastUpdated"),
        "units": units,
        "traits": traits,
        "items": items,
    }


# ---------------------------------------------------------------- B. lolchess.gg

def localize_decks(data, maps):
    """按国服图鉴重建展示字段，兼容以前保存的韩服攻略快照。"""
    known_items = {item["name"] for item in maps.item_by_key.values()}
    for deck in data["decks"]:
        board = [s for s in deck["slots"] if int(s["row"]) >= 0]
        for slot in deck["slots"]:
            slot["unit"] = maps.unit_name(slot.get("unit_id"))
            slot["items"] = [n if n in known_items else maps.item_name(n) for n in slot["items"]]
        deck["units"] = [s["unit"] for s in board]
        deck["unit_ids"] = [s["unit_id"] for s in board if s.get("unit_id")]
        equipped = sorted((s for s in board if s["items"] and maps._unit(s.get("unit_id"))),
                          key=lambda s: (-len(s["items"]), -(s.get("cost") or 0)))
        names = list(dict.fromkeys(s["unit"] for s in equipped or board))
        deck["name"] = " / ".join(names[:2]) or "外服阵容"
    version = re.search(r"v?\d+\.\d+[a-z]?", data.get("version") or "")
    data["version"] = version[0] if version else "版本待核实"
    return data


def load_lolchess():
    return localize_decks(json.loads((OUT / "lolchess_gg.json").read_text(encoding="utf-8")), Maps())


def refresh_lolchess_augments():
    url = "https://lolchess.gg/augments/set19?hl=en"
    queries = next_data(http(url))["dehydratedState"]["queries"]
    data = next(q["state"]["data"] for q in queries if q["queryKey"][0] == "augmentRefs")
    if data["season"] != "set19" or not data["augments"]:
        raise ValueError("强化符文映射缺少 S19 数据")
    ids = {}
    for row in data["augments"]:
        if key := row.get("ingameKey"):
            if ids.setdefault(row["key"], key) != key:
                raise ValueError("同一个站点符文键出现不同游戏 ID")
    if not ids:
        raise ValueError("强化符文表没有可用的游戏 ID")
    path = OUT / "lolchess_augment_ids.json"
    with NamedTemporaryFile(dir=OUT, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps({"source": url, "season": "set19", "ids": ids}, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_tactics():
    """旧快照可能在展示字段中保留了外文键，读取时重新核对图鉴。"""
    tt = json.loads((OUT / "tactics_tools.json").read_text(encoding="utf-8"))
    maps = Maps()
    units = {u["displayName"] for u in maps.unit_by_key.values()}
    def unit_name(value):
        return value if value in units else maps.unit_name(value)

    def localize(pool):
        for c in pool.get("comps", []) + pool.get("low_sample_comps", []):
            for u in c["carries"] + c["unit_pool"]:
                u["name"] = maps.unit_name(u["id"])
            for t in c["traits"]:
                t["name"] = maps.trait_name(t["id"])
            c["name"] = " / ".join(t["name"] for t in c["traits"][:4])
            if c["carries"]:
                c["name"] += " · " + c["carries"][0]["name"]
            for item in c["items"]:
                item["item"] = maps.item_name(item["item_id"])
                item["unit"] = unit_name(item["unit"])
            c["lineup_names"] = [maps.unit_name(v) for v in c["lineup"]]
            for option in c.get("win_cons", []):
                option["units"] = [unit_name(v) for v in option["units"]]

    for rank in tt["ranks"]:
        localize(rank["comps"])
        stats = rank["stats"]
        equipment = {x["name"] for x in maps.item_by_key.values()}
        for u in stats["units"]:
            u["name"] = maps.unit_name(u["id"])
            u["top_items"] = [v if v in equipment else maps.item_name(v) for v in u["top_items"]]
        for t in stats["traits"]:
            t["name"] = maps.trait_name(t["id"].split("__")[0])
    if tt.get("prev_patch_diamond"):
        localize(tt["prev_patch_diamond"])
    return tt


def lolchess(maps: Maps) -> dict:
    pp = next_data(http("https://lolchess.gg/meta"))
    qs = pp["dehydratedState"]["queries"]
    by_key = {q["queryKey"][0]: q["state"]["data"] for q in qs}
    champs = {c["key"]: c for c in by_key["championRefs"]["champions"]}
    items = {i["key"]: i for i in by_key["itemRefs"]["items"]}
    traits = {t["key"]: t for t in by_key["traitsRefs"]["traits"]}
    guide = by_key["getGuideDecks"]
    version = (guide.get("guides") or [{}])[0].get("name")

    decks = []
    for d in guide.get("guideDecks") or []:
        slots = []
        for s in d["data"].get("slots") or []:
            c = champs.get(s["champion"]) or {}
            idx = int(s["index"])
            slots.append(
                {
                    "unit": maps.unit_name(c.get("ingameKey") or s["champion"]),
                    "unit_id": c.get("ingameKey"),
                    "cost": (c.get("cost") or [None])[0],
                    "star": s.get("star"),
                    "row": (idx - 1) // 7,
                    "col": (idx - 1) % 7,
                    "items": [maps.item_name((items.get(i) or {}).get("ingameKey")) for i in s.get("items") or []],
                }
            )
        decks.append(
            {
                "name": " / ".join(dict.fromkeys(s["unit"] for s in slots if s["row"] >= 0 and s["items"])) or "外服阵容",
                "tier": d.get("tier"),
                "tag": d.get("tag"),
                "cost": d.get("cost"),
                "units": [s["unit"] for s in slots],
                "unit_ids": [s["unit_id"] for s in slots if s["unit_id"]],
                "slots": slots,
                "augments": [a for a in d["data"].get("augments") or []],
                "season": d.get("season"),
            }
        )
    order = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4, None: 9}
    decks.sort(key=lambda d: (order.get(d["tier"], 9), -(d["cost"] or 0)))
    return {
        "source": "lolchess.gg/meta",
        "version": version,
        "note": "站位 index 按 4x7 棋盘换算：row=(index-1)//7, col=(index-1)%7，第 0 行为最前排",
        "decks": decks,
        "refs": {
            "champions": len(champs),
            "items": len(items),
            "traits": len(traits),
        },
    }


# ---------------------------------------------------------------- C. Data Dragon


def ddragon() -> dict:
    versions = get_json("https://ddragon.leagueoflegends.com/api/versions.json")
    ver = versions[0]
    base = f"https://ddragon.leagueoflegends.com/cdn/{ver}/data/en_US"
    out = {"source": "Riot Data Dragon", "version": ver, "cdn": f"https://ddragon.leagueoflegends.com/cdn/{ver}/img/tft"}
    # 强化符文：缓存中英文完整对照，供图片生成时把外服英文名映射到国服官方中文名
    for lang, fname in [("en_US", "ddragon_augments_en.json"), ("zh_CN", "ddragon_augments_zh.json")]:
        try:
            raw = get_json(f"https://ddragon.leagueoflegends.com/cdn/{ver}/data/{lang}/tft-augments.json")
            (BASE / "sources" / fname).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            print(f"    跳过 tft-augments {lang}: {exc}")
        time.sleep(1.0)
    for name, key in [("champion", "champions"), ("item", "items"), ("trait", "traits"), ("augment", "augments")]:
        try:
            data = get_json(f"{base}/tft-{name}.json")
        except Exception as exc:  # CDN 偶发限流，缺失就跳过
            print(f"    跳过 tft-{name}: {exc}")
            out[key] = []
            continue
        time.sleep(1.0)
        rows = []
        for iid, v in data["data"].items():
            row = {"id": iid, "name": v.get("name")}
            if name == "champion":
                row["cost"] = v.get("cost")
                row["tier"] = v.get("tier")
            if name == "augment":
                row["description"] = v.get("description")
            if v.get("image"):
                row["icon"] = v["image"].get("full")
            rows.append(row)
        rows.sort(key=lambda r: (r.get("cost") or 0, r["name"] or ""))
        out[key] = rows
    return out


# ---------------------------------------------------------------- D. 腾讯官方扩展


def qq_version() -> tuple[str, str]:
    data = qq("tft_recent_versions", {"env": "0"}) or {}
    lst = data.get("list") or []
    if not lst:
        raise RuntimeError("tft_recent_versions 无数据")
    ver = lst[0]["version_id"]
    end = lst[0].get("end_time") or ""
    day = f"{end[:4]}-{end[4:6]}-{end[6:8]}" if len(end) >= 8 else date.today().isoformat()
    return ver, day


def qq_rank(alias: str, ver: str, day: str, limit: int = 100) -> list:
    base = {
        "version": ver,
        "stime": day,
        "etime": day,
        "tier": "",
        "level": "",
        "emblemCount": "",
        "artifactCount": "",
        "radiantCount": "",
        "threeStarCount": "",
        "filterOptions": "",
        "queueId": '["1100"]',
        "minSampleSize": "1",
        "limit": str(limit),
    }
    data = qq(alias, base)
    return data if isinstance(data, list) else []


def qq_group_list(maps: Maps, tier_part: str, tier_name: str) -> dict:
    data = qq(
        "tft_lineup_group_list",
        {"queue_id": "1100", "tier_part": tier_part, "time_type": "d"},
    ) or {}
    comps = []
    for group in data.get("main_traits_data") or []:
        traits = [
            {"trait_id": t.get("trait_id"), "name": maps.trait_name(t.get("trait_id")), "units": t.get("chess_num")}
            for t in group.get("main_trait_list") or []
        ]
        info = group.get("info") or {}
        main_c = info.get("main_c_chess_id")
        for e in info.get("list") or []:
            ids = e.get("lineup") or []
            comps.append(
                {
                    "rank": int(e.get("lineup_rank") or 0),
                    "name": " / ".join(t["name"] for t in traits) + " · " + maps.unit_name(main_c),
                    "main_traits": traits,
                    "main_carry": maps.unit_name(main_c),
                    "main_carry_id": main_c,
                    "lineup": [maps.unit_name(c) for c in ids],
                    "lineup_ids": ids,
                    "core_chess": [maps.unit_name(c) for c in e.get("core_chess") or []],
                    "main_carry_items": [maps.item_name(x) for x in e.get("main_c_chess_equip") or []],
                    "assist_carry_items": [maps.item_name(x) for x in e.get("main_assist_chess_equip") or []],
                    "avg_rank": float(e.get("avg_rank") or 0),
                    "use_num": int(e.get("use_num") or 0),
                    "use_rate": float(e.get("use_rate") or 0),
                    "top4_rate": float(e.get("top_4_rate") or 0),
                    "win_rate": float(e.get("top_1_rate") or 0),
                }
            )
    comps.sort(key=lambda c: (c["rank"], -c["top4_rate"]))
    return {
        "tier_part": tier_part,
        "tier_name": tier_name,
        "time_type": "d（当日）",
        "data_date": data.get("dtstatdate"),
        "comps": comps,
    }


def qq_daily_lineups(maps: Maps, ver: str, day: str, limit: int = 60) -> dict:
    """tft_lineup_rank：当日国服阵容榜，棋子 ID 可映射到 S19。"""
    rows = qq_rank("tft_lineup_rank", ver, day, limit)
    comps = []
    for r in rows:
        ids = r.get("champion_content_id_num") or []
        games = int(r.get("comp_s") or 0)
        total = int(r.get("total") or 0)
        traits = [
            {"id": t.get("trait_id"), "name": maps.trait_name(t.get("trait_id")), "units": t.get("chess_num")}
            for t in r.get("main_traits") or []
        ]
        comps.append(
            {
                "name": " / ".join(t["name"] for t in traits[:4]) + " · " + maps.unit_name(r.get("mc_champion_id_num")),
                "lineup_tag": r.get("lineup_tag"),
                "tier": r.get("tier"),
                "score": float(r.get("score") or 0),
                "final_level": int(r.get("final_level") or 0),
                "traits": traits,
                "main_carry": maps.unit_name(r.get("mc_champion_id_num")),
                "assist_carry": maps.unit_name(r.get("assist_chess_id")) if r.get("assist_chess_id") else None,
                "second_assist": maps.unit_name(r.get("second_assist_chess_id")) if r.get("second_assist_chess_id") else None,
                "lineup": [maps.unit_name(i) for i in ids],
                "lineup_ids": ids,
                "main_carry_items": [maps.item_name(x) for x in r.get("main_c_chess_equip") or []],
                "assist_carry_items": [maps.item_name(x) for x in r.get("assist_chess_equip") or []],
                "avg_rank": float(r.get("avg_rank") or 0),
                "avg_rank_delta": float(r.get("avg_rank_delta") or 0),
                "games": games,
                "play_rate": round(games / total, 4) if total else None,
                "top4_rate": min(1.0, round(int(r.get("top4_cnt") or 0) / games, 4)) if games else None,
                "win_rate": min(1.0, round(int(r.get("top1_cnt") or 0) / games, 4)) if games else None,
            }
        )
    comps.sort(key=lambda c: c["score"])  # 官方 score 越低越强
    return {"version": ver, "date": day, "total_games": int(rows[0].get("total") or 0) if rows else 0, "comps": comps}


def qq_extra(maps: Maps) -> dict:
    ver, day = qq_version()
    # 当日无数据时向前回溯
    for _ in range(3):
        probe = qq_rank("tft_match_overview", ver, day)
        if probe and probe[0].get("total_games"):
            break
        day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()

    def norm(rows, id_key, sample_key, extra=None):
        """官方口径：top4_cnt / top1_cnt 都除以该条目的样本数（unit_s / build_s / trait_s）。"""
        out = []
        for r in rows:
            sample = int(r.get(sample_key) or 0)
            item = {
                "id": r.get(id_key),
                "avg_rank": float(r.get("avg_rank") or 0),
                "avg_rank_delta": float(r.get("avg_rank_delta") or 0),
                "tier": r.get("tier"),
                "sample": sample,
                "total_games": int(r.get("total") or 0),
                "top4_rate": min(1.0, round(int(r.get("top4_cnt") or 0) / sample, 4)) if sample else None,
                "win_rate": min(1.0, round(int(r.get("top1_cnt") or 0) / sample, 4)) if sample else None,
            }
            if extra:
                item.update(extra(r))
            out.append(item)
        return out

    heroes = norm(
        qq_rank("tft_hero_rank", ver, day),
        "unit_id",
        "unit_s",
        lambda r: {
            "name": maps.unit_name(r.get("unit_id")),
            "play_rate": float(r.get("unit_rate") or 0),
        },
    )
    equips = norm(
        qq_rank("tft_equip_rank", ver, day),
        "item_id",
        "build_s",
        lambda r: {
            "name": maps.item_name(r.get("item_id")),
            "build_rate": float(r.get("build_rate") or 0),
        },
    )
    traits = norm(
        qq_rank("tft_trait_rank", ver, day),
        "trait_id",
        "trait_s",
        lambda r: {
            "name": maps.trait_name(str(r.get("trait_id")).split(",")[0]),
            "level": (str(r.get("trait_id")).split(",") + [None])[1],
            "play_rate": float(r.get("trait_rate") or 0),
        },
    )

    def combo(rows):
        out = []
        for r in rows:
            parts = str(r.get("item_id") or "").split("#")
            unit = parts[0]
            its = parts[1].split("|") if len(parts) > 1 else []
            sample = int(r.get("build_s") or 0)
            if not unit or not its:
                continue
            out.append(
                {
                    "unit": maps.unit_name(unit),
                    "items": [maps.item_name(i) for i in its],
                    "avg_rank": float(r.get("avg_rank") or 0),
                    "tier": r.get("tier"),
                    "build_rate": float(r.get("build_rate") or 0),
                    "sample": sample,
                    "top4_rate": min(1.0, round(int(r.get("top4_cnt") or 0) / sample, 4)) if sample else None,
                    "win_rate": min(1.0, round(int(r.get("top1_cnt") or 0) / sample, 4)) if sample else None,
                }
            )
        return out

    overview = (qq_rank("tft_match_overview", ver, day) or [{}])[0]
    return {
        "source": "腾讯官方云顶之弈主题站",
        "version": ver,
        "date": day,
        "queue": "1100 排位",
        "match_overview": {
            "total_games": int(overview.get("total_games") or 0),
            "avg_rank": float(overview.get("avg_rank") or 0),
            "avg_level": float(overview.get("avg_level") or 0),
            "level_dist": overview.get("level_dist"),
            "rank_dist": overview.get("rank_dist"),
        },
        "hero_rank": heroes,
        "equip_rank": equips,
        "trait_rank": traits,
        "two_equip_rank": combo(qq_rank("tft_two_equip_rank", ver, day, 60)),
        "three_equip_rank": combo(qq_rank("tft_three_equip_rank", ver, day, 60)),
        "daily_lineups": qq_daily_lineups(maps, ver, day, 60),
        "daily_lineups_by_tier": [
            qq_group_list(maps, "1", "钻石以上"),
            qq_group_list(maps, "255", "全部段位"),
        ],
    }


# ---------------------------------------------------------------- main


def main() -> None:
    OUT.mkdir(exist_ok=True)
    maps = Maps()
    index = {}

    patch, prev = tt_patch()
    print(f"[A] tactics.tools patch={patch} prev={prev}")
    tt = {"source": "tactics.tools", "patch": patch, "prev_patch": prev, "ranks": []}
    tt["patch_labels"] = tt_patch_labels(patch)
    for rank, label in RANKS:
        comps = tt_comps(maps, patch, rank)
        stats = tt_stats(maps, patch, rank)
        tt["ranks"].append({"rank_key": rank, "rank_label": label, "comps": comps, "stats": stats})
        print(f"    {label}: {len(comps['comps'])} 套阵容 / 样本 {comps['total_games']} 局")
    if prev:
        old = tt_comps(maps, prev, 1)
        tt["prev_patch_diamond"] = old
        print(f"    上一补丁 Diamond+: {len(old['comps'])} 套")
    (OUT / "tactics_tools.json").write_text(json.dumps(tt, ensure_ascii=False, indent=1), encoding="utf-8")
    index["tactics_tools"] = {
        "file": "tactics_tools.json",
        "patch": patch,
        "ranks": [l for _, l in RANKS],
        "comps": {l: len(r["comps"]["comps"]) for (_, l), r in zip(RANKS, tt["ranks"])},
    }

    print("[B] lolchess.gg")
    refresh_lolchess_augments()
    lc = localize_decks(lolchess(maps), maps)
    (OUT / "lolchess_gg.json").write_text(json.dumps(lc, ensure_ascii=False, indent=1), encoding="utf-8")
    index["lolchess_gg"] = {"file": "lolchess_gg.json", "version": lc["version"], "decks": len(lc["decks"])}

    print("[C] Riot Data Dragon")
    dd = ddragon()
    (OUT / "ddragon_static.json").write_text(json.dumps(dd, ensure_ascii=False, indent=1), encoding="utf-8")
    index["ddragon"] = {
        "file": "ddragon_static.json",
        "version": dd["version"],
        "champions": len(dd["champions"]),
        "items": len(dd["items"]),
        "traits": len(dd["traits"]),
        "augments": len(dd["augments"]),
    }

    print("[D] 腾讯官方扩展维度")
    q = qq_extra(maps)
    (OUT / "qq_official_extra.json").write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
    index["qq_official"] = {
        "file": "qq_official_extra.json",
        "version": q["version"],
        "date": q["date"],
        "heroes": len(q["hero_rank"]),
        "equips": len(q["equip_rank"]),
        "traits": len(q["trait_rank"]),
        "daily_lineups": len(q["daily_lineups"]["comps"]),
        "by_tier": {t["tier_name"]: len(t["comps"]) for t in q["daily_lineups_by_tier"]},
    }

    index["generated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("完成 ->", OUT)


if __name__ == "__main__":
    main()
