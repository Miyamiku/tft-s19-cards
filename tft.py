#!/usr/bin/env python3
"""云顶之弈 S19 图片生成统一入口。

  python tft.py winrate              胜率榜一图流（按登顶率排序）
  python tft.py winrate --sort top4  前四率榜一图流
  python tft.py codex                外服独立对照榜（钻石及以上，近七天）
  python tft.py hot                  热门阵容一图流（默认 12 套）
  python tft.py hot --n 12           指定套数
  python tft.py detail 薇恩          指定阵容的详细阵容图
  python tft.py detail 摇滚恶魔 烬   多个关键词模糊匹配
  python tft.py random               随机给一套热门阵容的详细图
  python tft.py info 国风            羁绊/棋子/装备的效果、技能、属性（查"XX效果/技能"用这个）
  python tft.py pic 国风             生成效果卡片图（羁绊/棋子/装备）
  python tft.py guide 霞             阵容攻略：组成、装备、海克斯、节奏、站位
  python tft.py trait 国风           羁绊档位数据 + 相关阵容
  python tft.py list                 列出全部可用阵容
  python tft.py refresh              重新抓取全部数据源（不重跑旧数据）
  python tft.py refresh --images     抓取后顺带重出胜率榜与热门阵容图
  python tft.py news                云顶之弈国服版本更新公告（联网抓腾讯官方）
  python tft.py status               查看本地数据新鲜度

数据源：腾讯官方云顶主题站（国服）+ tactics.tools + lolchess.gg + Data Dragon。
"""

from __future__ import annotations

import random
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import make_card_images as M
import make_hot_comp_image as H
import fetch_codex as CX
from versions import APP_VERSION, tactics_version, guide_version

BASE = Path(__file__).resolve().parent


def _arg(args, name, default, cast=int):
    """安全取 --name value，缺值或非法值不抛错。"""
    if name not in args:
        return default
    i = args.index(name)
    if i + 1 >= len(args):
        print(f"警告: {name} 缺少数值，使用默认 {default}")
        return default
    try:
        return cast(args[i + 1])
    except (TypeError, ValueError):
        print(f"警告: {name} 的值 {args[i + 1]!r} 非法，使用默认 {default}")
        return default


def _comps():
    comps, raw = M.prepare()
    return comps, raw


def _apply_alias(kw):
    """先保护正式名再替换外号，避免「萨勒芬妮」里的「芬妮」被二次替换。"""
    import re
    canon = sorted(set(ALIAS.values()), key=len, reverse=True)
    tokens = []

    def _protect(m):
        tokens.append(m.group(0))
        return "\x00%d\x00" % (len(tokens) - 1)

    if canon:
        kw = re.sub("|".join(re.escape(c) for c in canon), _protect, kw)
    kw = _ALIAS_RE.sub(lambda m: ALIAS[m.group(0)], kw)
    return re.sub(r"\x00(\d+)\x00", lambda m: tokens[int(m.group(1))], kw)


def _alias_kw(kw):
    """入口处展开外号：狐狸→阿狸、KDA→K/DA 等。"""
    return _apply_alias(kw)


def _comps_all():
    """国服 + 外服合并阵容池（外服带 _foreign/_fidx 标记）。"""
    comps, raw = _comps() if (BASE / M.OFFICIAL_DETAIL).is_file() else ([], {})
    try:
        import make_foreign_images as F
        fc = F.build_comps(comps)
        for i, c in enumerate(fc):
            c["_foreign"] = True
            c["_fidx"] = i
        comps = comps + fc
    except FileNotFoundError as exc:
        print(f"缺少外服数据文件：{exc.filename}", file=sys.stderr)
    return comps, raw


FOOT_FOREIGN = ("数据来源：tactics.tools（外服，Master+~Platinum+ 四档去重）。"
                "站位为按射程自动排布的示意站位，仅供参考。")


def _foot(date):
    return ("数据来源：腾讯官方云顶之弈主题站阵容榜（国服）· 样本日期 %s。"
            "标注示意的站位按射程排布；外服数据只用于对照。" % date)


# ------------------------------------------------------------------ 胜率榜

def _wilson_lower(wins, n, z=1.96):
    """Wilson 置信区间下界，避免小样本胜率虚高。"""
    if n <= 0:
        return 0.0
    p = wins / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return max(0.0, (c - m) / d)


RANK_LABEL = {"master": "大师以上", "diamond": "钻石以上",
              "emerald": "翡翠以上", "platinum": "铂金以上"}
RANK_KEY = {"master": 0, "diamond": 1, "emerald": 2, "platinum": 3}


def _winrate_rank(rank_arg, min_n):
    """按外服 tactics.tools 指定段位单独出胜率榜。"""
    if rank_arg not in RANK_KEY:
        print("段位只支持：master / diamond / emerald / platinum")
        return None
    import make_foreign_images as F
    rk = RANK_KEY[rank_arg]
    comps = F.build_comps(rank_keys=[rk])
    comps = [c for c in comps if c["useNum"] >= min_n]
    if not comps:
        print(f"{RANK_LABEL[rank_arg]}没有样本 ≥ {min_n} 局的阵容，请调低 --min")
        return None
    for c in comps:
        c["_lb"] = _wilson_lower(c["win"] * c["useNum"], c["useNum"])
    # 排序：前四率40% + 吃鸡率40% + 出场率20%(榜内归一化) 综合评分
    _maxpr = max((c["useRate"] for c in comps), default=0) or 1
    for c in comps:
        c["_score"] = 0.4 * c["top4"] + 0.4 * c["win"] + 0.2 * (c["useRate"] / _maxpr)
    ranked = sorted(comps, key=lambda c: (-c["_score"], c["avg"]))
    top = ranked[:20]
    for _c in top:
        _c["tier"] = ""
    tt = F.load_tt()
    patch = tt.get("patch")
    total = ((tt.get("ranks") or [{}])[rk].get("comps") or {}).get("total_games")
    png = BASE / ("胜率榜_S19_%s.png" % rank_arg)
    M.render_overview(
        top, png,
        "云顶之弈 S19 胜率榜 · %s" % RANK_LABEL[rank_arg],
        '外服 <b>tactics.tools %s</b>（补丁 %d，样本 %s 局）　·　共 <b>%d</b> 套'
        '<br>仅统计样本 ≥ <b>%d</b> 局的阵容，按综合评分从高到低排序；'
        '站位为示意站位' % (F.RANK_NAMES[rk], patch or 0, f"{total:,}" if total else "?",
                          len(top), min_n),
        FOOT_FOREIGN, emph="win")
    print("胜率榜(%s):" % RANK_LABEL[rank_arg], png)
    for i, c in enumerate(top[:8]):
        print("  %d. %-42s 登顶 %.1f%%  前四 %.1f%%  均名 %.2f  样本 %d"
              % (i + 1, c["name"][:40], c["win"] * 100, c["top4"] * 100,
                 c["avg"], c["useNum"]))
    return png

