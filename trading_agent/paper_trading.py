"""模拟交易模块 - 实盘模拟交易（Paper Trading）"""
import json
import time
import akshare as ak
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path
from config import (
    BASE_DIR,
    PAPER_MIN_SHARES as MIN_SHARES,
    PAPER_MIN_AMOUNT as MIN_AMOUNT,
    PAPER_STOP_LOSS_RATE as STOP_LOSS_RATE,
    PAPER_MAX_DRAWDOWN as MAX_DRAWDOWN,
)
from notifier import send_wechat


TRADES_FILE = BASE_DIR / "paper_trades.json"
POSITIONS_FILE = BASE_DIR / "paper_positions.json"
STATS_FILE = BASE_DIR / "paper_stats.json"


class PaperTrader:
    """模拟交易器"""
    
    def __init__(self):
        self.positions = self._load_positions()   # 当前持仓
        self.trades = self._load_trades()         # 交易记录
        self.stats = self._load_stats()           # 统计数据
    
    def _load_positions(self) -> dict:
        """加载持仓数据"""
        if POSITIONS_FILE.exists():
            return json.loads(POSITIONS_FILE.read_text())
        return {}
    
    def _save_positions(self):
        """保存持仓数据"""
        POSITIONS_FILE.write_text(json.dumps(self.positions, ensure_ascii=False, indent=2))
    
    def _load_trades(self) -> list:
        """加载交易记录"""
        if TRADES_FILE.exists():
            return json.loads(TRADES_FILE.read_text())
        return []
    
    def _save_trades(self):
        """保存交易记录"""
        TRADES_FILE.write_text(json.dumps(self.trades, ensure_ascii=False, indent=2))
    
    def _load_stats(self) -> dict:
        """加载统计数据"""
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
        """保存统计数据"""
        STATS_FILE.write_text(json.dumps(self.stats, ensure_ascii=False, indent=2))
    
    def _calculate_shares(self, price: float) -> int:
        """计算买入股数：至少100股，且总金额≥1万元"""
        min_shares_for_amount = (MIN_AMOUNT // price) + 1
        shares = max(MIN_SHARES, min_shares_for_amount)
        # 股票必须以100股为单位（1手）
        shares = ((shares + 99) // 100) * 100
        return int(shares)
    
    def _is_limit_up(self, current_price: float, prev_close: float) -> bool:
        """判断是否涨停（涨幅接近10%）"""
        if prev_close <= 0:
            return False
        change_rate = (current_price - prev_close) / prev_close
        return change_rate >= 0.095  # 留一点容差
    
    def _get_prev_close(self, stock_code: str) -> float:
        """获取前一交易日收盘价"""
        try:
            df = ak.stock_zh_a_hist(symbol=stock_code, period="daily", 
                                     start_date=(datetime.now() - timedelta(days=10)).strftime("%Y%m%d"),
                                     adjust="qfq")
            if df is not None and len(df) >= 2:
                return df.iloc[-2]["收盘"]
        except:
            pass
        return 0
    
    def buy(self, stock_code: str, stock_name: str, price: float, signal_type: str):
        """
        买入股票
        
        Args:
            stock_code: 股票代码
            stock_name: 股票名称
            price: 买入价格
            signal_type: 触发的信号类型
        """
        if stock_code in self.positions:
            print(f"[paper] {stock_code} 已有持仓，跳过")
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
            "highest_price": price,           # 持仓期间最高价（用于计算回撤）
            "had_limit_up": False,            # 是否曾经涨停
            "limit_up_date": None,            # 首次涨停日期
            "sold_half": False,               # 是否已卖出50%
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
        
        print(f"[paper] 买入 {stock_name}({stock_code}) {shares}股 @ {price:.2f}，金额 {amount:.2f}")
        send_wechat(
            f"【模拟买入】{stock_name}",
            f"- 代码：{stock_code}\n- 价格：{price:.2f}\n- 数量：{shares}股\n- 金额：{amount:.2f}元\n- 信号：{signal_type}"
        )
    
    def sell(self, stock_code: str, price: float, reason: str, sell_ratio: float = 1.0):
        """
        卖出股票
        
        Args:
            stock_code: 股票代码
            price: 卖出价格
            reason: 卖出原因
            sell_ratio: 卖出比例（1.0 = 全部，0.5 = 一半）
        """
        if stock_code not in self.positions:
            return
        
        position = self.positions[stock_code]
        shares_to_sell = int(position["shares"] * sell_ratio)
        # 确保是100的倍数
        shares_to_sell = (shares_to_sell // 100) * 100
        if shares_to_sell < 100:
            shares_to_sell = position["shares"]  # 不足100股则全卖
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
        
        # 更新统计
        self.stats["total_trades"] += 1
        if profit > 0:
            self.stats["winning_trades"] += 1
            self.stats["total_profit"] += profit
        else:
            self.stats["losing_trades"] += 1
            self.stats["total_loss"] += abs(profit)
        self._save_stats()
        
        # 更新持仓
        if sell_ratio >= 1.0:
            del self.positions[stock_code]
        else:
            position["shares"] -= shares_to_sell
            position["sold_half"] = True
            self.positions[stock_code] = position
        self._save_positions()
        
        profit_str = f"+{profit:.2f}" if profit > 0 else f"{profit:.2f}"
        print(f"[paper] 卖出 {position['name']}({stock_code}) {shares_to_sell}股 @ {price:.2f}，{reason}，盈亏 {profit_str}")
        send_wechat(
            f"【模拟卖出】{position['name']}",
            f"- 代码：{stock_code}\n- 价格：{price:.2f}\n- 数量：{shares_to_sell}股\n- 原因：{reason}\n- 盈亏：{profit_str}元 ({profit_rate*100:.2f}%)"
        )
    
    def check_positions(self, quotes: pd.DataFrame):
        """
        检查所有持仓，判断是否需要卖出
        
        Args:
            quotes: 实时行情 DataFrame，包含 代码、最新价、今开、昨收 等
        """
        now = datetime.now()
        current_time = now.time()
        today = now.strftime("%Y-%m-%d")
        
        # 开盘后1小时 = 10:30，开盘后2小时 = 11:30
        one_hour_after_open = datetime.strptime("10:30", "%H:%M").time()
        two_hours_after_open = datetime.strptime("11:30", "%H:%M").time()
        
        for stock_code in list(self.positions.keys()):
            position = self.positions[stock_code]
            
            # 获取当前行情
            quote = quotes[quotes["代码"] == stock_code]
            if quote.empty:
                continue
            
            current_price = quote.iloc[0]["最新价"]
            today_open = quote.iloc[0]["今开"]
            prev_close = quote.iloc[0]["昨收"]
            
            buy_price = position["buy_price"]
            highest_price = position["highest_price"]
            
            # 更新最高价
            if current_price > highest_price:
                position["highest_price"] = current_price
                highest_price = current_price
                self.positions[stock_code] = position
                self._save_positions()
            
            # === 检查卖出条件 ===
            
            # 1. 止损：当日跌幅 ≥ 5%
            daily_change = (current_price - prev_close) / prev_close if prev_close > 0 else 0
            if daily_change <= STOP_LOSS_RATE:
                self.sell(stock_code, current_price, f"当日跌幅{daily_change*100:.2f}%，触发止损")
                continue
            
            # 2. 最大回撤 ≥ 5%
            drawdown = (highest_price - current_price) / highest_price if highest_price > 0 else 0
            if drawdown >= MAX_DRAWDOWN:
                self.sell(stock_code, current_price, f"最大回撤{drawdown*100:.2f}%，触发止损")
                continue
            
            # 3. 检查是否涨停
            is_limit_up_now = self._is_limit_up(current_price, prev_close)
            
            if is_limit_up_now:
                # 记录涨停状态
                if not position["had_limit_up"]:
                    position["had_limit_up"] = True
                    position["limit_up_date"] = today
                    self.positions[stock_code] = position
                    self._save_positions()
                    print(f"[paper] {position['name']} 涨停，继续持有")
                continue  # 涨停不卖
            
            # === 以下规则仅在"曾经涨停后的交易日"检查 ===
            if not position["had_limit_up"]:
                continue
            
            # 涨停当天不检查这些规则
            if position["limit_up_date"] == today:
                continue
            
            # 4. 开盘后2小时内没有涨停 → 卖出50%
            if current_time >= two_hours_after_open and not position["sold_half"]:
                self.sell(stock_code, current_price, "涨停后次日2小时内未涨停，卖出50%", sell_ratio=0.5)
                continue
            
            # 5. 开盘后1小时内价格都低于前一天收盘价，或1小时后价格没有高于前一天收盘价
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
        
        return f"""
## 模拟交易统计

- **总交易次数**：{total}
- **盈利次数**：{win}
- **亏损次数**：{lose}
- **胜率**：{win_rate:.2f}%
- **总盈利**：{total_profit:.2f}元
- **总亏损**：{total_loss:.2f}元
- **净盈亏**：{net:.2f}元
- **盈亏比**：{profit_loss_ratio:.2f}

### 当前持仓
{self._format_positions()}
"""
    
    def _format_positions(self) -> str:
        """格式化持仓信息"""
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
    from screener import retry_request
    try:
        quotes = retry_request(ak.stock_zh_a_spot_em)
        trader.check_positions(quotes)
    except Exception as e:
        print(f"[paper] 检查持仓失败：{e}")


def print_stats():
    """打印统计信息"""
    print(trader.get_stats_summary())


if __name__ == "__main__":
    # 测试：打印当前统计
    print_stats()
