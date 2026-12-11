# 云顶之弈 S19 阵容图生成器

从腾讯官方云顶主题站（国服）+ tactics.tools + lolchess.gg + Riot Data Dragon 抓取数据，
生成可直接分享的浅樱色 PNG。

## 快速开始

完整项目包含国服和外服数据快照。安装依赖后即可使用包内数据。运行 `python tft.py status` 查看程序版本、各来源的数据版本和文件时间。

```bash
python -m pip install -r requirements.txt
python tft.py status
```

```bash
python tft.py winrate          # 胜率榜一图流
python tft.py winrate --min 200 --sort top4  # 前四率榜，至少 200 个样本
python tft.py winrate --rank diamond --min 50  # 外服钻石及以上登顶率榜
python tft.py codex            # 查看外服钻石及以上七日榜，棋子使用国服名称
python fetch_codex.py          # 单独刷新 TFT Codex
python tft.py hot --n 12       # 热门阵容一图流（12 套）
python tft.py detail 薇恩      # 指定阵容的详细图
python tft.py random           # 随机抽一套热门阵容的详细图
python tft.py list             # 列出全部可用阵容
python tft.py status           # 查看本地数据新鲜度
python tft.py refresh --images # 重抓全部数据源并重出图片
```

## 每日自动抓取

定时逻辑在项目代码里（`daily_fetch.py`），不依赖任何外部平台。

```bash
python daily_fetch.py --install      # 注册为 Windows 计划任务，每天 12:00 执行
python daily_fetch.py --status       # 查看计划任务状态与下次运行时间
python daily_fetch.py --uninstall    # 移除计划任务
python daily_fetch.py --once         # 立即执行一次（计划任务调用的就是这条）
python daily_fetch.py --time 09:30 --install   # 改执行时刻
python daily_fetch.py                # 前台常驻模式（无计划任务权限时用）
```

注册后电脑开机即自动运行，不需要保持终端打开。
执行日志追加在 `daily_fetch.log`。

实现说明：`--install` 用 PowerShell 的 `Register-ScheduledTask` 注册，
不用 `schtasks.exe`（后者常被安全策略拦截）。

## 依赖

- Python 3.10+（`from __future__ import annotations` + `X | None` 语法）
- Pillow（裁边用）：`pip install -r requirements.txt`
- Chrome 或 Edge（无头截图）
- 其余全部用标准库，无 API key

## 指令产出

| 指令 | 产出 | 说明 |
|---|---|---|
| `winrate` | `胜率榜_S19.png` | 按登顶率排序，带外服对比列 |
| winrate --sort top4 | 前四率榜_S19.png | 按前四率的 Wilson 下界排序 |
| winrate --rank diamond | 胜率榜_S19_diamond.png | 可选 master、diamond、emerald、platinum |
| hot | 单页为 `热门阵容图_S19.png`，多页带 `_p1`、`_p2` 等后缀 | 默认每页 6 套，使用 `--per` 调整 |
| `detail` | `cards/NN_阵容名.png` | 单套详细图，含过渡变阵 |
| `random` | `cards/NN_阵容名.png` | 从登场率前 12 里随机 |

## 数据源

| 源 | 用途 | 文件 |
|---|---|---|
| 腾讯官方云顶主题站 | 国服阵容榜、站位、装备、星级、符文、变阵 | `qq_official_s19_detail.json` |
| 腾讯官方扩展维度 | 棋子榜/装备榜/羁绊榜/双装备/三装备/对局概览 | `sources/qq_official_extra.json` |
| tactics.tools API | 外服 Master+/Diamond+/Emerald+/Platinum+ 四档 | `sources/tactics_tools.json` |
| lolchess.gg | 官方缺详情时的星级/出装/符文兜底 | `sources/lolchess_gg.json` |
| TFT Codex | 外服钻石及以上七日阵容榜 | sources/tft_codex.json |
| Riot Data Dragon | 棋子/装备/羁绊静态数据 | `sources/ddragon_static.json` |

## 关键口径

### 如何判断一个来源能回答什么问题

