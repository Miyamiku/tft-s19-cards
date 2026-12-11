"""读取 TFT Codex 公布的 S19 Diamond+ 七日阵容表。"""
import json
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile

from fetch_multi_sources import Maps, OUT, http

URL = "https://tftcodex.com/comps/"
CACHE = OUT / "tft_codex.json"


def plain(fragment):
    return unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse(page):
    sample = re.search(r'<p class="sample">(.*?)</p>', page, re.S)
    if not sample:
        raise ValueError("找不到 TFT Codex 样本说明")
    note = plain(sample[1])
    metadata = re.search(r"Data period: (.*?) · ranked games, last 7 days, Diamond\+ · Patch (19\.[\w.]+) · ([\d,]+) comps graded", note)
    generated = re.search(r'data-generated="([^"]+)"', sample[1])
    if not metadata or not generated:
        raise ValueError("赛季、段位、日期或统计窗口无法确认")
    datetime.fromisoformat(generated[1].replace("Z", "+00:00"))
    diamond = re.search(r'<div class="tgroup slice" data-slice="dp">(.*?)(?=<div class="tgroup slice" data-slice="all"|$)', page, re.S)
    if not diamond:
        raise ValueError("钻石分段表缺失")
    rows = []
    for card in re.findall(r'<article class="sc"[^>]*>(.*?)</article>', diamond[1], re.S):
        fields = dict(re.findall(r"<i>([^<]+)</i><b>([^<]+)</b>", card))
        tier = re.search(r'<span class="tier [SABCD]">([SABCD])</span>', card)
        if not tier:
            raise ValueError("卡片分级缺失")
        rows.append(parse_row(tier[1], card, fields))
    for tier, table in re.findall(r'<table\b[^>]*\bid="d([SABCD])"[^>]*>(.*?)</table>', diamond[1], re.S):
        headers = [plain(h) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", table, re.S)]
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
            if cells:
                fields = dict(zip(headers, cells, strict=True))
                rows.append(parse_row(tier, fields["Board"], fields))
    if not rows or len(rows) != int(metadata[3].replace(",", "")):
        raise ValueError("解析数量与网站公布的分级阵容数不一致")
    return dict(source=URL, patch=metadata[2], bracket="Diamond+", period=metadata[1],
                generated_at=generated[1], comps=rows)


def parse_row(tier, board, fields):
    units = []
    primary = re.search(r'<p class="cry">Carry:\s*([^·<]+)', board)
    carry_id = None
    for img in re.findall(r"<img\b[^>]*>", board):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', img))
        if attrs.get("src", "").startswith("/img/units/") and attrs.get("width") == "40":
            key = Path(attrs["src"].split("?")[0]).stem
            units.append(key)
            if primary and unescape(attrs.get("alt", "")) == plain(primary[1]):
                carry_id = key

    def rate(key):
        value = plain(fields[key])
        if not value.endswith("%"):
            raise ValueError(f"未知百分比格式 {value}")
        return float(value[:-1])

    avg = float(plain(fields["Avg Place"]).lstrip("#"))
    count = int(plain(fields["Games"]).replace(",", ""))
    top4 = rate("Top 4 %")
    win = rate("Win %") if "Win %" in fields else None
    if not units or not (count > 0 and 1 <= avg <= 8 and 0 <= top4 <= 100):
        raise ValueError("榜单记录无效")
    if win is not None and not 0 <= win <= top4:
        raise ValueError("榜单登顶率无效")
    return dict(tier=tier, units=units, carry_id=carry_id, samples=count, avg=avg, top4_pct=top4, win_pct=win)


def match(ids, rows, carry_id=None):
    units = {str(k).lower().replace("_", "-") for k in ids}
    carry = (carry_id or "").lower().replace("_", "-")
    candidates = []
    for row in rows:
        if carry and row.get("carry_id") and carry != row["carry_id"]:
            continue
        board = set(row["units"])
        score = len(units & board) / len(units | board)
        if score >= 0.7:
            candidates.append((score, row))
    candidates.sort(key=lambda x: -x[0])
    if candidates and (len(candidates) == 1 or candidates[0][0] > candidates[1][0]):
        return candidates[0][1]


def refresh():
    data = parse(http(URL, timeout=25, retries=2))
    CACHE.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=CACHE.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CACHE)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"TFT Codex · {data['patch']} · {data['period']} · {len(data['comps'])} 套")


def leaderboard(args):
    if not CACHE.is_file():
        print("缺少外服对照榜，请运行 python fetch_codex.py")
        return False
    data = json.loads(CACHE.read_text(encoding="utf-8"))
    maps = Maps()
    print(f"TFT Codex 钻石及以上 · 补丁 {data['patch']} · 七日窗口 {data['period']}")
    for row in data["comps"]:
        names = [maps.unit_name(uid.replace("-", "_")) for uid in row["units"]]
        win = "未公布" if row["win_pct"] is None else f"{row['win_pct']:.1f}%"
        carry = maps.unit_name(row["carry_id"].replace("-", "_")) if row.get("carry_id") else None
        print(f"{row['tier']}级　均名 {row['avg']:.2f}　前四 {row['top4_pct']:.1f}%　"
              f"登顶 {win}　样本 {row['samples']:,}　" + (f"主C {carry}　" if carry else "") + "、".join(names))


if __name__ == "__main__":
    refresh()
