#!/usr/bin/env python3
"""每日定时抓取：每天 12:00 重新抓取全部数据源并重出图片。

用法：
  python daily_fetch.py              前台常驻，每天 12:00 执行
  python daily_fetch.py --once       立即执行一次后退出（配合系统计划任务用）
  python daily_fetch.py --time 09:30 指定每天执行时刻
  python daily_fetch.py --install    注册为 Windows 计划任务（开机自启，无需常驻）
  python daily_fetch.py --uninstall  移除 Windows 计划任务
  python daily_fetch.py --status     查看计划任务状态

设计取舍：
  --install 用 Windows 任务计划程序注册，比进程常驻更稳——关机重启后不需要
  手动拉起，也不会因为终端关掉而停止。--once 供计划任务调用。
  前台常驻模式仅在没有计划任务权限时使用。

日志：daily_fetch.log（追加，记录每次抓取结果与异常）
"""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG = BASE / "daily_fetch.log"
TASK_NAME = "TFT-DailyFetch"

sys.path.insert(0, str(BASE))


def log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_once() -> bool:
    """执行一次完整抓取 + 出图。返回是否成功。"""
    import tft

    log("开始每日抓取")
    try:
        if not tft.cmd_refresh(["--images"]):
            log("每日抓取或出图失败，请检查上面的步骤输出")
            return False
    except Exception as exc:
        log(f"!! 抓取异常: {exc!r}")
        return False

    # 汇报抓取结果
    try:
        import json
        det = BASE / "qq_official_s19_detail.json"
        if det.exists():
            d = json.loads(det.read_text(encoding="utf-8"))
            log(f"官方数据: 版本 {d.get('version')} 统计日期 {d.get('date')} "
                f"阵容 {len(d.get('comps') or [])} 套")
    except Exception as exc:
        log(f"读取结果失败: {exc!r}")

    log("每日抓取完成")
    return True


# ------------------------------------------------------------------ 常驻模式

def next_run(hour: int, minute: int) -> datetime:
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def serve(hour: int, minute: int) -> None:
    log(f"定时服务启动，每天 {hour:02d}:{minute:02d} 执行")
    while True:
        nxt = next_run(hour, minute)
        wait = (nxt - datetime.now()).total_seconds()
        log(f"下次执行: {nxt:%Y-%m-%d %H:%M}（{wait / 3600:.1f} 小时后）")
        time.sleep(max(0, wait))
        run_once()
        time.sleep(60)  # 避免同一分钟内重复触发


# ------------------------------------------------------------------ 计划任务

def _ps(script: str) -> subprocess.CompletedProcess:
    """通过 PowerShell 调用计划任务 cmdlet（schtasks.exe 常被安全策略拦截）。"""
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True)


def install(hour: int, minute: int) -> bool:
    """注册为 Windows 计划任务：每天定时执行，登录时自动可用。"""
    py = Path(sys.executable)
    script = BASE / "daily_fetch.py"
    action = (f'$a = New-ScheduledTaskAction -Execute "{py}" '
              f'-Argument \'"{script}" --once\' -WorkingDirectory "{BASE}"; ')
    trigger = (f'$t = New-ScheduledTaskTrigger -Daily -At '
               f'"{hour:02d}:{minute:02d}"; ')
    settings = ('$s = New-ScheduledTaskSettingsSet -StartWhenAvailable '
                '-DontStopIfGoingOnBatteries -AllowStartIfOnBatteries; ')
    register = (f'Register-ScheduledTask -TaskName "{TASK_NAME}" '
                f'-Action $a -Trigger $t -Settings $s -Force | Out-Null')
    r = _ps(action + trigger + settings + register)
    if r.returncode != 0 or "错误" in r.stderr or "Error" in r.stderr:
        log(f"!! 注册失败: {(r.stderr or r.stdout).strip()}")
        return False
    log(f"已注册计划任务 {TASK_NAME}，每天 {hour:02d}:{minute:02d} 执行")
    log("电脑开机即可自动运行，无需保持终端打开")
    return True


def uninstall() -> bool:
    r = _ps(f'Unregister-ScheduledTask -TaskName "{TASK_NAME}" '
            f'-Confirm:$false -ErrorAction Stop')
    if r.returncode != 0:
        log(f"!! 移除失败: {(r.stderr or r.stdout).strip()}")
        return False
    log(f"已移除计划任务 {TASK_NAME}")
    return True


def task_status() -> None:
    r = _ps(f'$t = Get-ScheduledTask -TaskName "{TASK_NAME}" -ErrorAction Stop; '
            f'$i = Get-ScheduledTaskInfo -TaskName "{TASK_NAME}"; '
            f'"状态: " + $t.State; '
            f'"下次运行: " + $i.NextRunTime; '
            f'"上次运行: " + $i.LastRunTime; '
            f'"上次结果: " + $i.LastTaskResult')
    if r.returncode != 0 or not r.stdout.strip():
        print(f"计划任务 {TASK_NAME} 未注册")
        return
    print(r.stdout.strip())


def main() -> None:
    args = sys.argv[1:]

    hour, minute = 12, 0
    if "--time" in args:
        i = args.index("--time")
        if i + 1 < len(args) and ":" in args[i + 1]:
            try:
                h, m = args[i + 1].split(":")
                hour, minute = int(h), int(m)
            except ValueError:
                print("时间格式应为 HH:MM，例如 --time 12:00")
                return
        else:
            print("时间格式应为 HH:MM，例如 --time 12:00")
            return

    if "--once" in args:
        sys.exit(0 if run_once() else 1)
    if "--install" in args:
        sys.exit(0 if install(hour, minute) else 1)
    if "--uninstall" in args:
        sys.exit(0 if uninstall() else 1)
    if "--status" in args:
        task_status()
        return

    print(__doc__)
    print("提示: 推荐用 --install 注册为 Windows 计划任务，比常驻更稳。")
    print("      直接回车开始常驻模式，Ctrl+C 退出。")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        return
    serve(hour, minute)


if __name__ == "__main__":
    main()