| 来源 | 适合回答的问题 | 采用依据与限制 |
|---|---|---|
| [腾讯云顶之弈主题站](https://lol.qq.com/tft/) | 国服名称、国服指定日期的阵容表现 | 国服主榜采用主题站的阵容计数。统计对象是接口选出的成型阵容；登顶率描述进入该样本后的表现，不能据此推算开局硬玩某套的成功率。 |
| [Riot Data Dragon](https://developer.riotgames.com/docs/tft) | 游戏 ID、简中静态资料 | Riot 发布，可能晚于补丁更新。国服图鉴优先，缺项才按同一 ID 查官方简中。 |
| [tactics.tools](https://tactics.tools/team-compositions) | 同补丁、同段位的外服均名、登顶率 | 第三方统计站，页面可核对段位、补丁、核心棋子和变阵。主榜采用钻石及以上一档作为对照，各段位样本可能重叠。 |
| [LoLCHESS](https://lolchess.gg/meta) | 站位、推荐装备和强化符文 | 本程序读取攻略阵容。攻略分级属于推荐意见，未附对局计数的推荐不参与胜率排序。 |
| [TFT Codex](https://tftcodex.com/about/) | 另一种阵容归类下的外服表现 | 该站披露其通过 Riot 对局接口抽样，并按终局棋子聚类。段位有时取自发现该局的玩家；补丁初期窗口可能跨版本。显示该站分级、时间窗和逐行样本，样本单位为玩家终局棋盘。 |

第三方来源的采纳依据是能否复核样本、指标和版本。站点之间可能收录相同对局，榜单分别显示各站结果。没有可核查的玩家认可率或市场份额数据。

登顶率榜与前四率榜分别按对应指标的 Wilson 95% 下界排序，图中同时显示原始比率和下界。前四计数超过样本数的记录不进入前四率榜。tactics.tools 按原始阵容棋子 ID 集合的交并比达到 60% 才对照；Codex 的门槛为 70%，最佳匹配并列时留空。匹配表示阵容相似，不能据此认定玩法完全一致。

外服棋子、羁绊和装备使用腾讯 S19 图鉴名称，保留国服正式写法（如 K/DA）。LoLCHESS 符文先按该站的 S19 对照表取得游戏 ID，再查国服图鉴或 Riot 简体中文表。没有可靠映射时省略该推荐或标为待核实。

两项外服对照都要求最佳匹配唯一。tactics.tools 提供核心棋子时，国服主 C 必须出现在其前两名核心中；Codex 标明主 C 时，两边主 C 必须一致。例如 LoLCHESS 站点键 `Staffsmith` 对应游戏键 `DA_StaffSmith1`，国服名称是「杖之工匠」；另一游戏键 `DA_Staffsmith` 才是「杖之工匠 II」。

**胜率榜必须加样本门槛。** 官方榜尾部会混入样本仅 20–30 局的阵容，登顶率能到 85%，
纯属小样本噪声。默认 `--min 50` 过滤，并按 **Wilson 置信下界**（z=1.96）排序而非原始登顶率。

**抓取时剔除异常记录。** 官方榜尾部会混入残缺阵容（棋子数 < 7），
以及 `top1_cnt > comp_s`、`top4_cnt` 远超样本这类统计上不可能的记录。
注意 `top4_cnt` 与 `comp_s` 存在约 6% 的口径差异，只有超出 15% 才判异常，避免误杀。

**版本号动态获取。** `fetch_detail.py` 通过 `tft_recent_versions` 接口取当前版本与统计日期，
不硬编码，换赛季不会失效。可用 `--version` / `--date` 手动指定。

**双服不可直接横比。** 不同服务器、不同版本节奏，数值只做趋势参考。
外服阵容按棋子集合 Jaccard ≥ 0.6 才与国服配对，匹配度不足的不强行对比。

**示意站位。** 标注「示意站位」的阵容是官方无站位数据，按棋子射程自动排布，仅供参考。

**前四率与登顶率已做 100% 截断。**

## 文件结构

```
tft.py                      统一入口
daily_fetch.py              每日定时抓取（Windows 计划任务）
make_card_images.py         一图流表格 + 单张详细图渲染
make_hot_comp_image.py      热门阵容图（双服合并）
fetch_tft_meta.py           抓官方阵容榜 + tactics.tools 页面
fetch_detail.py             抓官方详情（动态版本号 + 数据校验）
fetch_multi_sources.py      抓 tactics.tools API / lolchess.gg / Data Dragon
make_multi_report.py        生成跨源对比报告
sources/                    随附多来源数据快照
examples/                   随仓库发布的示例图
cards/                      本地详细阵容图，旧图归档到 cards/_legacy/
cards_foreign/              本地外服阵容图
cards_info/                 本地棋子和装备效果图
```

运行 python -m unittest 执行榜单与名称映射相关测试。

## 生成报告

- python fetch_tft_meta.py 抓取数据并生成 s19_meta_report.md。
- python make_multi_report.py 生成 sources/multi_source_report.md。
- python merge_foreign_rank.py 生成 sources/foreign_merged.md。

## 版本说明

程序版本见 `versions.py`。数据版本按快照分别读取。本次国服阵容详情为 19.1.6105414，外服 tactics.tools 为 19.1d（数据 ID 16243），LoLCHESS 为 19.1c，TFT Codex 为 19.1b。Data Dragon 的 16.24.1 是静态资源版本。之后刷新数据时，各来源可以独立变化。

`examples/` 提供基于随附数据生成的示例图。Chrome 或 Edge 渲染时需要联网加载棋子和装备图标。