def cmd_winrate(args):
    rank_arg = _arg(args, "--rank", "", cast=str).lower()
    min_n = _arg(args, "--min", 20 if rank_arg else 50)
    if rank_arg:
        return _winrate_rank(rank_arg, min_n)
    metric = _arg(args, "--sort", "win", str)
    if metric not in {"win", "top4"} or min_n < 1:
        print("榜单支持 --sort win 或 --sort top4，--min 需为正整数")
        return False
    top4_mode = metric == "top4"
    label = "前四率" if top4_mode else "登顶率"
    title = "前四率榜" if top4_mode else "胜率榜"
    comps, raw = _comps()
    if not comps:
        print("没有可用的国服阵容，请先运行 python fetch_detail.py 35")
        return None
    date = raw.get("date", "")

    # 接入外服数据：tactics.tools Diamond+ 按棋子集合匹配，Jaccard ≥ 0.6 才对比
    by_id, by_key, _, _, _ = M.build_maps()
    foreign, rank = H.foreign_pool(by_id, by_key)
    H.merge(comps, foreign)

    eligible = [c for c in comps if not top4_mode or c["top4Comparable"]]
    pool = [c for c in eligible if c["useNum"] >= min_n]
    if not pool:
        print(f"没有符合口径且样本 ≥ {min_n} 的阵容。符合口径的最大样本为 "
              f"{max((c['useNum'] for c in eligible), default=0)}。")
        return False
    for c in pool:
        c["_lb"] = _wilson_lower(c[metric] * c["useNum"], c["useNum"])
    ranked = sorted(pool, key=lambda c: (-c["_lb"], c["avg"], -c["useNum"], c["name"]))
    top = ranked[:20]
    cx_note = ""
    if CX.CACHE.is_file():
        import json
        from html import escape
        snapshot = json.loads(CX.CACHE.read_text(encoding="utf-8"))
        for c in top:
            c["codex"] = CX.match(c["rosterIds"], snapshot["comps"], c["carryId"])
        cx_note = (f'<br>TFT Codex 钻石及以上 · {escape(snapshot["patch"])} · '
                   f'{escape(snapshot["period"])} · 棋子重合度 ≥ 70% 且唯一最佳匹配，单列均名。')
    n_fo = sum(1 for c in top if c.get("foreign"))
    png = BASE / f"{title}_S19.png"
    patch = rank["display_patch"]
    total = rank["comps"]["total_games"]
    M.render_overview(
        top, png,
        f"云顶之弈 S19 {title} · 一图流",
        '国服 <b>腾讯官方阵容榜</b>（%s）　·　外服 <b>tactics.tools Diamond+</b>'
        f'（%s，样本 %s）　·　按国服<b>{label}</b>取前 <b>%d</b> 套<br>'
        '仅统计样本 ≥ <b>%d</b> 的阵容，按 Wilson 95%% 置信下界排序；'
        '外服列按棋子集合匹配（≥ 60%%），<b>%d</b> 套已匹配'
        % (f"{raw.get('version') or '版本未知'} · {date}", patch, f"{total:,}", len(top), min_n, n_fo) + cx_note,
        _foot(date), emph=metric, foreign=True)
    print(title, png)
    print("样本门槛: %d 局，入榜 %d 套，外服已匹配 %d 套" % (min_n, len(top), n_fo))
    for i, c in enumerate(top[:5]):
        f = c.get("foreign")
        fo = ("  外服 均名 %.2f 登顶 %.1f%%" % (f["avg"], f["win"] * 100)) if f else ""
        print("  %d. %-42s 登顶 %.1f%%  前四 %.1f%%  均名 %.2f  样本 %d%s"
              % (i + 1, c["name"][:40], c["win"] * 100, c["top4"] * 100,
                 c["avg"], c["useNum"], fo))
    return png


# ------------------------------------------------------------------ 热门

def cmd_hot(args):
    n = _arg(args, "--n", 12)
    per = _arg(args, "--per", 6)
    if n < 1:
        print("套数必须 ≥ 1")
        return None
    return H.build_hot(n_total=n, per_page=per)


# ------------------------------------------------------------------ 详细图

ALIAS = {
    # 棋子外号（网络热词），长的优先替换避免误伤
    "堕落天使": "莫甘娜", "武器大师": "贾克斯", "荣耀行刑官": "德莱文",
    "快乐风男": "亚索", "暴走萝莉": "金克丝", "暗夜猎手": "薇恩",
    "元素女皇": "奇亚娜", "海兽祭司": "俄洛伊", "祖安狂人": "蒙多医生",
    "魂锁典狱长": "锤石", "狂战士": "奥拉夫", "吟游诗人": "巴德",
    "石头人": "墨菲特", "老鼠": "图奇", "大嘴": "克格莫", "飞机": "库奇",
    "狐狸": "阿狸", "九尾": "阿狸", "狗头": "内瑟斯", "瞎子": "李青",
    "女警": "凯特琳", "琴女": "娑娜", "奶妈": "娑娜", "卡牌": "崔斯特",
    "炸弹人": "吉格斯", "死歌": "卡尔萨斯", "蚂蚱": "玛尔扎哈",
    "傻芬": "萨勒芬妮", "芬妮": "萨勒芬妮", "月男": "厄斐琉斯",
    "破败王": "佛耶戈", "佛爷": "佛耶戈", "VN": "薇恩", "EZ": "伊泽瑞尔",
    "武器": "贾克斯", "日女": "蕾欧娜", "曙光": "蕾欧娜", "泰坦": "诺提勒斯",
    "大宝剑": "盖伦", "德玛": "盖伦", "菊花信": "赵信", "木木": "阿木木",
    "蜘蛛": "伊莉丝", "龙女": "希瓦娜", "剪刀妹": "格温", "剪刀": "格温",
    "天使": "凯尔", "小炮": "崔丝塔娜", "女枪": "厄运小姐", "MF": "厄运小姐",
    "蒙多": "蒙多医生", "掘墓": "约里克", "奥巴马": "卢锡安", "圣枪": "卢锡安",
    "吸血鬼": "弗拉基米尔", "小鹿": "莉莉娅", "电耗子": "凯南",
    "变色龙": "妮蔻", "光辉": "拉克丝", "球女": "辛德拉", "鳄鱼": "雷克顿",
    "触手妈": "俄洛伊", "铁男": "莫德凯撒", "寒冰": "艾希", "腕豪": "瑟提",
    "乌鸦": "斯维因", "气泡": "佐伊", "猴子": "孙悟空", "风女": "迦娜",
    "铁骑": "芮尔", "戏命师": "烬", "KDA": "K/DA", "kda": "K/DA",
}


