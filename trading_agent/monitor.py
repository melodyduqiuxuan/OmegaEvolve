"""主监控模块 - 盘中实时监控"""
import time
import akshare as ak
import pandas as pd
from datetime import datetime
from config import SNAPSHOT_TIMES, TRADING_SESSIONS
from screener import load_watchlist, retry_request
from signals import detector
from notifier import notify_signal
from paper_trading import on_signal, check_all_positions, trader


def is_trading_time() -> bool:
    """判断当前是否为交易时段"""
    now = datetime.now().time()
    for start, end in TRADING_SESSIONS:
        start_time = datetime.strptime(start, "%H:%M").time()
        end_time = datetime.strptime(end, "%H:%M").time()
        if start_time <= now <= end_time:
            return True
    return False


def get_current_session() -> str | None:
    """获取当前所属时段"""
    now = datetime.now().time()
    morning_start = datetime.strptime("09:30", "%H:%M").time()
    morning_end = datetime.strptime("11:30", "%H:%M").time()
    afternoon_start = datetime.strptime("13:00", "%H:%M").time()
    afternoon_end = datetime.strptime("15:00", "%H:%M").time()
    
    if morning_start <= now <= morning_end:
        return "morning"
    elif afternoon_start <= now <= afternoon_end:
        return "afternoon"
    return None


def should_take_snapshot(session: str) -> bool:
    """判断是否该记录快照"""
    now = datetime.now().strftime("%H:%M")
    return now == SNAPSHOT_TIMES.get(session)


def get_realtime_quotes(stock_codes: list) -> pd.DataFrame:
    """获取实时行情（带重试）"""
    try:
        df = retry_request(ak.stock_zh_a_spot_em)
        df = df[df["代码"].isin(stock_codes)]
        return df
    except Exception as e:
        print(f"[monitor] 获取行情失败：{e}")
        return pd.DataFrame()


def run_monitor():
    """运行监控主循环"""
    print("[monitor] 启动监控...")
    
    watchlist = load_watchlist()
    if watchlist.empty:
        print("[monitor] 股票池为空，请先运行 screener.update_watchlist()")
        return
    
    stock_codes = watchlist["code"].tolist()
    print(f"[monitor] 监控 {len(stock_codes)} 只股票")
    
    snapshot_taken = {"morning": False, "afternoon": False}
    
    while True:
        try:
            if not is_trading_time():
                print(f"[monitor] 非交易时段，等待中... ({datetime.now().strftime('%H:%M:%S')})")
                time.sleep(60)
                continue
            
            session = get_current_session()
            if not session:
                time.sleep(10)
                continue
            
            quotes = get_realtime_quotes(stock_codes)
            if quotes.empty:
                time.sleep(10)
                continue
            
            if should_take_snapshot(session) and not snapshot_taken[session]:
                print(f"[monitor] 记录 {session} 快照...")
                for _, row in quotes.iterrows():
                    detector.take_snapshot(
                        stock_code=row["代码"],
                        session=session,
                        open_price=row["今开"],
                        current_price=row["最新价"],
                    )
                snapshot_taken[session] = True
                print(f"[monitor] 快照完成")
            
            for _, row in quotes.iterrows():
                code = row["代码"]
                name = row["名称"]
                price = row["最新价"]
                
                result = detector.check_large_buy_at_low(code)
                if result:
                    print(f"[monitor] 触发信号：{name} - {result['signal']}")
                    notify_signal(code, name, result["signal"], result["price"])
                    on_signal(code, name, result["signal"], result["price"])  # 模拟买入
                
                if snapshot_taken[session]:
                    result = detector.check_reversal(code, session, price)
                    if result:
                        print(f"[monitor] 触发信号：{name} - {result['signal']}")
                        notify_signal(code, name, result["signal"], result["price"])
                        on_signal(code, name, result["signal"], result["price"])  # 模拟买入
            
            # 检查持仓是否需要卖出
            check_all_positions()
            
            time.sleep(30)
            
        except KeyboardInterrupt:
            print("[monitor] 监控已停止")
            break
        except Exception as e:
            print(f"[monitor] 异常：{e}")
            time.sleep(30)


def reset_daily():
    """每日重置（收盘后调用）"""
    detector.clear_daily_data()
    print("[monitor] 每日数据已重置")


if __name__ == "__main__":
    run_monitor()
