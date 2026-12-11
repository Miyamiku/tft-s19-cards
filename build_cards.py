#!/usr/bin/env python3
"""把已抓取的 S19 阵容数据渲染成卡片式 HTML 页面。

数据来自 qq_official_s19_comps.json / tactics_tools_s19_comps.json，
棋子、羁绊、装备的图片地址来自腾讯官方静态数据（chess.js / race.js / job.js / equip.js）。

运行：python build_cards.py  ->  s19_comp_cards.html
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
CHAMP_IMG = "https://game.gtimg.cn/images/lol/act/img/tft/champions/"

ROWS, COLS = 4, 7


def load(name: str):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


def build_maps():
    chess = load("chess.js")["data"]
    by_id = {str(x["TFTID"]): x for x in chess if x.get("TFTID")}
    by_key = {x["hero_EN_name"]: x for x in chess if x.get("hero_EN_name")}

    traits = {}
    for x in load("race.js")["data"] + load("job.js")["data"]:
        tid = str(x.get("TFTID") or x.get("raceId") or x.get("jobId") or "")
        if tid:
            traits[tid] = x
        if x.get("characterid"):
            traits[x["characterid"]] = x

    equip = {x["name"]: x for x in load("equip.js")["data"] if x.get("name")}
    return by_id, by_key, traits, equip


def unit_payload(chess: dict) -> dict:
    return {
        "name": chess.get("displayName"),
        "img": CHAMP_IMG + chess["name"],
        "cost": int(chess.get("price") or 1),
        "range": int(chess.get("attackRange") or 1),
        "role": chess.get("chessRole") or "",
    }


def layout(units: list[dict], carry: str | None) -> list[dict]:
    """按射程把棋子摆到 4x7 六边形棋盘上（示意站位，非官方站位）。

    近战靠前排，远程靠后排，主 C 放最后一排中间。
    """
    melee = [u for u in units if u["range"] <= 2]
    ranged = [u for u in units if u["range"] > 2]

    def split(items, carry_name):
        if carry_name:
            items = sorted(items, key=lambda u: u["name"] != carry_name)
        return items

    melee = split(melee, None)
    ranged = split(ranged, carry)


    slots = {(r, c): None for r in range(ROWS) for c in range(COLS)}
    placed = []

    def fill(items, rows, carry_name=None):
        idx = 0
        for row in rows:
            free = [c for c in range(COLS) if slots[(row, c)] is None]
            take = min(len(free), len(items) - idx)
            if take <= 0:
                continue
            start = (COLS - take) // 2
            cols = list(range(start, start + take))
            chunk = items[idx:idx + take]
            if carry_name:
                # 主 C 放这一行正中
                chunk = [u for u in chunk if u["name"] != carry_name]
                mid = take // 2
                carry_unit = next((u for u in items[idx:idx + take] if u["name"] == carry_name), None)
                if carry_unit:
                    chunk.insert(mid, carry_unit)
            for c, u in zip(cols, chunk):
                slots[(row, c)] = u
                placed.append({**u, "row": row, "col": c})
            idx += take
            if idx >= len(items):
                break
        return idx

    # 前排：近战；后排：远程（主 C 放最后一行正中）
    fill(melee, [0, 1])
    rest_melee = melee[len([p for p in placed if p["range"] <= 2]):]
    if rest_melee:
        fill(rest_melee, [1, 2])

    fill(ranged, [3, 2, 1], carry_name=carry)
    # 兜底：还有剩余就填任何空格
    leftovers = [u for u in units if u["name"] not in {p["name"] for p in placed}]
    if leftovers:
        free = [(r, c) for r in range(ROWS) for c in range(COLS) if slots[(r, c)] is None]
        for u, (r, c) in zip(leftovers, free):
            slots[(r, c)] = u
            placed.append({**u, "row": r, "col": c})
    return placed


def official_cards(data: dict, by_id, traits, equip) -> list[dict]:
    tiers = []
    for tier in data["tiers"]:
        cards = []
        for comp in tier["comps"]:
            units = [unit_payload(by_id[i]) for i in comp["lineup_ids"] if i in by_id]
            carry = comp.get("main_carry")
            board = layout(units, carry)

            def items(names):
                out = []
                for n in names or []:
                    e = equip.get(n)
                    if not e or not e.get("imagePath"):
                        continue
                    out.append({"name": n, "img": e["imagePath"]})
                return out

            cards.append(
                {
                    "rank": comp["rank"],
                    "name": comp["name"],
                    "carry": carry,
                    "carryImg": CHAMP_IMG + by_id[comp["main_carry_id"]]["name"]
                    if comp.get("main_carry_id") in by_id
                    else None,
                    "traits": [
                        {
                            "name": t["name"],
                            "units": t["units"],
                            "img": (traits.get(str(t["trait_id"])) or {}).get("imagePath"),
                        }
                        for t in comp["main_traits"]
                    ],
                    "board": board,
                    "avgRank": comp["avg_rank"],
                    "avgRankDiff": comp["avg_rank_diff"],
                    "top4": comp["top4_rate"],
                    "top4Diff": comp["top4_rate_diff"],
                    "win": comp["win_rate"],
                    "winDiff": comp["win_rate_diff"],
                    "useNum": comp["use_num"],
                    "useRate": comp["use_rate"],
                    "useRateDiff": comp["use_rate_diff"],
                    "items": items(comp["main_carry_items"]),
                    "assistItems": items(comp["assist_carry_items"]),
                    "core": comp["core_chess"][:4],
                }
            )
        tiers.append(
            {
                "key": tier["tier_part"],
                "name": tier["tier_name"],
                "date": tier["data_date"],
                "cards": cards,
            }
        )
    return tiers


def tactics_cards(data: dict, by_key, traits) -> dict:
    cards = []
    for comp in data["comps"]:
        # units 是 (id, star, count, place) 展开的变体，按 id 去重取最高星
        best: dict[str, dict] = {}
        for u in comp["units"]:
            cur = best.get(u["id"])
            if cur is None or u["star"] > cur["star"]:
                best[u["id"]] = u
        picked = sorted(best.values(), key=lambda u: -u["count"])[:9]
        units = []
        for u in picked:
            ch = by_key.get(u["id"])
            if not ch:
                continue
            p = unit_payload(ch)
            p["star"] = u["star"]
            units.append(p)
        carry_names = [by_key[c["id"]]["displayName"] for c in comp["carries"] if c["id"] in by_key]
        board = layout(units, carry_names[0] if carry_names else None)

        seen = {}
        for t in comp["traits"]:
            tr = traits.get(t["id"]) or {}
            name = tr.get("name") or "羁绊名称待核实"
            if name not in seen or t["amount"] > seen[name]["amount"]:
                seen[name] = {
                    "name": name,
                    "amount": t["amount"],
                    "img": tr.get("imagePath"),
                }

        cards.append(
            {
                "rank": comp["rank"],
                "name": " / ".join(carry_names[:2]) or "外服阵容",
                "carry": " & ".join(carry_names[:2]),
                "carryImg": None,
                "traits": [
                    {"name": v["name"], "units": v["amount"], "img": v["img"]}
                    for v in seen.values()
                ],
                "board": board,
                "avgRank": comp["avg_place"],
                "avgRankDiff": None,
                "top4": comp["top4_rate"],
                "top4Diff": None,
                "win": comp["win_rate"],
                "winDiff": None,
                "useNum": comp["games"],
                "useRate": comp["play_rate"],
                "useRateDiff": None,
                "items": [],
                "assistItems": [],
                "core": carry_names[:4],
            }
        )
    return {
        "patch": data["patch"],
        "sample": data["sample_size"],
        "cards": cards,
    }


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>云顶之弈 S19 阵容卡片</title>
<style>
:root{
  --bg:#fdf2f4;
  --panel:#fffafb;
  --line:#f3d8de;
  --ink:#3d2b30;
  --ink-2:#7d6269;
  --ink-3:#b0969c;
  --tile:#ecccd3;
  --tile-hi:#f7dfe4;
  --tile-lo:#dcb3bd;
  --board:#fbeef1;
  --accent:#e2788f;
  --good:#3f8f6b;
  --bad:#d1584f;
  --c1:#9a8f92; --c2:#57a67a; --c3:#4f86c9; --c4:#a666cf; --c5:#e0a23a;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:var(--bg);
  color:var(--ink);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased;
}
.wrap{max-width:1280px;margin:0 auto;padding:28px 24px 64px}

header.top{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-end;justify-content:space-between;margin-bottom:20px}
h1{font-size:24px;margin:0;letter-spacing:.5px}
.sub{color:var(--ink-2);font-size:13px;margin-top:6px}
.sub b{color:var(--ink);font-weight:600}

.tabs{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 6px}
.tab{
  border:1px solid var(--line);background:var(--panel);color:var(--ink-2);
  padding:7px 14px;border-radius:999px;font-size:13px;cursor:pointer;
  font-family:inherit;transition:.15s;
}
.tab:hover{border-color:#e9bcc6;color:var(--ink)}
.tab.on{background:var(--accent);border-color:var(--accent);color:#fff}

.toolbar{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin:10px 0 22px;color:var(--ink-2);font-size:13px}
.toolbar select,.toolbar input{
  font:inherit;color:var(--ink);background:var(--panel);
  border:1px solid var(--line);border-radius:8px;padding:5px 9px;
}
.toolbar input{width:86px}
.note{color:var(--ink-3);font-size:12px}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(424px,1fr));gap:18px}

.card{
  background:var(--panel);border:1px solid var(--line);border-radius:16px;
  padding:16px 16px 14px;display:flex;flex-direction:column;gap:12px;
  box-shadow:0 1px 0 #fff inset,0 8px 22px -16px rgba(190,110,130,.55);
}
.card-head{display:flex;gap:12px;align-items:center}
.rk{
  flex:none;width:38px;height:38px;border-radius:11px;background:#f3c3cd;color:#6d3d49;
  display:grid;place-items:center;font-weight:700;font-size:16px;font-variant-numeric:tabular-nums;
}
.rk.r1{background:var(--accent);color:#fff}
.ttl{min-width:0;flex:1}
.ttl .nm{font-size:15px;font-weight:650;line-height:1.35}
.ttl .mt{color:var(--ink-3);font-size:12px;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.carry-face{
  flex:none;width:44px;height:44px;border-radius:10px;overflow:hidden;
  border:2px solid var(--accent);background:#f7dfe4;
}
.carry-face img{width:100%;height:100%;display:block;object-fit:cover}

.traits{display:flex;flex-wrap:wrap;gap:6px}
.tr{
  display:inline-flex;align-items:center;gap:5px;padding:3px 9px 3px 4px;
  border:1px solid var(--line);border-radius:999px;background:#fdeef1;font-size:12px;
}
.tr img{width:18px;height:18px;display:block}
.tr i{font-style:normal;color:var(--ink-3);font-variant-numeric:tabular-nums}

/* ---------- 六边形棋盘 ---------- */
.board{
  position:relative;background:var(--board);border-radius:12px;
  border:1px solid #f1d3da;padding:14px 12px;
  --w:42px;--h:49px;--gap:3px;
  height:calc(var(--h) + 3 * (var(--h) * .75 + var(--gap)) + 28px);
  overflow:hidden;
}
.board .hex,.board .unit{position:absolute;width:var(--w);height:var(--h)}
.board .hex{
  clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);
  background:linear-gradient(160deg,var(--tile-hi) 0%,var(--tile) 46%,var(--tile-lo) 100%);
}
.board .unit{
  clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);
  background:var(--c1);
}
.board .unit img{
  position:absolute;inset:2px;width:calc(100% - 4px);height:calc(100% - 4px);
  clip-path:polygon(50% 0,100% 25%,100% 75%,50% 100%,0 75%,0 25%);
  object-fit:cover;display:block;background:#f7dfe4;
}
.board .unit.c1{background:var(--c1)} .board .unit.c2{background:var(--c2)}
.board .unit.c3{background:var(--c3)} .board .unit.c4{background:var(--c4)}
.board .unit.c5{background:var(--c5)}
.board .unit.main{background:#e0a13a}
.board .unit .tag{
  position:absolute;left:0;right:0;bottom:5px;text-align:center;
  font-size:10px;line-height:1;color:#fff;text-shadow:0 1px 2px rgba(0,0,0,.85),0 0 3px rgba(0,0,0,.6);
  pointer-events:none;white-space:nowrap;
}
.board .unit .st{
  position:absolute;top:4px;left:0;right:0;text-align:center;
  font-size:9px;line-height:1;color:#ffe9a8;text-shadow:0 1px 2px rgba(0,0,0,.8);
}

/* ---------- 数据 ---------- */
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.st-b{background:#fdeef1;border:1px solid var(--line);border-radius:10px;padding:7px 8px}
.st-b .k{color:var(--ink-3);font-size:11px}
.st-b .v{font-size:17px;font-weight:680;font-variant-numeric:tabular-nums;line-height:1.25}
.st-b .d{font-size:11px;font-variant-numeric:tabular-nums}
.d.up{color:var(--good)} .d.dn{color:var(--bad)} .d.flat{color:var(--ink-3)}
.bar{height:3px;border-radius:2px;background:#f5d9df;margin-top:5px;overflow:hidden}
.bar span{display:block;height:100%;background:var(--accent);border-radius:2px}

.items{display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:12px;color:var(--ink-2)}
.items .lab{color:var(--ink-3)}
.its{display:flex;gap:4px}
.its img{width:26px;height:26px;border-radius:6px;background:#f7dfe4;display:block}

.foot{color:var(--ink-3);font-size:11px;line-height:1.6;border-top:1px dashed var(--line);padding-top:9px}
.empty{padding:60px 0;text-align:center;color:var(--ink-3)}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <div>
      <h1>云顶之弈 S19 阵容卡片</h1>
      <div class="sub" id="sub"></div>
    </div>
  </header>

  <div class="tabs" id="tabs"></div>
  <div class="toolbar">
    <label>排序
      <select id="sort">
        <option value="avg">平均名次（越好越靠前）</option>
        <option value="top4">前四率</option>
        <option value="win">登顶率</option>
        <option value="use">登场数</option>
      </select>
    </label>
    <label>最少登场数 <input id="minUse" type="number" value="0" min="0" step="50"></label>
    <span class="note" id="count"></span>
  </div>

  <div class="grid" id="grid"></div>
  <div class="empty" id="empty" hidden>没有符合条件的阵容</div>

  <div class="foot">
    数据源：腾讯官方云顶之弈主题站（国服排位对局统计）与 tactics.tools（外服统计）。棋子、羁绊、装备图标来自腾讯官方静态资源。<br>
    棋盘站位为按棋子射程自动排布的<b>示意图</b>，并非官方推荐站位；国服与外服口径不同，不能横向比较。
  </div>
</div>

<script>
const DATA = __DATA__;
const ROWS = 4, COLS = 7;

const pct = v => v == null ? '--' : (v * 100).toFixed(1) + '%';
const num = v => v == null ? '--' : v.toLocaleString('zh-CN');

function diffHtml(v, invert, isPct){
  if (v == null || v === 0) return '<span class="d flat">持平</span>';
  const good = invert ? v < 0 : v > 0;
  const txt = isPct ? (Math.abs(v) * 100).toFixed(1) + '%' : Math.abs(v).toFixed(2);
  return `<span class="d ${good ? 'up' : 'dn'}">${good ? '▲' : '▼'} ${txt}</span>`;
}

function boardHtml(card){
  const W = 42, H = 49, GAP = 3;
  const pitchY = H * 0.75 + GAP;
  let html = '';
  for (let r = 0; r < ROWS; r++){
    for (let c = 0; c < COLS; c++){
      const x = c * (W + GAP) + (r % 2 ? (W + GAP) / 2 : 0);
      const y = r * pitchY;
      html += `<div class="hex" style="left:${x}px;top:${y}px"></div>`;
    }
  }
  for (const u of card.board){
    const x = u.col * (W + GAP) + (u.row % 2 ? (W + GAP) / 2 : 0);
    const y = u.row * pitchY;
    const main = u.name === card.carry;
    html += `<div class="unit c${u.cost}${main ? ' main' : ''}" style="left:${x}px;top:${y}px" title="${u.name}">
      <img src="${u.img}" alt="${u.name}" loading="lazy">
      ${u.star ? `<span class="st">${'★'.repeat(Math.min(u.star, 3))}</span>` : ''}
      <span class="tag">${u.name}</span>
    </div>`;
  }
  return `<div class="board">${html}</div>`;
}

function cardHtml(card, i){
  const traits = card.traits.map(t =>
    `<span class="tr">${t.img ? `<img src="${t.img}" alt="">` : ''}${t.name}<i>${t.units ?? ''}</i></span>`
  ).join('');
  const items = card.items.length
    ? `<div class="items"><span class="lab">主 C 装备</span><span class="its">${
        card.items.map(x => `<img src="${x.img}" alt="${x.name}" title="${x.name}" loading="lazy">`).join('')
      }</span></div>` : '';
  const aitems = card.assistItems.length
    ? `<div class="items"><span class="lab">副 C 装备</span><span class="its">${
        card.assistItems.map(x => `<img src="${x.img}" alt="${x.name}" title="${x.name}" loading="lazy">`).join('')
      }</span></div>` : '';
  const top4w = Math.max(0, Math.min(100, (card.top4 || 0) * 100));
  return `<article class="card">
    <div class="card-head">
      <div class="rk${i === 0 ? ' r1' : ''}">${i + 1}</div>
      <div class="ttl">
        <div class="nm">${card.name}</div>
        <div class="mt">主 C：${card.carry || '--'}　·　核心：${(card.core || []).join('、') || '--'}</div>
      </div>
      ${card.carryImg ? `<div class="carry-face"><img src="${card.carryImg}" alt="${card.carry}" loading="lazy"></div>` : ''}
    </div>
    <div class="traits">${traits}</div>
    ${boardHtml(card)}
    <div class="stats">
      <div class="st-b"><div class="k">平均名次</div><div class="v">${card.avgRank.toFixed(2)}</div>${diffHtml(card.avgRankDiff, true, false)}</div>
      <div class="st-b"><div class="k">前四率</div><div class="v">${pct(card.top4)}</div>${diffHtml(card.top4Diff, false, true)}<div class="bar"><span style="width:${top4w}%"></span></div></div>
      <div class="st-b"><div class="k">登顶率</div><div class="v">${pct(card.win)}</div>${diffHtml(card.winDiff, false, true)}</div>
      <div class="st-b"><div class="k">登场数</div><div class="v">${num(card.useNum)}</div><div class="d flat">登场率 ${pct(card.useRate)}</div></div>
    </div>
    ${items}${aitems}
  </article>`;
}

let cur = 1;
const SOURCES = DATA.sources;

function render(){
  const src = SOURCES[cur];
  const sortKey = document.getElementById('sort').value;
  const minUse = Number(document.getElementById('minUse').value || 0);
  let cards = src.cards.filter(c => (c.useNum || 0) >= minUse);
  cards.sort((a, b) => {
    if (sortKey === 'avg') return a.avgRank - b.avgRank;
    if (sortKey === 'top4') return (b.top4 || 0) - (a.top4 || 0);
    if (sortKey === 'win') return (b.win || 0) - (a.win || 0);
    return (b.useNum || 0) - (a.useNum || 0);
  });
  document.getElementById('grid').innerHTML = cards.map(cardHtml).join('');
  document.getElementById('empty').hidden = cards.length > 0;
  document.getElementById('count').textContent = `共 ${cards.length} 套阵容`;
  document.getElementById('sub').innerHTML = src.sub;
}

function init(){
  document.getElementById('tabs').innerHTML = SOURCES.map((s, i) =>
    `<button class="tab${i === 1 ? ' on' : ''}" data-i="${i}">${s.label}</button>`).join('');
  document.getElementById('tabs').addEventListener('click', e => {
    const b = e.target.closest('.tab'); if (!b) return;
    cur = Number(b.dataset.i);
    document.querySelectorAll('.tab').forEach(t => t.classList.toggle('on', t === b));
    render();
  });
  document.getElementById('sort').addEventListener('change', render);
  document.getElementById('minUse').addEventListener('input', render);
  render();
}
init();
</script>
</body>
</html>
"""


