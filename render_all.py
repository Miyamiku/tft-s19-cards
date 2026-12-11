#!/usr/bin/env python3
"""批量渲染全部阵容的详细图（供 QQ 机器人按需取用）。"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tft

comps, raw = tft._comps()
date = raw.get("date", "")
print(f"共 {len(comps)} 套阵容，开始渲染...")
ok = 0
for i, c in enumerate(comps):
    try:
        out = tft._render_one(comps, c, date)
        ok += 1
        print(f"[{i+1}/{len(comps)}] {out.name}")
    except Exception as e:
        print(f"[{i+1}] 失败 {c['name']}: {e}")
print(f"完成 {ok}/{len(comps)}")
