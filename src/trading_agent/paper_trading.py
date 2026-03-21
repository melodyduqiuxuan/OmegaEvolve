"""模拟交易模块 - 实盘模拟交易（Paper Trading）"""
import json
import logging
import time

import akshare as ak
import pandas as pd
from datetime import datetime, timedelta

from .config import (
    DATA_DIR,
    PAPER_MIN_SHARES as MIN_SHARES,
    PAPER_MIN_AMOUNT as MIN_AMOUNT,
    PAPER_STOP_LOSS_RATE as DEFAULT_STOP_LOSS,
    PAPER_MAX_DRAWDOWN as DEFAULT_MAX_DRAWDOWN,
)
from .notifier import send_wechat
from .strategy_adjuster import load_params as _load_strategy_params

log = logging.getLogger(__name__)

TRADES_FILE = DATA_DIR / "paper_trades.json"
POSITIONS_FILE = DATA_DIR / "paper_positions.json"
STATS_FILE = DATA_DIR / "paper_stats.json"


class PaperTrader:
    """模拟交易器"""

    def __init__(self):
        self.positions = self._load_positions()
        self.trades = self._load_trades()
        self.stats = self._load_stats()
        self._reload_dynamic_params()

    def _reload_dynamic_params(self):
        dyn = _load_strategy_params()
        self.stop_loss_rate = dyn.get("stop_loss_rate", DEFAULT_STOP_LOSS)
        self.max_drawdown = dyn.get("max_drawdown", DEFAULT_MAX_DRAWDOWN)

    def _load_positions(self) -> dict:
        if POSITIONS_FILE.exists():
            return json.loads(POSITIONS_FILE.read_text())
        return {}

    def _save_positions(self):
        POSITIONS_FILE.write_text(json.dumps(self.positions, ensure_ascii=False, indent=2))

    def _load_trades(self) -> list:
        if TRADES_FILE.exists():
            return json.loads(TRADES_FILE.read_text())
        return []

    def _save_trades(self):
        TRADES_FILE.write_text(json.dumps(self.trades, ensure_ascii=False, indent=2))

    def _load_stats(self) -> dict:
        if STATS_FILE.exists():
            return json.loads(STATS_FILE.read_text())
        return {
            "total_trades": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "total_profit": 0.0,
            "total_loss": 0.0,
        }

    def _save_stats(self):
        STATS_FILE.write_text(json.dumps(self.stats, ensure_ascii=False, indent=2))

    def _calculate_shares(self, price: float) -> int:
        """计算买入股数：至少100股，且总金额>=1万元"""
        min_shares_for_amount = (MIN_AMOUNT // price) + 1
        shares = max(MIN_SHARES, min_shares_for_amount)
        shares = ((shares + 99) // 100) * 100
        return int(shares)

    def _is_limit_up(self, current_price: float, prev_close: float) -> bool:
        """判断是否涨停（涨幅接近10%）"""
        if prev_close <= 0:
            return False
        change_rate = (current_price - prev_close) / prev_close
        return change_rate >= 0.095

    def _get_prev_close(self, stock_code: str) -> float:
        """获取前一交易日收盘价"""
        try:
            df = ak.stock_zh_a_hist(
                symbol=stock_code, period="daily",
                start_date=(datetime.now() - timedelta(days=10)).strftime("%Y%m%d"),
                adjust="qfq",
            )
            if df is not None and len(df) >= 2:
                return df.iloc[-2]["收盘"]
        except Exception:
            pass
        return 0

    def buy(self, stock_code: str, stock_name: str, price: float, signal_type: str):
        """买入股票"""
        if stock_code in self.positions:
            log.info("%s 已有持仓，跳过", stock_code)
            return

        shares = self._calculate_shares(price)
        amount = shares * price
        prev_close = self._get_prev_close(stock_code)

        position = {
            "code": stock_code,
            "name": stock_name,
            "buy_price": price,
            "buy_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "buy_date": datetime.now().strftime("%Y-%m-%d"),
            "shares": shares,
            "amount": amount,
            "signal": signal_type,
            "prev_close": prev_close,
            "highest_price": price,
            "had_limit_up": False,
            "limit_up_date": None,
            "sold_half": False,
        }

        self.positions[stock_code] = position
        self._save_positions()

        trade = {
            "type": "BUY",
            "code": stock_code,
            "name": stock_name,
            "price": price,
            "shares": shares,
            "amount": amount,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "signal": signal_type,
        }
        self.trades.append(trade)
        self._save_trades()

        log.info("买入 %s(%s) %d股 @ %.2f，金额 %.2f", stock_name, stock_code, shares, price, amount)
        send_wechat(
            f"【模拟买入】{stock_name}",
            f"- 代码：{stock_code}\n- 价格：{price:.2f}\n- 数量：{shares}股\n- 金额：{amount:.2f}元\n- 信号：{signal_type}"
        )

    def sell(self, stock_code: str, price: float, reason: str, sell_ratio: float = 1.0):
        """卖出股票"""
        if stock_code not in self.positions:
            return

        position = self.positions[stock_code]
        shares_to_sell = int(position["shares"] * sell_ratio)
        shares_to_sell = (shares_to_sell // 100) * 100
        if shares_to_sell < 100:
            shares_to_sell = position["shares"]
            sell_ratio = 1.0

        amount = shares_to_sell * price
        buy_price = position["buy_price"]
        profit = (price - buy_price) * shares_to_sell
        profit_rate = (price - buy_price) / buy_price

        trade = {
            "type": "SELL",
            "code": stock_code,
            "name": position["name"],
            "price": price,
            "shares": shares_to_sell,
            "amount": amount,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "reason": reason,
            "profit": profit,
            "profit_rate": profit_rate,
        }
        self.trades.append(trade)
        self._save_trades()

        self.stats["total_trades"] += 1
        if profit > 0:
            self.stats["winning_trades"] += 1
            self.stats["total_profit"] += profit
        else:
            self.stats["losing_trades"] += 1
            self.stats["total_loss"] += abs(profit)
        self._save_stats()

        if sell_ratio >= 1.0:
            del self.positions[stock_code]
        else:
            position["shares"] -= shares_to_sell
            position["sold_half"] = True
            self.positions[stock_code] = position
        self._save_positions()

        profit_str = f"+{profit:.2f}" if profit > 0 else f"{profit:.2f}"
        log.info("卖出 %s(%s) %d股 @ %.2f，%s，盈亏 %s", position['name'], stock_code, shares_to_sell, price, reason, profit_str)
        send_wechat(
            f"【模拟卖出】{position['name']}",
            f"- 代码：{stock_code}\n- 价格：{price:.2f}\n- 数量：{shares_to_sell}股\n- 原因：{reason}\n- 盈亏：{profit_str}元 ({profit_rate*100:.2f}%)"
        )

    def check_positions(self, quotes: pd.DataFrame):
        """检查所有持仓，判断是否需要卖出"""
        now = datetime.now()
        current_time = now.time()
        today = now.strftime("%Y-%m-%d")

        one_hour_after_open = datetime.strptime("10:30", "%H:%M").time()
        two_hours_after_open = datetime.strptime("11:30", "%H:%M").time()

        for stock_code in list(self.positions.keys()):
            position = self.positions[stock_code]

            quote = quotes[quotes["代码"] == stock_code]
            if quote.empty:
                continue

            current_price = quote.iloc[0]["最新价"]
            prev_close = quote.iloc[0]["昨收"]

            buy_price = position["buy_price"]
            highest_price = position["highest_price"]

            if current_price > highest_price:
                position["highest_price"] = current_price
                highest_price = current_price
                self.positions[stock_code] = position
                self._save_positions()

            # 1. 止损：当日跌幅 >= 5%
            daily_change = (current_price - prev_close) / prev_close if prev_close > 0 else 0
            if daily_change <= self.stop_loss_rate:
                self.sell(stock_code, current_price, f"当日跌幅{daily_change*100:.2f}%，触发止损")
                continue

            # 2. 最大回撤 >= 5%
            drawdown = (highest_price - current_price) / highest_price if highest_price > 0 else 0
            if drawdown >= self.max_drawdown:
                self.sell(stock_code, current_price, f"最大回撤{drawdown*100:.2f}%，触发止损")
                continue

            # 3. 检查是否涨停
            is_limit_up_now = self._is_limit_up(current_price, prev_close)

            if is_limit_up_now:
                if not position["had_limit_up"]:
                    position["had_limit_up"] = True
                    position["limit_up_date"] = today
                    self.positions[stock_code] = position
                    self._save_positions()
                    log.info("%s 涨停，继续持有", position['name'])
                continue

            if not position["had_limit_up"]:
                continue

            if position["limit_up_date"] == today:
                continue

            # 4. 开盘后2小时内没有涨停 -> 卖出50%
            if current_time >= two_hours_after_open and not position["sold_half"]:
                self.sell(stock_code, current_price, "涨停后次日2小时内未涨停，卖出50%", sell_ratio=0.5)
                continue

            # 5. 开盘后1小时价格未高于前一天收盘价 -> 全部卖出
            if current_time >= one_hour_after_open:
                if current_price <= prev_close:
                    self.sell(stock_code, current_price, "涨停后次日开盘1小时未上涨，全部卖出")
                    continue

    def get_stats_summary(self) -> str:
        """获取统计摘要"""
        total = self.stats["total_trades"]
        if total == 0:
            return "暂无交易记录"

        win = self.stats["winning_trades"]
        lose = self.stats["losing_trades"]
        win_rate = win / total * 100 if total > 0 else 0

        total_profit = self.stats["total_profit"]
        total_loss = self.stats["total_loss"]
        net = total_profit - total_loss

        profit_loss_ratio = total_profit / total_loss if total_loss > 0 else float('inf')

        return (
            f"\n## 模拟交易统计\n\n"
            f"- **总交易次数**：{total}\n"
            f"- **盈利次数**：{win}\n"
            f"- **亏损次数**：{lose}\n"
            f"- **胜率**：{win_rate:.2f}%\n"
            f"- **总盈利**：{total_profit:.2f}元\n"
            f"- **总亏损**：{total_loss:.2f}元\n"
            f"- **净盈亏**：{net:.2f}元\n"
            f"- **盈亏比**：{profit_loss_ratio:.2f}\n\n"
            f"### 当前持仓\n{self._format_positions()}\n"
        )

    def _format_positions(self) -> str:
        if not self.positions:
            return "无持仓"

        lines = []
        for code, pos in self.positions.items():
            lines.append(f"- {pos['name']}({code}): {pos['shares']}股 @ {pos['buy_price']:.2f}")
        return "\n".join(lines)


# 全局实例
trader = PaperTrader()


def on_signal(stock_code: str, stock_name: str, signal_type: str, price: float):
    """信号触发时调用，执行模拟买入"""
    trader.buy(stock_code, stock_name, price, signal_type)


def check_all_positions():
    """检查所有持仓（在监控循环中调用）"""
    from .screener import retry_request
    try:
        quotes = retry_request(ak.stock_zh_a_spot_em)
        trader.check_positions(quotes)
    except Exception as e:
        log.error("检查持仓失败：%s", e)


def print_stats():
    """打印统计信息"""
    print(trader.get_stats_summary())
