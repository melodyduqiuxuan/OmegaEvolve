"""定时调度模块"""
import logging
import time
from datetime import datetime

import schedule

from .screener import update_watchlist
from .monitor import run_monitor, reset_daily
from .strategy_adjuster import run_adjustment

log = logging.getLogger(__name__)


def job_update_watchlist():
    """每日更新股票池"""
    log.info("开始更新股票池...")
    try:
        update_watchlist()
    except Exception as e:
        log.error("更新股票池失败：%s", e)


def job_start_monitor():
    """开盘启动监控"""
    log.info("启动盘中监控...")
    try:
        run_monitor()
    except Exception as e:
        log.error("监控异常：%s", e)


def job_adjust_strategy():
    """收盘后策略调优"""
    log.info("开始策略调优...")
    try:
        run_adjustment()
    except Exception as e:
        log.error("策略调优失败：%s", e)


def job_reset_daily():
    """收盘重置数据"""
    log.info("执行每日重置...")
    reset_daily()


WEEKDAYS = [
    schedule.every().monday,
    schedule.every().tuesday,
    schedule.every().wednesday,
    schedule.every().thursday,
    schedule.every().friday,
]

DAILY_JOBS = [
    ("08:30", job_update_watchlist,  "更新股票池"),
    ("09:25", job_start_monitor,    "启动监控"),
    ("15:05", job_adjust_strategy,  "策略调优"),
    ("15:10", job_reset_daily,      "每日重置"),
]


def setup_schedule():
    """配置定时任务"""
    for time_str, job_func, desc in DAILY_JOBS:
        for day in WEEKDAYS:
            day.at(time_str).do(job_func)
        log.info("  - %s %s", time_str, desc)

    log.info("定时任务已配置")


def run_scheduler():
    """运行调度器"""
    setup_schedule()
    log.info("调度器已启动，等待任务触发...")
    log.info("当前时间：%s", datetime.now())

    while True:
        try:
            schedule.run_pending()
            time.sleep(30)
        except KeyboardInterrupt:
            log.info("调度器已停止")
            break
        except Exception as e:
            log.error("异常：%s", e)
            time.sleep(60)
