"""信号检测模块"""
import time
import akshare as ak
import pandas as pd
from datetime import datetime
from config import LARGE_TRADE_THRESHOLD, LOW_POSITION_DAYS, LOW_POSITION_DOWN_RATIO


class SignalDetector:
    """信号检测器"""
    
    def __init__(self):
        self.snapshots = {}
        self.triggered = {}
    
    def _get_today_key(self, stock_code: str, signal_type: str) -> tuple:
        """生成今日信号唯一键"""
        return (stock_code, signal_type, datetime.now().strftime("%Y-%m-%d"))
    
    def _is_triggered(self, stock_code: str, signal_type: str) -> bool:
        """检查今日是否已触发过该信号"""
        return self._get_today_key(stock_code, signal_type) in self.triggered
    
    def _mark_triggered(self, stock_code: str, signal_type: str):
        """标记信号已触发"""
        self.triggered[self._get_today_key(stock_code, signal_type)] = True
    
    def check_large_buy_at_low(self, stock_code: str) -> dict | None:
        """
        信号1：大额资金低位买盘
        
        Returns:
            {"signal": "大额低位买入", "price": float} 或 None
        """
        if self._is_triggered(stock_code, "大额低位买入"):
            return None
        
        try:
            time.sleep(0.3)
            
            hist = ak.stock_zh_a_hist(symbol=stock_code, period="daily", 
                                       start_date=(datetime.now() - pd.Timedelta(days=180)).strftime("%Y%m%d"),
                                       adjust="qfq")
            if hist is None or len(hist) < LOW_POSITION_DAYS // 2:
                return None
            
            hist["change"] = hist["收盘"].diff()
            down_days = (hist["change"] < 0).sum()
            total_days = len(hist) - 1
            down_ratio = down_days / total_days if total_days > 0 else 0
            
            is_low_position = down_ratio >= LOW_POSITION_DOWN_RATIO
            
            if not is_low_position:
                return None
            
            flow = ak.stock_individual_fund_flow(stock=stock_code, market="sh" if stock_code.startswith("6") else "sz")
            if flow is None or flow.empty:
                return None
            
            today_flow = flow.iloc[-1] if len(flow) > 0 else None
            if today_flow is None:
                return None
            
            large_buy = today_flow.get("大单买入净额", 0)
            if pd.isna(large_buy):
                large_buy = 0
            
            if large_buy >= LARGE_TRADE_THRESHOLD:
                current_price = hist.iloc[-1]["收盘"]
                self._mark_triggered(stock_code, "大额低位买入")
                return {"signal": "大额低位买入", "price": current_price}
            
        except Exception as e:
            pass
        
        return None
    
    def take_snapshot(self, stock_code: str, session: str, open_price: float, current_price: float):
        """
        记录涨跌方向快照
        
        Args:
            stock_code: 股票代码
            session: "morning" 或 "afternoon"
            open_price: 开盘价
            current_price: 当前价格
        """
        if stock_code not in self.snapshots:
            self.snapshots[stock_code] = {}
        
        if current_price > open_price:
            direction = 1
        elif current_price < open_price:
            direction = -1
        else:
            direction = 0
        
        self.snapshots[stock_code][session] = {
            "direction": direction,
            "price": current_price,
            "open_price": open_price,
        }
    
    def check_reversal(self, stock_code: str, session: str, current_price: float) -> dict | None:
        """
        信号2/3：涨跌方向反转
        
        Args:
            stock_code: 股票代码
            session: "morning" 或 "afternoon"
            current_price: 当前价格
        
        Returns:
            {"signal": "9:45反转" 或 "13:15反转", "price": float} 或 None
        """
        signal_name = "9:45反转" if session == "morning" else "13:15反转"
        
        if self._is_triggered(stock_code, signal_name):
            return None
        
        snapshot = self.snapshots.get(stock_code, {}).get(session)
        if not snapshot:
            return None
        
        original_direction = snapshot["direction"]
        open_price = snapshot["open_price"]
        
        if current_price > open_price:
            current_direction = 1
        elif current_price < open_price:
            current_direction = -1
        else:
            current_direction = 0
        
        if original_direction != 0 and current_direction == -original_direction:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        
        return None
    
    def clear_daily_data(self):
        """清除每日数据（收盘后调用）"""
        self.snapshots.clear()


detector = SignalDetector()
