"""主监控模块 - 盘中实时监控"""
import logging
import time

import akshare as ak
import pandas as pd
from datetime import datetime

from .config import TRADING_SESSIONS
from .screener import load_watchlist, retry_request
from .signals import detector
from .notifier import notify_signal
from .paper_trading import on_signal, check_all_positions, trader

log = logging.getLogger(__name__)


def is_trading_time() -> bool:
    """判断当前是否为交易时段"""
    now = datetime.now().time()
    for start, end in TRADING_SESSIONS:
        start_time = datetime.strptime(start, "%H:%M").time()
        end_time = datetime.strptime(end, "%H:%M").time()
        if start_time <= now <= end_time:
            return True
    return False


def get_realtime_quotes(stock_codes: list) -> pd.DataFrame:
    """获取实时行情（带重试）"""
    try:
        df = retry_request(ak.stock_zh_a_spot_em)
        df = df[df["代码"].isin(stock_codes)]
        return df
    except Exception as e:
        log.error("获取行情失败：%s", e)
        return pd.DataFrame()


def _fire(code: str, name: str, result: dict):
    """触发信号：通知 + 模拟买入"""
    log.info("触发信号：%s - %s", name, result['signal'])
    notify_signal(code, name, result["signal"], result["price"])
    on_signal(code, name, result["signal"], result["price"])


def run_monitor():
    """运行监控主循环"""
    log.info("启动监控...")

    watchlist = load_watchlist()
    if watchlist.empty:
        log.warning("股票池为空，请先运行 screen 命令")
        return

    stock_codes = watchlist["code"].tolist()
    log.info("监控 %d 只股票", len(stock_codes))

    log.info("预加载历史数据（用于技术指标信号）...")
    detector.preload_history(stock_codes)

    while True:
        try:
            if not is_trading_time():
                log.debug("非交易时段，等待中... (%s)", datetime.now().strftime('%H:%M:%S'))
                time.sleep(60)
                continue

            quotes = get_realtime_quotes(stock_codes)
            if quotes.empty:
                time.sleep(10)
                continue

            has_volume = "成交量" in quotes.columns

            for _, row in quotes.iterrows():
                code = row["代码"]
                name = row["名称"]
                price = row["最新价"]
                volume = row["成交量"] if has_volume else 0

                result = detector.check_large_buy_at_low(code)
                if result:
                    _fire(code, name, result)

                for result in detector.check_technical_signals(code, price, volume):
                    _fire(code, name, result)

            check_all_positions()

            time.sleep(30)

        except KeyboardInterrupt:
            log.info("监控已停止")
            break
        except Exception as e:
            log.error("异常：%s", e)
            time.sleep(30)


def reset_daily():
    """每日重置（收盘后调用）"""
    detector.clear_daily_data()
    log.info("每日数据已重置")
