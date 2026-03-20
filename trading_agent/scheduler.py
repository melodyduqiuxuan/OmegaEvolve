"""定时调度模块"""
import schedule
import time
from datetime import datetime
from screener import update_watchlist
from monitor import run_monitor, reset_daily


def job_update_watchlist():
    """每日更新股票池"""
    print(f"[scheduler] {datetime.now()} 开始更新股票池...")
    try:
        update_watchlist()
    except Exception as e:
        print(f"[scheduler] 更新股票池失败：{e}")


def job_start_monitor():
    """开盘启动监控"""
    print(f"[scheduler] {datetime.now()} 启动盘中监控...")
    try:
        run_monitor()
    except Exception as e:
        print(f"[scheduler] 监控异常：{e}")


def job_reset_daily():
    """收盘重置数据"""
    print(f"[scheduler] {datetime.now()} 执行每日重置...")
    reset_daily()


WEEKDAYS = [
    schedule.every().monday,
    schedule.every().tuesday,
    schedule.every().wednesday,
    schedule.every().thursday,
    schedule.every().friday,
]

DAILY_JOBS = [
    ("08:30", job_update_watchlist, "更新股票池"),
    ("09:25", job_start_monitor,   "启动监控"),
    ("15:05", job_reset_daily,     "每日重置"),
]


def setup_schedule():
    """配置定时任务"""
    for time_str, job_func, desc in DAILY_JOBS:
        for day in WEEKDAYS:
            day.at(time_str).do(job_func)
        print(f"  - {time_str} {desc}")

    print("[scheduler] 定时任务已配置")


def run_scheduler():
    """运行调度器"""
    setup_schedule()
    print("[scheduler] 调度器已启动，等待任务触发...")
    print(f"[scheduler] 当前时间：{datetime.now()}")
    
    while True:
        try:
            schedule.run_pending()
            time.sleep(30)
        except KeyboardInterrupt:
            print("[scheduler] 调度器已停止")
            break
        except Exception as e:
            print(f"[scheduler] 异常：{e}")
            time.sleep(60)


if __name__ == "__main__":
    run_scheduler()