def main() -> None:
    by_id, by_key, traits, equip = build_maps()
    official = load("qq_official_s19_comps.json")
    tactics = load("tactics_tools_s19_comps.json")

    tiers = official_cards(official, by_id, traits, equip)
    tac = tactics_cards(tactics, by_key, traits)

    sources = []
    for t in tiers:
        date = t["date"]
        date_str = f"{date[:4]}-{date[4:6]}-{date[6:]}" if date and len(date) == 8 else date
        sources.append(
            {
                "label": f"国服 · {t['name']}",
                "sub": f"数据源 <b>腾讯官方云顶主题站</b>　·　对局日期 <b>{date_str}</b>　·　赛季 <b>{official['season']}</b>（国服版本 {official['game_version']}）",
                "cards": t["cards"],
            }
        )
    sources.append(
        {
            "label": "外服 · tactics.tools",
            "sub": f"数据源 <b>tactics.tools</b>　·　Patch <b>{tac['patch']}</b>　·　样本 <b>{tac['sample']:,}</b> 局",
            "cards": tac["cards"],
        }
    )

    payload = {
        "sources": sources,
    }
    html = HTML.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    out = BASE / "s19_comp_cards.html"
    out.write_text(html, encoding="utf-8")
    print("输出:", out)
    for s in sources:
        print(f"  {s['label']}: {len(s['cards'])} 套")


if __name__ == "__main__":
    main()
