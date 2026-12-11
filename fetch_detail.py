#!/usr/bin/env python3
"""抓取腾讯官方阵容详情：站位、装备、海克斯、等级分布、变阵。

接口（均为 lol.qq.com/tft 主题站在用的官方接口）：
  tft_recent_versions    当前版本号与统计日期（动态获取，避免换赛季失效）
  tft_lineup_rank        当前版本阵容榜（含阵容标签、羁绊、棋子、装备）
  tft_lineup_all_detail  阵容详情（装备推荐、海克斯、关键棋子星级、等级分布、变阵）
  tft_lineup_position    官方推荐站位（每个棋子的坐标与使用率）
  tft_lineup_change_list 等级变阵（8/9/10 级不同成型）

输出：qq_official_s19_detail.json
运行：python fetch_detail.py [阵容数量，默认 12]
      python fetch_detail.py 12 --version 19.1.6105414 --date 2026-12-10   手动指定
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent
API = "https://mlol.qt.qq.com/go/exploit/proxy"
HEADERS = {
    "Content-Type": "application/json",
    "Referer": "https://lol.qq.com/tft/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
}
QUEUE = '["1100"]'


def call(alias: str, params: dict, retries: int = 3) -> dict:
    """调用官方代理接口，失败重试。"""
    body = json.dumps(
        {"req_alias": alias, "is_return_source": 0, "version_id": "v1", "req_params": params},
        ensure_ascii=False,
    ).encode()
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(API, data=body, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=40) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # 网络抖动 / 偶发 5xx
            last = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"接口 {alias} 请求失败: {last}")


def resolve_version() -> tuple[str, str]:
    """动态获取当前版本号与统计日期。

    tft_recent_versions 返回的 end_time 形如 2026121009（YYYYMMDDHH），
    取其日期部分作为统计日；接口异常时回退到当天。
    """
    data = call("tft_recent_versions", {"env": "0"}).get("data") or {}
    lst = data.get("list") or []
    if not lst:
        raise RuntimeError("tft_recent_versions 无数据，无法确定当前版本")
    ver = lst[0]["version_id"]
    end = lst[0].get("end_time") or ""
    day = f"{end[:4]}-{end[4:6]}-{end[6:8]}" if len(end) >= 8 else date.today().isoformat()
    return ver, day


def qa(traits: list) -> str:
    return ";".join(f"{t['trait_id']},{t['chess_num']}" for t in traits or [])


def main() -> None:
    args = sys.argv[1:]
    limit = 12
    for a in args:
        if a.isdigit():
            limit = int(a)
            break
    manual_ver = args[args.index("--version") + 1] if "--version" in args else None
    manual_date = args[args.index("--date") + 1] if "--date" in args else None

    if manual_ver and manual_date:
        VERSION, DATE = manual_ver, manual_date
        print(f"手动指定版本: {VERSION} / {DATE}")
    else:
        VERSION, DATE = resolve_version()
        print(f"当前版本: {VERSION} / 统计日期: {DATE}")

    rank = call(
        "tft_lineup_rank",
        {
            "version": VERSION,
            "stime": DATE,
            "etime": DATE,
            "tier": "",
            "level": "",
            "queueId": QUEUE,
            "minSampleSize": "1",
            "limit": str(limit),
        },
    )
    comps = rank.get("data") or []
    print("阵容榜:", len(comps), "套")

    def enrich(item):
        """抓单套阵容的详情。三个子接口各自容错，失败留空而非整条丢弃。"""
        params = {
            "champion_content_id": ",".join(item.get("champion_content_id_num") or []),
            "main_traits_id": qa(item.get("main_traits_num")),
            "mc_champion_id": item.get("mc_champion_id_num") or "",
            "minor_traits_id": qa(item.get("minor_traits_num")),
            "queue_id": "1100",
            "tier_part": "255",
            "time_type": "d",
        }

        def sub(alias, extra=None):
            try:
                return call(alias, {**params, **(extra or {})}).get("data") or {}
            except Exception as exc:
                print(f"  ! {alias} 失败: {exc}")
                return {}

        return {
            "rank": item,
            "detail": sub("tft_lineup_all_detail"),
            "position": sub("tft_lineup_position"),
            "change": sub("tft_lineup_change_list", {"time_type": "v"}),
        }

    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(enrich, comps))

    # 数据校验：官方榜尾部会混入残缺阵容（棋子数不足、登顶率超过 100%
    # 这类统计上不可能的记录），会污染胜率榜，必须剔除。
    # 注意：top4_cnt 与 comp_s 存在小幅口径差异（实测可差 6% 左右），
    # 只有明显越界（超出 15%）才判为异常，避免误杀正常阵容。
    kept, dropped = [], []
    for r in results:
        rk = r["rank"]
        s = int(rk.get("comp_s") or 0)
        t1 = int(rk.get("top1_cnt") or 0)
        t4 = int(rk.get("top4_cnt") or 0)
        n_units = len((rk.get("lineup") or {}).get("chess_ids") or [])
        reason = None
        if s <= 0:
            reason = "样本为 0"
        elif t1 > s:
            reason = f"登顶数 {t1} > 样本 {s}"
        elif t4 > s * 1.15:
            reason = f"前四数 {t4} 远超样本 {s}"
        elif t1 > t4:
            reason = f"登顶数 {t1} > 前四数 {t4}"
        elif n_units < 7:
            reason = f"仅 {n_units} 个棋子，非完整阵容"
        if reason:
            dropped.append((rk.get("lineup_tag"), (rk.get("lineup") or {}).get("main_c_chess_id"), reason))
        else:
            kept.append(r)
    if dropped:
        print(f"剔除 {len(dropped)} 条异常记录:")
        for tag, nm, why in dropped:
            print(f"  x {tag} {nm}: {why}")
    results = kept
    if not results:
        raise RuntimeError("本次没有有效阵容，未更新国服详情文件")

    out = {
        "source": "腾讯官方云顶之弈主题站",
        "api": API,
        "version": VERSION,
        "date": DATE,
        "comps": results,
    }
    path = BASE / "qq_official_s19_detail.json"
    with tempfile.NamedTemporaryFile(dir=BASE, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    print("输出:", path)
    empty = 0
    for r in results:
        nm = r["rank"]["lineup"]["main_c_chess_id"]
        npos = len(r["position"].get("content_pos_data") or [])
        nchg = len(r["change"].get("level_change_lineup_data") or [])
        if not npos:
            empty += 1
        print(
            " -",
            r["rank"].get("lineup_tag"),
            nm,
            "avg",
            r["rank"].get("avg_rank"),
            "站位棋子",
            npos,
            "变阵",
            nchg,
        )
    if empty:
        print(f"提示: {empty} 套阵容官方无站位数据，出图时会按射程自动排布并标注「示意站位」")


if __name__ == "__main__":
    main()