import re as _re
_ALIAS_RE = _re.compile("|".join(_re.escape(a) for a in sorted(ALIAS, key=len, reverse=True)))


def _expand_kw(kw, unit_names, trait_names):
    """把「编舞狐狸」这类口语拆成 [阿狸, 编舞]，并展开别名。"""
    kw = _apply_alias(kw)
    parts = []
    for nm in sorted(unit_names, key=len, reverse=True):
        if nm and nm in kw:
            parts.append(nm)
            kw = kw.replace(nm, "")
    for nm in sorted(trait_names, key=len, reverse=True):
        if nm and nm in kw:
            parts.append(nm)
            kw = kw.replace(nm, "")
    kw = kw.strip()
    if kw:
        parts.append(kw)
    return parts or [""]


def _match(comps, kws):
    """按关键词匹配阵容名 / 主C / 羁绊 / 棋子（支持口语缩写）。"""
    unit_names = {u["name"] for c in comps for u in c.get("board") or []}
    trait_names = {t["name"] for c in comps for t in c.get("traits") or []}
    parts = []
    for k in kws:
        parts += _expand_kw(k, unit_names, trait_names)
    out = []
    for c in comps:
        hay = (c["name"] + " " + c.get("carry", "") + " "
               + " ".join(t["name"] for t in c.get("traits") or []) + " "
               + " ".join(u["name"] for u in c.get("board") or []))
        if all(p in hay for p in parts):
            out.append(c)
    return out


def _render_one(comps, c, date):
    """按阵容在总表中的位置出详细图。用 enumerate 定位，不依赖对象同一性。"""
    if c.get("_foreign"):
        out = BASE / "cards_foreign" / ("F%02d_%s.png"
                                       % (c["_fidx"] + 1, M.safe(c["name"])))
        out.parent.mkdir(parents=True, exist_ok=True)
        M.render_detail(c, c["_fidx"], out, FOOT_FOREIGN)
        return out
    idx = next(i for i, x in enumerate(comps) if x is c)
    out = BASE / "cards" / ("%02d_%s.png" % (idx + 1, M.safe(c["name"])))
    out.parent.mkdir(parents=True, exist_ok=True)
    M.render_detail(c, idx, out, _foot(date))
    return out


def cmd_detail(args):
    kws = [a for a in args if not a.startswith("--")]
    if not kws:
        print("请给阵容名或主C，例如：python tft.py detail 薇恩")
        return None
    comps, raw = _comps_all()
    date = raw.get("date", "")
    hits = _match(comps, kws)
    if not hits:
        print("没找到匹配「%s」的阵容。可用阵容（国服）：" % " ".join(kws))
        for i, c in enumerate(x for x in comps if not x.get("_foreign")):
            print("  %2d. %s" % (i + 1, c["name"]))
        print("另有外服阵容 %d 套：python3 tft.py list --foreign"
              % sum(1 for x in comps if x.get("_foreign")))
        return None
    # 排序：关键词直接命中主C的优先，其次登场率
    unit_names = {u["name"] for c in comps for u in c.get("board") or []}
    trait_names = {t["name"] for c in comps for t in c.get("traits") or []}
    parts = []
    for k in kws:
        parts += _expand_kw(k, unit_names, trait_names)

    def _rank(c):
        carry = c.get("carry") or ""
        pri = 0 if any(p and (p == carry or p in carry) for p in parts) else 1
        # 国服优先，其次主C命中，再看登场率与均名
        return (0 if not c.get("_foreign") else 1, pri,
                -(c.get("useRate") or 0), c.get("avg") or 99)

    hits.sort(key=_rank)
    c = hits[0]
    out = _render_one(comps, c, date)
    print("详细阵容图:", out)
    print("  %s　均名 %.2f　前四 %.1f%%　登顶 %.1f%%　登场 %.1f%%"
          % (c["name"], c["avg"], c["top4"] * 100, c["win"] * 100, c["useRate"] * 100))
    if len(hits) > 1:
        print("  另有 %d 套匹配：%s" % (len(hits) - 1,
                                    "、".join(h["name"] for h in hits[1:5])))
    return out


# ------------------------------------------------------------------ 随机

def cmd_random(args):
    comps, raw = _comps()
    date = raw.get("date", "")
    # 从热门（登场率前 12）里随机
    hot = sorted(comps, key=lambda c: (-c["useRate"], c["avg"]))[:12]
    if not hot:
        print("没有可用的国服阵容，请先运行 python fetch_detail.py 35")
        return None
    c = random.choice(hot)
    out = _render_one(comps, c, date)
    print("随机阵容:", c["name"])
    print("  均名 %.2f　前四 %.1f%%　登顶 %.1f%%　登场 %.1f%%"
          % (c["avg"], c["top4"] * 100, c["win"] * 100, c["useRate"] * 100))
    print("详细阵容图:", out)
    return out


# ------------------------------------------------------------------ 列表

def cmd_list(args):
    foreign = "--foreign" in args or "外服" in " ".join(args)
    comps, _ = _comps_all()
    dom = [c for c in comps if not c.get("_foreign")]
    fo = [c for c in comps if c.get("_foreign")]
    pool = fo if foreign else dom
    if not pool and not foreign:
        print("没有可用的国服阵容，请先运行 python fetch_detail.py 35")
    for i, c in enumerate(pool):
        tag = "[外服] " if c.get("_foreign") else ""
        print("%2d. %s%-46s 评级 %-2s 均名 %.2f 登顶 %.1f%% 登场 %.1f%%"
              % (i + 1, tag, c["name"][:44], c["tier"] or "--", c["avg"],
                 c["win"] * 100, c["useRate"] * 100))
    if not foreign and fo:
        print("\n另有外服阵容 %d 套：python3 tft.py list --foreign" % len(fo))
    return None


# ------------------------------------------------------------------ 刷新

FETCH_STEPS = [
    ("fetch_tft_meta.py", "腾讯官方阵容榜 + tactics.tools 页面数据"),
    ("fetch_detail.py", "腾讯官方阵容详情（站位/装备/星级/符文/变阵）"),
    ("fetch_multi_sources.py", "tactics.tools API + lolchess.gg + Data Dragon"),
    ("fetch_codex.py", "TFT Codex 钻石及以上七日阵容榜"),
]


