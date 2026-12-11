#!/usr/bin/env python3
"""抓取当前云顶之弈 S19 阵容统计。

数据源：
1. 腾讯官方云顶之弈主题站（国服排位对局统计，大师以上 / 全部段位）
2. tactics.tools（外服分补丁阵容统计）

只依赖 Python 标准库。运行：python fetch_tft_meta.py
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent

URLS = {
    "chess": "https://game.gtimg.cn/images/lol/act/img/tft/js/chess.js",
    "race": "https://game.gtimg.cn/images/lol/act/img/tft/js/race.js",
    "job": "https://game.gtimg.cn/images/lol/act/img/tft/js/job.js",
    "equip": "https://game.gtimg.cn/images/lol/act/img/tft/js/equip.js",
    "versionconfig": "https://game.gtimg.cn/images/lol/tfth5lib/v1/versionconfig.json",
}
OFFICIAL_API = "https://mlol.qt.qq.com/go/exploit/proxy"
TACTICS_URL = "https://tactics.tools/team-compositions/all"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Referer": "https://lol.qq.com/tft/",
}


def get(url: str, headers: dict | None = None, retries: int = 3) -> str:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:  # CDN 偶发 403/5xx
            last = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"请求失败: {url} ({last})")


def post_json(url: str, payload: dict, retries: int = 3) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(
                url,
                data=body,
                headers={**HEADERS, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"请求失败: {url} ({last})")


def load_static(name: str) -> dict:
    path = BASE / f"{name}.js" if name != "versionconfig" else BASE / "versionconfig.json"
    if not path.exists():
        path.write_text(get(URLS[name]), encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def build_maps() -> tuple[dict, dict, dict, dict]:
    chess = load_static("chess")
    race = load_static("race")
    job = load_static("job")
    equip = load_static("equip")

    chess_by_id = {str(x.get("TFTID")): x for x in chess["data"] if x.get("TFTID")}
    chess_by_key = {x.get("hero_EN_name"): x for x in chess["data"] if x.get("hero_EN_name")}

    trait_by_id = {}
    trait_by_key = {}
    for x in race["data"] + job["data"]:
        tid = str(x.get("TFTID") or x.get("raceId") or x.get("jobId") or "")
        if tid:
            trait_by_id[tid] = x
        key = x.get("characterid")
        if key:
            trait_by_key[key] = x

    equip_by_key = {x.get("englishName"): x for x in equip["data"] if x.get("englishName")}
    version = chess.get("version")
    return chess_by_id, chess_by_key, trait_by_id, {**equip_by_key, "_version": version}


def chess_name(cid: str, chess_by_id: dict) -> str:
    item = chess_by_id.get(str(cid))
    return item.get("displayName") if item else str(cid)


def trait_name(tid: str, trait_by_id: dict) -> str:
    item = trait_by_id.get(str(tid))
    return item.get("name") if item else str(tid)


def equip_name(key: str, equip_by_key: dict) -> str:
    item = equip_by_key.get(key)
    return item.get("name") if item else key


def fetch_official(tier_part: str, tier_name: str, maps) -> dict:
    chess_by_id, _, trait_by_id, equip_by_key = maps
    payload = {
        "req_alias": "tft_lineup_group_list",
        "is_return_source": 0,
        "version_id": "v1",
        "req_params": {
            "queue_id": "1100",
            "tier_part": tier_part,
            "time_type": "d",
        },
    }
    resp = post_json(OFFICIAL_API, payload)
    data = resp.get("data") or {}

    comps = []
    for group in data.get("main_traits_data") or []:
        traits = [
            {
                "trait_id": t.get("trait_id"),
                "name": trait_name(t.get("trait_id"), trait_by_id),
                "units": t.get("chess_num"),
            }
            for t in group.get("main_trait_list") or []
        ]
        info = group.get("info") or {}
        main_carry_id = info.get("main_c_chess_id")
        for entry in info.get("list") or []:
            lineup_ids = entry.get("lineup") or []
            comps.append(
                {
                    "rank": int(entry.get("lineup_rank") or 0),
                    "name": " / ".join(t["name"] for t in traits)
                    + " · "
                    + chess_name(main_carry_id, chess_by_id),
                    "group_score": group.get("score"),
                    "main_traits": traits,
                    "main_carry": chess_name(main_carry_id, chess_by_id),
                    "main_carry_id": main_carry_id,
                    "assist_carry": chess_name(entry.get("main_assist_chess") or "", chess_by_id)
                    if entry.get("main_assist_chess")
                    else None,
                    "lineup": [chess_name(c, chess_by_id) for c in lineup_ids],
                    "lineup_ids": lineup_ids,
                    "core_chess": [chess_name(c, chess_by_id) for c in entry.get("core_chess") or []],
                    "main_carry_items": [
                        equip_name(e, equip_by_key) for e in entry.get("main_c_chess_equip") or []
                    ],
                    "assist_carry_items": [
                        equip_name(e, equip_by_key) for e in entry.get("assist_chess_equip") or []
                    ],
                    "avg_rank": float(entry.get("avg_rank") or 0),
                    "avg_rank_diff": float(entry.get("avg_rank_diff") or 0),
                    "use_num": int(entry.get("use_num") or 0),
                    "use_rate": float(entry.get("use_rate") or 0),
                    "use_rate_diff": float(entry.get("use_rate_diff") or 0),
                    "top4_rate": float(entry.get("top_4_rate") or 0),
                    "top4_rate_diff": float(entry.get("top_4_rate_diff") or 0),
                    "win_rate": float(entry.get("top_1_rate") or 0),
                    "win_rate_diff": float(entry.get("top_1_rate_diff") or 0),
                }
            )

    comps.sort(key=lambda x: (x["rank"], -x["top4_rate"]))
    return {
        "tier_part": tier_part,
        "tier_name": tier_name,
        "queue_id": "1100",
        "time_type": "d",
        "data_date": data.get("dtstatdate"),
        "comps": comps,
    }


def fetch_tactics(maps) -> dict:
    from fetch_multi_sources import Maps
    cn = Maps()
    page_html = get(TACTICS_URL)
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page_html, re.S)
    if not m:
        raise RuntimeError("tactics.tools: 未找到 __NEXT_DATA__")
    page = json.loads(m.group(1))["props"]["pageProps"]
    initial = page["initialData"]
    patch_match = re.search(r"Patch\s+([0-9.]+[a-z]?)", page_html)

    comps = []
    for idx, group in enumerate(initial.get("groups") or []):
        full = group["full"]
        games = full.get("count") or 0
        units = []
        for unit_id, star, count, place in full.get("units") or []:
            units.append(
                {
                    "id": unit_id,
                    "name": cn.unit_name(unit_id),
                    "star": star,
                    "count": count,
                    "avg_place": place,
                }
            )
        carries = []
        for unit_id, score in full.get("carryUnits") or []:
            carries.append(
                {"id": unit_id, "name": cn.unit_name(unit_id), "carry_score": score}
            )
        traits = []
        for trait_id, amount, count, place in full.get("traits") or []:
            traits.append(
                {
                    "id": trait_id,
                    "name": cn.trait_name(trait_id),
                    "amount": amount,
                    "count": count,
                    "avg_place": place,
                }
            )
        comps.append(
            {
                "rank": idx + 1,
                "name": " / ".join(c["name"] for c in carries[:2]) or "外服阵容",
                "team_planner_code": full.get("code"),
                "games": games,
                "play_rate": games / initial["count"] if initial.get("count") else None,
                "avg_place": full.get("place"),
                "top4_rate": (full.get("top4") or 0) / games if games else None,
                "win_rate": (full.get("win") or 0) / games if games else None,
                "carries": carries,
                "units": units,
                "traits": traits,
            }
        )

    return {
        "source": "tactics.tools",
        "source_url": TACTICS_URL,
        "patch": patch_match.group(1) if patch_match else None,
        "rank_group": page.get("aperture", {}).get("rankGroup"),
        "sample_size": initial.get("count"),
        "comps": comps,
    }


def pct(value: float | None) -> str:
    return "--" if value is None else f"{value * 100:.2f}%"


def write_report(official: dict, tactics: dict) -> None:
    lines = [
        "# 云顶之弈 S19 当前阵容数据",
        "",
        f"- 抓取时间：{official['fetched_at']}",
        f"- 赛季：{official['season']}（国服数据版本 {official['game_version']}）",
        "",
        "## 数据源与时效",
        "",
        "| 数据源 | 口径 | 数据日期 / 版本 | 样本量 | 说明 |",
        "| --- | --- | --- | --- | --- |",
        f"| [腾讯官方云顶主题站]({official['source_url']}) | 国服排位，钻石以上 | {official['tiers'][1]['data_date']} | 见每行 use_num | 腾讯主题站接口样本 |",
        f"| [tactics.tools]({tactics['source_url']}) | 外服排位，默认段位组 | Patch {tactics['patch']} | {tactics['sample_size']:,} 局 | 大样本交叉验证，外服环境 |",
        "",
        "## 国服官方 · 钻石以上阵容榜（按平均名次）",
        "",
        "| # | 阵容 | 平均名次 | 前四率 | 登顶率 | 登场数 | 登场率 | 主 C |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for i, comp in enumerate(sorted(official["tiers"][1]["comps"], key=lambda c: c["avg_rank"]), 1):
        lines.append(
            f"| {i} | {comp['name']} | {comp['avg_rank']:.2f} | {pct(comp['top4_rate'])} | "
            f"{pct(comp['win_rate'])} | {comp['use_num']:,} | {pct(comp['use_rate'])} | {comp['main_carry']} |"
        )

    lines += [
        "",
        "## 国服官方 · 大师以上阵容榜",
        "",
        "| # | 阵容 | 平均名次 | 前四率 | 登顶率 | 登场数 | 主 C |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for i, comp in enumerate(official["tiers"][0]["comps"], 1):
        lines.append(
            f"| {i} | {comp['name']} | {comp['avg_rank']:.2f} | {pct(comp['top4_rate'])} | "
            f"{pct(comp['win_rate'])} | {comp['use_num']:,} | {comp['main_carry']} |"
        )

    lines += [
        "",
        "## tactics.tools · 当前阵容榜（外服交叉验证）",
        "",
        "| # | 阵容 | 平均名次 | 前四率 | 胜率 | 登场率 | 场次 | 核心 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for comp in tactics["comps"]:
        carries = "、".join(c["name"] for c in comp["carries"][:3])
        lines.append(
            f"| {comp['rank']} | {comp['name']} | {comp['avg_place']:.2f} | "
            f"{pct(comp['top4_rate'])} | {pct(comp['win_rate'])} | {pct(comp['play_rate'])} | "
            f"{comp['games']:,} | {carries} |"
        )

    lines += [
        "",
        "## 说明",
        "",
        "- 百分比字段在 JSON 中为小数（0.7719 = 77.19%）。",
        f"- 大师以上返回 {len(official['tiers'][0]['comps'])} 套阵容，各行样本数单列。",
        f"- 国服为当日数据，外服补丁 {tactics['patch']}。两者分别展示。",
        "- JSON 中的棋子、羁绊、装备中文名由腾讯官方静态数据（`chess.js` / `race.js` / `job.js` / `equip.js`）映射。",
        "",
    ]
    (BASE / "s19_meta_report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    maps = build_maps()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    official = {
        "source": "腾讯官方云顶之弈主题站",
        "source_url": "https://lol.qq.com/tft/#/strategy",
        "api": OFFICIAL_API,
        "fetched_at": now,
        "season": "S19 棱彩音乐盛典",
        "game_version": maps[3].get("_version"),
        "tiers": [
            fetch_official("0", "大师以上", maps),
            fetch_official("1", "钻石以上", maps),
            fetch_official("255", "全部段位", maps),
        ],
    }
    (BASE / "qq_official_s19_comps.json").write_text(
        json.dumps(official, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    tactics = fetch_tactics(maps)
    tactics["fetched_at"] = now
    (BASE / "tactics_tools_s19_comps.json").write_text(
        json.dumps(tactics, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    write_report(official, tactics)
    print("官方数据日期:", official["tiers"][0]["data_date"])
    print("官方大师以上阵容数:", len(official["tiers"][0]["comps"]))
    print("tactics.tools 版本:", tactics["patch"], "样本:", tactics["sample_size"])
    print("输出文件:", BASE / "qq_official_s19_comps.json", BASE / "tactics_tools_s19_comps.json")


if __name__ == "__main__":
    main()