def cmd_refresh(args):
    """依次重抓全部数据源，返回抓取及所请求的出图步骤是否成功。"""
    limit = _arg(args, "--limit", 35)
    for script, desc in FETCH_STEPS:
        print(f"\n=== {desc} ({script}) ===", flush=True)
        cmd = [sys.executable, str(BASE / script)]
        if script == "fetch_detail.py":
            cmd.append(str(limit))
        r = subprocess.run(cmd, cwd=str(BASE))
        if r.returncode != 0:
            print(f"!! {script} 失败（退出码 {r.returncode}），已停止刷新")
            return False
    print("\n数据刷新完成")
    if "--images" in args:
        print("\n=== 重出图片 ===")
        winrate = cmd_winrate([])
        hot = cmd_hot(["--n", "12"])
        return bool(winrate and hot)
    return True


# ------------------------------------------------------------------ 静态资料

import re as _re


def _clean(text):
    """清掉腾讯静态数据里的富文本标记。"""
    if not text:
        return ""
    t = str(text)
    t = _re.sub(r"<br\s*/?>", "\n", t)
    t = _re.sub(r"</?row>", "", t)
    t = _re.sub(r"<[^>]+>", "", t)
    scale = {"AP": "法术强度", "AD": "攻击力", "Health": "生命值", "Armor": "护甲",
             "MR": "魔抗", "AS": "攻速", "Crit": "暴击率", "SV": "法术吸血",
             "DR": "伤害减免", "Mana": "法力", "ManaRegen": "法力回复",
             "CritMult": "暴击伤害", "DA": "伤害增幅", "HP": "生命值", "Shield": "护盾"}
    t = _re.sub(r"%i:scale(\w+)%", lambda m: scale.get(m.group(1), ""), t)
    t = _re.sub(r"%i:star%", "★", t)
    t = _re.sub(r"%i:\w+%", "", t)
    t = _re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _static(name):
    import json
    p = BASE / name
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("data") or []


def _equip_recs(unit_name):
    """只使用钻石及以上一档，避免同一场对局跨段位重复计数。"""
    p = BASE / "sources/tactics_tools.json"
    if not p.exists():
        return []
    d = H.load_tactics()
    agg = {}
    for rk in d.get("ranks") or []:
        if rk.get("rank_key") != 1:
            continue
        for c in ((rk.get("comps") or {}).get("comps") or []):
            for it in c.get("items") or []:
                if it.get("unit") != unit_name:
                    continue
                key = it.get("item")
                rec = agg.setdefault(key, {"count": 0, "top4": 0})
                rec["count"] += it.get("count") or 0
                rec["top4"] += it.get("top4") or 0
    rows = sorted(agg.items(), key=lambda kv: -kv[1]["count"])[:3]
    return [(k, v["top4"] / v["count"] * 100 if v["count"] else 0) for k, v in rows]


def cmd_info(args):
    """棋子 / 羁绊 / 装备 的效果与技能查询。"""
    if not args:
        print("用法: python3 tft.py info 国风 / 霞 / 无尽之刃")
        return None
    kw = _alias_kw(args[0].strip())
    hit = False

    # 1) 羁绊（种族 + 职业）
    for fname, label in [("race.js", "羁绊"), ("job.js", "职业")]:
        pool = _static(fname)
        exact = [t for t in pool if (t.get("name") or "") == kw]
        for t in (exact or [x for x in pool if kw in (x.get("name") or "")]):
            if not (t.get("name") or ""):
                continue
            hit = True
            print(f"【{t['name']}】（{label}）")
            _intro = _clean(t.get("introduce"))
            if _intro:
                print(_intro)
            levels = t.get("level") or {}
            if levels:
                print("\n档位效果：")
                for lv in sorted(levels, key=lambda x: int(x)):
                    txt = _clean(levels[lv])
                    txt = _re.sub(r"^\s*[（(]\s*%s\s*[)）]\s*" % lv, "", txt)
                    print(f"  ({lv}) {txt}")
            members = [c["displayName"] for c in _static("chess.js")
                       if kw in (c.get("races") or "") or kw in (c.get("jobs") or "")]
            if members:
                print("\n相关棋子：" + "、".join(members))
            print()

    # 2) 棋子
    for c in _static("chess.js"):
        if kw not in (c.get("displayName") or ""):
            continue
        hit = True
        _is_summon = (not (c.get("races") or "").strip()
                      and not (c.get("jobs") or "").strip())
        print(f"【{c['displayName']}】{c.get('price')}费 {c.get('chessRole') or ''}"
              + ("（召唤物/特殊单位）" if _is_summon else ""))
        if not _is_summon:
            print(f"羁绊：{c.get('races') or '—'} / {c.get('jobs') or '—'}")
        print(f"技能：{c.get('skillName')}（{c.get('skillType')}）")
        print(_clean(c.get("skillIntroduce")))
        _life = str(c.get("lifeData") or c.get("life") or "")
        if not _is_summon and _life.replace("0", "").replace("/", "").strip():
            print(f"属性：生命 {_life}  攻击 {c.get('attackData') or c.get('attack')}"
                  f"  护甲 {c.get('armor')}  魔抗 {c.get('spellBlock')}"
                  f"  攻速 {c.get('attackSpeed')}  射程 {c.get('attackRange')}"
                  f"  法力 {c.get('startMagic')}/{c.get('magic')}")
        recs = _equip_recs(c["displayName"])
        if recs:
            print("外服钻石及以上常见出装：" + "、".join(f"{n}（前四 {r:.0f}%）" for n, r in recs))
        print()

    # 3) 装备（先精确匹配，没有再模糊匹配）
    equips = _static("equip.js")
    exact = [e for e in equips if (e.get("name") or "") == kw]
    pool = exact or [e for e in equips if kw in (e.get("name") or "")]
    for e in pool:
        if not (e.get("name") or ""):
            continue
        hit = True
        print(f"【{e['name']}】")
        print(_clean(e.get("effect")))
        comp = e.get("formula") or ""
        if comp and "Component" in comp:
            parts = []
            for cid in comp.split(","):
                cid = cid.strip()
                for it in _static("equip.js"):
                    if it.get("englishName") == cid or it.get("TFTID") == cid:
                        parts.append(it.get("name"))
                        break
                else:
                    parts.append(cid.replace("DA_Component_", ""))
            print("合成：" + " + ".join(parts))
        print()

    if not hit:
        print(f"没找到「{kw}」，试试完整名字：国风 / 霞 / 无尽之刃")
    return None


# ------------------------------------------------------------------ 效果卡片图

CARD_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#fff8fa;font-family:"Noto Sans CJK SC","Source Han Sans SC",
 "Microsoft YaHei",sans-serif;color:#4a3b40;padding:20px}
.card{overflow:hidden;background:linear-gradient(160deg,#fffdfe,#fff1f5);border:1px solid #f3d3dc;
 border-radius:24px;padding:32px 36px 34px;box-shadow:0 10px 30px rgba(214,140,160,.14)}
.head{display:flex;align-items:center;gap:18px}
.head .ic{width:74px;height:74px;border-radius:20px;background:#e08fa6;padding:13px;
 object-fit:contain;box-shadow:0 4px 12px rgba(200,120,145,.25)}
.ic2{width:76px;height:76px;border-radius:20px;background:#fff;padding:8px;
 border:1px solid #f5dbe2;object-fit:contain}
h1{font-size:32px;line-height:1.3;letter-spacing:.5px}
.sub{font-size:14px;color:#a98a93;margin-top:8px;letter-spacing:.5px}
.tag{display:inline-block;font-size:13px;color:#c9768f;background:#fde9ef;
 border-radius:999px;padding:3px 12px;margin-left:10px;vertical-align:6px}
.desc{font-size:18px;line-height:1.95;margin:24px 0 8px;white-space:pre-wrap;
 letter-spacing:.2px}
.lv{margin-top:16px;display:flex;flex-direction:column;gap:12px}
.lv div{background:#fff;border:1px solid #f6dfe6;border-left:5px solid #eda6b9;
 border-radius:12px;padding:14px 18px;font-size:17px;line-height:1.85}
.lv b{color:#c9768f;margin-right:8px}
.sec{margin-top:28px;font-size:14px;color:#b08d97;letter-spacing:3px}
.units{display:grid;grid-template-columns:repeat(4,1fr);gap:18px 12px;margin-top:16px}
.u{width:100%;text-align:center}
.u img{width:76px;height:76px;border-radius:16px;object-fit:cover;
 background:#fff;border:1px solid #f3d3dc;display:block;margin:0 auto 8px}
.u span{font-size:14px;display:block;line-height:1.5}
.u .cost{font-size:12px;color:#b08d97}
.row{display:flex;gap:22px;margin-top:8px}
.portrait{width:168px;height:168px;border-radius:20px;object-fit:cover;
 border:2px solid #f3d3dc;background:#fff}
.info{flex:1}
.kv{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:18px}
.kv div{background:#fff;border:1px solid #f6dfe6;border-radius:12px;padding:11px 14px;
 font-size:15px;line-height:1.5}
.kv b{display:block;font-size:12px;color:#b08d97;font-weight:400;margin-bottom:4px}
.skill{background:#fff;border:1px solid #f6dfe6;border-radius:14px;padding:16px 18px;
 margin-top:16px;font-size:16px;line-height:1.9}
.skill .sn{color:#c9768f;font-weight:600;margin-right:8px}
.eqs{display:flex;flex-wrap:wrap;gap:12px;margin-top:14px}
.craft{display:flex;align-items:center;gap:14px}
.mat{display:flex;align-items:center;gap:10px}
.mat img{width:46px;height:46px;border-radius:10px;background:#fff5f8;
 border:1px solid #f3d3dc;padding:3px;object-fit:contain}
.plus{font-size:22px;color:#c9768f}
.eq{background:#fff;border:1px solid #f6dfe6;border-radius:12px;padding:8px 14px;
 display:flex;align-items:center;gap:8px;font-size:14px;white-space:nowrap}
.eq img{width:34px;height:34px;border-radius:8px;background:#fff5f8}
.foot{margin-top:26px;font-size:12px;color:#c3a7ae;text-align:right;letter-spacing:.5px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.chip{display:flex;align-items:center;gap:6px;background:#fff;border:1px solid #f6dfe6;
 border-radius:999px;padding:4px 12px 4px 6px;font-size:14px}
.chip img{width:26px;height:26px;object-fit:contain;background:#e79ab0;border-radius:8px;
 padding:2px;filter:brightness(1.02)}
"""


def _card_page(body, width=780):
    return ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<style>%s</style></head><body style='width:%dpx'>%s</body></html>"
            % (CARD_CSS, width, body + f'<div class="foot">程序 {APP_VERSION}</div>'))


def cmd_pic(args):
    """生成羁绊/棋子/装备的效果卡片图。"""
    import json
    if not args:
        print("用法: python3 tft.py pic 国风 / 霞 / 无尽之刃")
        return None
    kw = _alias_kw(args[0].strip())
    date = ""
    ex = BASE / "sources/qq_official_extra.json"
    if ex.exists():
        date = json.loads(ex.read_text(encoding="utf-8")).get("date") or ""
    body, name = None, kw

    # 羁绊
    for fname, label in (("race.js", "羁绊"), ("job.js", "职业")):
        pool = _static(fname)
        hit = [t for t in pool if (t.get("name") or "") == kw] or \
              [t for t in pool if kw in (t.get("name") or "")]
        if not hit:
            continue
        t = hit[0]
        name = t["name"]
        def _lv_row(lv, txt):
            txt = _clean(txt)
            txt = _re.sub(r"^\s*[（(]\s*%s\s*[)）]\s*" % lv, "", txt)
            return '<div><b>(%s)</b>%s</div>' % (lv, txt)
        lvs = "".join(_lv_row(lv, txt)
                      for lv, txt in sorted((t.get("level") or {}).items(), key=lambda x: int(x[0])))
        members = [c for c in _static("chess.js")
                   if kw in (c.get("races") or "") or kw in (c.get("jobs") or "")]
        members.sort(key=lambda c: int(c.get("price") or 0))
        units = "".join(
            '<div class="u"><img src="https://game.gtimg.cn/images/lol/act/img/tft/champions/%s">'
            '<span>%s</span><span class="cost">%s费</span></div>'
            % (c.get("name"), c.get("displayName"), c.get("price")) for c in members)
        body = ('<div class="card"><div class="head"><img class="ic" src="%s">'
                '<div><h1>%s<span class="tag">%s</span></h1>'
                '<div class="sub">云顶之弈 S19 · 数据 %s</div></div></div>'
                '<div class="desc">%s</div><div class="lv">%s</div>%s<div class="foot">'
                '数据来源：腾讯官方云顶之弈</div></div>'
                % (t.get("imagePath") or "", name, label, date, _clean(t.get("introduce")), lvs,
                   ('<div class="sec">相关棋子</div><div class="units">%s</div>' % units) if units else ""))
        break

    # 棋子
    if not body:
        for c in _static("chess.js"):
            if kw not in (c.get("displayName") or ""):
                continue
            name = c["displayName"]
            chips = ""
            for nm in (c.get("races") or "").split(",") + (c.get("jobs") or "").split(","):
                nm = nm.strip()
                if not nm:
                    continue
                icon = ""
                for f in ("race.js", "job.js"):
                    for t in _static(f):
                        if t.get("name") == nm:
                            icon = t.get("imagePath") or ""
                chips += '<div class="chip"><img src="%s">%s</div>' % (icon, nm)
            recs = _equip_recs(name)
            eqs = ""
            for rn, rr in recs:
                icon = ""
                for e in _static("equip.js"):
                    if e.get("name") == rn:
                        icon = e.get("imagePath") or ""
                eqs += '<div class="eq"><img src="%s">%s · 前四 %.0f%%</div>' % (icon, rn, rr)
            body = ('<div class="card"><div class="row">'
                    '<img class="portrait" src="https://game.gtimg.cn/images/lol/act/img/tft/champions/%s">'
                    '<div class="info"><h1>%s<span class="tag">%s费 %s</span></h1>'
                    '<div class="chips">%s</div>'
                    '<div class="skill"><span class="sn">%s（%s）</span>%s</div>'
                    '<div class="kv">'
                    '<div><b>生命</b>%s</div><div><b>攻击</b>%s</div>'
                    '<div><b>护甲 / 魔抗</b>%s / %s</div>'
                    '<div><b>攻速</b>%s</div><div><b>射程</b>%s</div>'
                    '<div><b>法力</b>%s / %s</div></div>'
                    '%s</div></div><div class="foot">云顶之弈 S19 · 数据 %s</div></div>'
                    % (c.get("name"), name, c.get("price"), c.get("chessRole") or "", chips,
                       c.get("skillName"), c.get("skillType"), _clean(c.get("skillIntroduce")),
                       c.get("lifeData") or c.get("life"), c.get("attackData") or c.get("attack"),
                       c.get("armor"), c.get("spellBlock"), c.get("attackSpeed"),
                       c.get("attackRange"), c.get("startMagic"), c.get("magic"),
                       ('<div class="sec">常见出装</div><div class="eqs">%s</div>' % eqs) if eqs else "",
                       date))
            break

    # 装备
    if not body:
        equips = _static("equip.js")
        hit = [e for e in equips if (e.get("name") or "") == kw] or \
              [e for e in equips if kw in (e.get("name") or "")]
        if hit:
            e = hit[0]
            name = e["name"]
            parts = []
            for cid in (e.get("formula") or "").split(","):
                cid = cid.strip()
                if not cid:
                    continue
                for it in equips:
                    if it.get("englishName") == cid:
                        parts.append((it.get("name"), it.get("imagePath") or ""))
                        break
            comp = ""
            if parts:
                items_html = '<span class="plus">+</span>'.join(
                    '<span class="mat"><img src="%s">%s</span>' % (img, nm)
                    for nm, img in parts)
                comp = ('<div class="sec">合成</div><div class="lv">'
                        '<div class="craft">%s</div></div>' % items_html)
            body = ('<div class="card"><div class="head">'
                    '<img class="ic2" src="%s">'
                    '<div><h1>%s</h1><div class="sub">云顶之弈 S19 装备</div></div></div>'
                    '<div class="desc">%s</div>%s<div class="foot">数据来源：腾讯官方云顶之弈</div></div>'
                    % (e.get("imagePath") or "", name, _clean(e.get("effect")), comp))

    if not body:
        print(f"没找到「{kw}」的卡片，试试：国风 / 霞 / 无尽之刃")
        return None

    outdir = BASE / "cards_info"
    outdir.mkdir(exist_ok=True)
    out = outdir / ("%s.png" % M.safe(name))
    M.render_png(_card_page(body), out, 820, 1500)
    print("效果图:", out)
    return out


# ------------------------------------------------------------------ 攻略

def _name_maps():
    import json
    chess = {}
    for c in _static("chess.js"):
        for k in (c.get("TFTID"), c.get("hero_EN_name"), c.get("name")):
            if k:
                chess[str(k)] = c
    equip = {}
    for e in _static("equip.js"):
        for k in (e.get("englishName"), e.get("TFTID"), e.get("equipId")):
            if k:
                equip[str(k)] = e
    trait = {}
    for f in ("race.js", "job.js"):
        for t in _static(f):
            for k in (t.get("characterid"), t.get("traitId"), t.get("TFTID")):
                if k:
                    trait[str(k)] = t.get("name")
    aug = {}
    p = BASE / "sources/ddragon_augments_zh.json"
    if p.exists():
        aug = json.loads(p.read_text(encoding="utf-8")).get("data") or {}
    return chess, equip, trait, aug


def _guide_foreign(c, others):
    """外服阵容的文本攻略。"""
    print(f"【{c['name']}】（外服 tactics.tools，Master+~Platinum+）")
    print("均名 %.2f  前四 %.1f%%  登顶 %.1f%%  样本 %d 局"
          % (c.get("avg") or 0, (c.get("top4") or 0) * 100,
             (c.get("win") or 0) * 100, c.get("useNum") or 0))
    board = sorted(c.get("board") or [], key=lambda u: -u.get("cost", 0))
    if board:
        print("\n阵容：" + "、".join(
            f"{u['name']}({u['cost']}费)" + ("★3" if u.get("star") >= 3 else "")
            for u in board))
    print("主C：%s" % c.get("carry"))
    em = [e.get("name") for e in c.get("equipMain") or []]
    if em:
        print("主C装备：" + "、".join(em))
    if c.get("assistName"):
        print("副C：%s" % c["assistName"])
        ea = [e.get("name") for e in c.get("equipAssist") or []]
        if ea:
            print("副C装备：" + "、".join(ea))
    augs = c.get("augments") or []
    if augs:
        src = "（%s）" % c["augSource"] if c.get("augSource") else ""
        print("推荐海克斯：" + "、".join(a.get("name") for a in augs) + src)
    keys = c.get("keys") or []
    if keys:
        print("关键棋子：" + "、".join(
            f"{k['name']}(3星率 {(k.get('s3') or 0)*100:.0f}%)" for k in keys[:4]))
    print("\n站位为按射程自动排布的示意站位，详细图：python3 tft.py detail %s"
          % c.get("carry"))
    if others:
        print("另有匹配：" + "、".join(x["name"] for x in others))


def cmd_guide(args):
    """阵容攻略文本：组成 / 装备 / 海克斯 / 节奏 / 站位。"""
    import json
    p = BASE / "qq_official_s19_detail.json"
    if not p.exists():
        print("没有官方阵容数据，先跑 python3 tft.py refresh")
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    comps = d.get("comps") or []
    chess, equip, trait, aug = _name_maps()

    def comp_title(c):
        raw = (c.get("rank") or {}).get("main_traits") or []
        names = []
        for it in raw:
            tid = it.get("trait_id") if isinstance(it, dict) else it
            nm = trait.get(str(tid))
            if nm:
                names.append(nm)
        core = chess.get((c.get("rank") or {}).get("lineup", {}).get("main_c_chess_id"), {})
        core_name = core.get("displayName") or ""
        return " / ".join(names) + (" · " + core_name if core_name else "")

    kw = _alias_kw(args[0].strip()) if args else ""
    if not kw:
        rows = sorted(comps, key=lambda c: float((c.get("rank") or {}).get("avg_rank") or 99))
        print("当前强势阵容（按均名）：")
        for i, c in enumerate(rows[:10], 1):
            rk = c.get("rank") or {}
            print("  %2d. %-40s 评级 %s 均名 %s" % (i, comp_title(c)[:38], rk.get("tier") or "--", rk.get("avg_rank")))
        print("\n用法：python3 tft.py guide 霞")
        return None
    cands = []
    for c in comps:
        title = comp_title(c)
        names_in_comp = []
        for cid in ((c.get("rank") or {}).get("lineup") or {}).get("chess_ids") or []:
            u = chess.get(str(cid))
            if u:
                names_in_comp.append(u.get("displayName") or "")
        if kw and kw not in title and kw not in "".join(names_in_comp) \
                and kw not in json.dumps(c.get("rank", {}).get("lineup", {}), ensure_ascii=False):
            continue
        cands.append((c, title))
    if not cands:
        # 外服兜底
        fhits = []
        try:
            import make_foreign_images as F
            fhits = _match(F.build_comps(), [kw])
        except Exception:
            pass
        if fhits:
            fhits.sort(key=lambda c: (-(c.get("useRate") or 0), c.get("avg") or 99))
            _guide_foreign(fhits[0], fhits[1:5])
            return None
        print(f"没找到「{kw}」的阵容。可用 python3 tft.py list 看名字")
        return None
    cands.sort(key=lambda x: float((x[0].get("rank") or {}).get("avg_rank") or 99))
    c, title = cands[0]
    rk = c.get("rank") or {}
    det = c.get("detail") or {}
    print(f"【{title}】{rk.get('lineup_tag') or ''}")
    ld = det.get("lineup_data") or {}
    if ld.get("top_4_rate"):
        top4 = float(ld.get("top_4_rate") or 0) * 100
        top1 = float(ld.get("top_1_rate") or 0) * 100
        sample = ld.get("use_num") or rk.get("comp_s")
    else:
        n = max(int(rk.get("comp_s") or 1), 1)
        top4 = float(rk.get("top4_cnt") or 0) / n * 100
        top1 = float(rk.get("top1_cnt") or 0) / n * 100
        sample = rk.get("comp_s")
    print("评级 %s  均名 %s  前四 %.1f%%  登顶 %.1f%%  登场 %.1f%%  样本 %s"
          % (rk.get("tier") or "--", rk.get("avg_rank"), top4, top1,
             float(rk.get("comp_rate") or 0) * 100, sample))
    print("数据日期 %s" % (d.get("date") or ""))

    ids = (rk.get("lineup") or {}).get("chess_ids") or []
    units = []
    for cid in ids:
        u = chess.get(cid)
        if u:
            units.append(u)
    units.sort(key=lambda u: -int(u.get("price") or 0))
    if units:
        print("\n阵容：" + "、".join(f"{u['displayName']}({u.get('price')}费)" for u in units))

    core = chess.get((rk.get("lineup") or {}).get("main_c_chess_id"), {})
    if core:
        print("核心：%s —— %s" % (core.get("displayName"), _clean(core.get("skillIntroduce"))[:120]))

    # 装备
    unit_names = {u["displayName"] for u in units}
    lines = []
    for grp in det.get("equip_data") or []:
        for item in (grp.get("list") or [])[:2]:
            info = item.get("info") or {}
            e = equip.get(str(info.get("equip_id")))
            if not e:
                continue
            mine = [b for b in (item.get("list") or [])
                    if chess.get(b.get("chess_id"), {}).get("displayName") in unit_names]
            if not mine:
                continue
            best = sorted(mine, key=lambda x: float(x.get("avg_rank") or 99))[:2]
            who = "、".join(chess.get(b.get("chess_id"), {}).get("displayName", "?") for b in best)
            lines.append(f"{e.get('name')} → {who}")
    normal = [x for x in lines if "纹章" not in x]
    if normal or lines:
        print("\n推荐装备：" + "；".join((normal or lines)[:6]))

    # 海克斯
    augs = []
    for a in (det.get("augment_data") or [])[:5]:
        nm = (aug.get(a.get("rune_id")) or {}).get("name") or "符文名称待核实"
        avg = (a.get("info") or {}).get("avg_rank")
        augs.append(f"{nm}（均名 {float(avg):.2f}）" if avg else str(nm))
    if augs:
        print("\n推荐海克斯：" + "；".join(augs))

    # 等级节奏
    lv = []
    for l in sorted(det.get("level_data") or [], key=lambda x: int(x.get("degree") or 0)):
        info = l.get("info") or {}
        if float(info.get("use_num_percent") or 0) > 0.01:
            lv.append(f"{l.get('degree')}级（占比 {float(info.get('use_num_percent'))*100:.0f}%，均名 {info.get('avg_rank')}）")
    if lv:
        print("\n主要停留等级：" + "；".join(lv))

    # 站位
    grid = [[" " for _ in range(7)] for _ in range(4)]
    for item in (c.get("position") or {}).get("content_pos_data") or []:
        u = chess.get(item.get("chess_id"), {})
        nm = (u.get("displayName") or "")[:2]
        pd = (item.get("position_data") or [{}])[0]
        xy = pd.get("position") or {}
        try:
            x, y = int(xy.get("x")), int(xy.get("y"))
        except (TypeError, ValueError):
            continue
        if 0 <= y < 4 and 0 <= x < 7 and nm:
            grid[y][x] = nm
    if any(ch.strip() for row in grid for ch in row):
        print("\n站位（上→下，前排在上）：")
        for y in range(3, -1, -1):
            if not any(ch.strip() for ch in grid[y]):
                continue
            print("  " + " | ".join(f"{ch:^2}" for ch in grid[y]))
    return None


# ------------------------------------------------------------------ 羁绊

def cmd_trait(args):
    """羁绊查询：各档位强度 + 用它的高胜率阵容。"""
    import json
    if not args:
        print("用法: python3 tft.py trait 国风")
        return None
    kw = _alias_kw(args[0])
    rows = []
    extra = BASE / "sources/qq_official_extra.json"
    if extra.exists():
        d = json.loads(extra.read_text(encoding="utf-8"))
        for t in d.get("trait_rank") or []:
            if kw in (t.get("name") or ""):
                rows.append(t)
    if not rows:
        print(f"没找到羁绊「{kw}」。可用羁绊见 python3 tft.py trait --all")
        return None
    name = rows[0]["name"]
    date = ""
    if extra.exists():
        date = json.loads(extra.read_text(encoding="utf-8")).get("date") or ""
    rows.sort(key=lambda t: int(t.get("level") or 0))
    print(f"【{name}】羁绊档位（官方统计，日期 {date}）")
    for t in rows:
        print("  %s 人：评级 %-2s 前四 %.1f%%  登顶 %.1f%%  均名 %.2f  样本 %s  登场 %.1f%%"
              % (t.get("level"), t.get("tier") or "--",
                 (t.get("top4_rate") or 0) * 100, (t.get("win_rate") or 0) * 100,
                 t.get("avg_rank") or 0, t.get("sample"),
                 (t.get("play_rate") or 0) * 100))

    # 相关阵容：tactics.tools 里带该羁绊的阵容，按均名排序
    tt = BASE / "sources/tactics_tools.json"
    if tt.exists():
        d = H.load_tactics()
        comps, seen = [], set()
        for rk in d.get("ranks") or []:
            for c in ((rk.get("comps") or {}).get("comps") or []):
                if not any(kw in (x.get("name") or "") for x in (c.get("traits") or [])):
                    continue
                nm = c.get("name") or ""
                if nm in seen:
                    continue
                seen.add(nm)
                comps.append(c)
        comps.sort(key=lambda c: c.get("avg_place") or 99)
        top = [c for c in comps if (c.get("count") or 0) >= 300][:5] or comps[:5]
        if top:
            print(f"\n带「{name}」的阵容（按均名排序，前 {len(top)} 套）")
            for i, c in enumerate(top, 1):
                carries = "、".join(x.get("name", "") for x in (c.get("carries") or [])[:2])
                print("  %d. %s" % (i, c.get("name")))
                print("     均名 %.2f  前四 %.1f%%  登顶 %.1f%%  登场 %.1f%%  核心 %s"
                      % (c.get("avg_place") or 0, (c.get("top4_rate") or 0) * 100,
                         (c.get("win_rate") or 0) * 100, (c.get("play_rate") or 0) * 100,
                         carries or "—"))
    print("\n羁绊效果文字描述数据源里没有，只报统计强度；别编效果。")
    return None


# ------------------------------------------------------------------ 更新公告

def cmd_news(args):
    """云顶之弈国服版本更新公告（腾讯官方，联网抓取）。"""
    import urllib.request
    import json as _json
    import re as _re2
    url = ("https://apps.game.qq.com/cmc/cross?serviceId=3&tagids=1983"
           "&limit=5&source=glzx&typeids=1")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    d = _json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    items = (d.get("data") or {}).get("items") or []
    if not items:
        print("公告接口没返回数据，稍后再试")
        return None
    print("云顶之弈国服版本更新公告（腾讯官方）：")
    for it in items[:5]:
        nid = it.get("iNewsId") or it.get("iId")
        print("  %s  %s" % ((it.get("sCreated") or "")[:10], it.get("sTitle")))
        print("    https://lol.qq.com/gicp/news/662/%s.html" % nid)

    # 最新一篇正文摘要
    top = items[0]
    nid = top.get("iNewsId") or top.get("iId")
    try:
        req2 = urllib.request.Request(
            "https://lol.qq.com/gicp/news/662/%s.html" % nid,
            headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req2, timeout=20).read()
        html = raw.decode("gbk", "ignore")
        m = _re2.search(r'<div[^>]*class="article[^"]*"[^>]*>(.*?)<div[^>]*class="art-com',
                        html, _re2.S) or _re2.search(
            r'<div[^>]*class="article[^"]*"[^>]*>(.*)', html, _re2.S)
        if m:
            body = m.group(1)
            body = _re2.sub(r"<script.*?</script>", "", body, flags=_re2.S)
            body = _re2.sub(r"<style.*?</style>", "", body, flags=_re2.S)
            body = _re2.sub(r"<br\s*/?>", "\n", body)
            body = _re2.sub(r"</(p|div|li|h\d)>", "\n", body)
            body = _re2.sub(r"<[^>]+>", "", body)
            body = body.replace("&nbsp;", " ").replace("&mdash;", "—") \
                       .replace("&rarr;", "→").replace("&amp;", "&")
            lines = [l.strip() for l in body.split("\n") if l.strip()]
            print("\n《%s》要点（前 %d 行）：" % (top.get("sTitle"), min(30, len(lines))))
            for l in lines[:30]:
                print("  " + l[:80])
    except Exception as e:
        print("正文抓取失败：%s（链接在上面）" % e)
    return None


# ------------------------------------------------------------------ 状态

def cmd_status(args):
    """看本地数据新鲜度，判断是否需要刷新。"""
    import json
    print(f"程序 {APP_VERSION} · 本地数据版本")
    for f, label in [("qq_official_s19_detail.json", "官方详情"),
                     ("sources/tactics_tools.json", "tactics.tools"),
                     ("sources/lolchess_gg.json", "lolchess.gg"),
                     ("sources/ddragon_static.json", "Data Dragon"),
                     ("sources/tft_codex.json", "TFT Codex")]:
        p = BASE / f
        if not p.exists():
            print(f"  {label:<16} 缺失")
            continue
        mtime = datetime.fromtimestamp(p.stat().st_mtime)
        flag = "  <- 建议刷新" if datetime.now() - mtime > timedelta(days=1) else ""
        snapshot = json.loads(p.read_text(encoding="utf-8"))
        version = snapshot.get("version") or snapshot.get("patch") or "版本未知"
        if label == "tactics.tools":
            version = tactics_version(snapshot)
        elif label == "lolchess.gg":
            version = guide_version(version)
        print(f"  {label:<16} {version} · 文件时间 {mtime:%Y-%m-%d %H:%M} {flag}")
    det = BASE / "qq_official_s19_detail.json"
    if det.exists():
        d = json.loads(det.read_text(encoding="utf-8"))
        print(f"\n官方数据: 版本 {d.get('version')}  统计日期 {d.get('date')}  "
              f"阵容 {len(d.get('comps') or [])} 套")
    return None


CMDS = {"winrate": cmd_winrate, "codex": CX.leaderboard, "hot": cmd_hot, "detail": cmd_detail,
        "random": cmd_random, "list": cmd_list, "refresh": cmd_refresh,
        "info": cmd_info, "pic": cmd_pic, "guide": cmd_guide, "trait": cmd_trait,
        "news": cmd_news, "status": cmd_status}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        print(__doc__)
        return
    try:
        result = CMDS[sys.argv[1]](sys.argv[2:])
    except FileNotFoundError as exc:
        if exc.filename != str(BASE / M.OFFICIAL_DETAIL):
            raise
        sys.exit("缺少国服阵容数据，请先运行 python fetch_detail.py 35")
    if result is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
