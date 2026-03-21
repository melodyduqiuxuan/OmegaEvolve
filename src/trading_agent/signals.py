"""信号检测模块"""
import logging
import time

import akshare as ak
import pandas as pd
from datetime import datetime

from .config import (
    LARGE_TRADE_THRESHOLD, LOW_POSITION_DAYS, LOW_POSITION_DOWN_RATIO,
    MA_SHORT, MA_LONG, RSI_PERIOD, RSI_OVERSOLD,
    BREAKOUT_DAYS, BREAKOUT_VOLUME_RATIO, MULTI_SCORE_THRESHOLD,
)
from .strategy_adjuster import load_params as _load_strategy_params

log = logging.getLogger(__name__)


# ==================== 技术指标计算 ====================

def calc_ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calc_macd(series, fast=12, slow=26, signal=9):
    ema_fast = calc_ema(series, fast)
    ema_slow = calc_ema(series, slow)
    dif = ema_fast - ema_slow
    dea = calc_ema(dif, signal)
    histogram = (dif - dea) * 2
    return dif, dea, histogram


def calc_bollinger(series, period=20, std_dev=2):
    sma = series.rolling(period).mean()
    std = series.rolling(period).std()
    upper = sma + std_dev * std
    lower = sma - std_dev * std
    return upper, sma, lower


# ==================== 信号检测器 ====================

class SignalDetector:

    def __init__(self):
        self.triggered = {}
        self.hist_cache = {}
        self.dyn = _load_strategy_params()

    def reload_params(self):
        """重新加载动态参数（每日重置时调用）"""
        self.dyn = _load_strategy_params()
        log.info("动态参数已刷新")

    def _signal_enabled(self, signal_name: str) -> bool:
        return self.dyn.get("signal_enabled", {}).get(signal_name, True)

    # ---------- 工具方法 ----------

    def _today_key(self, stock_code: str, signal_type: str) -> tuple:
        return (stock_code, signal_type, datetime.now().strftime("%Y-%m-%d"))

    def _is_triggered(self, stock_code: str, signal_type: str) -> bool:
        return self._today_key(stock_code, signal_type) in self.triggered

    def _mark_triggered(self, stock_code: str, signal_type: str):
        self.triggered[self._today_key(stock_code, signal_type)] = True

    def _get_hist(self, stock_code: str, days: int = 180) -> pd.DataFrame | None:
        """获取日线历史数据（每日缓存，避免重复请求）"""
        today = datetime.now().strftime("%Y-%m-%d")
        cached = self.hist_cache.get(stock_code)
        if cached is not None and cached.get("date") == today:
            return cached["data"]

        try:
            time.sleep(0.3)
            start = (datetime.now() - pd.Timedelta(days=days)).strftime("%Y%m%d")
            hist = ak.stock_zh_a_hist(
                symbol=stock_code, period="daily",
                start_date=start, adjust="qfq",
            )
            if hist is not None and not hist.empty:
                self.hist_cache[stock_code] = {"data": hist, "date": today}
                return hist
        except Exception:
            pass
        return None

    def preload_history(self, stock_codes: list):
        """监控启动时批量预加载历史数据"""
        total = len(stock_codes)
        loaded = 0
        for i, code in enumerate(stock_codes):
            if self._get_hist(code) is not None:
                loaded += 1
            if (i + 1) % 50 == 0 or i + 1 == total:
                log.info("预加载进度：%d/%d（成功 %d）", i + 1, total, loaded)
        log.info("预加载完成：%d/%d", loaded, total)

    # ===== 信号1：大额资金低位买盘 =====

    def check_large_buy_at_low(self, stock_code: str) -> dict | None:
        if not self._signal_enabled("大额低位买入"):
            return None
        if self._is_triggered(stock_code, "大额低位买入"):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < LOW_POSITION_DAYS // 2:
            return None

        try:
            close = hist["收盘"]
            change = close.diff()
            down_days = (change < 0).sum()
            total_days = len(hist) - 1
            if total_days <= 0 or down_days / total_days < LOW_POSITION_DOWN_RATIO:
                return None

            market = "sh" if stock_code.startswith("6") else "sz"
            flow = ak.stock_individual_fund_flow(stock=stock_code, market=market)
            if flow is None or flow.empty:
                return None

            large_buy = flow.iloc[-1].get("大单买入净额", 0)
            if pd.isna(large_buy):
                large_buy = 0

            if large_buy >= LARGE_TRADE_THRESHOLD:
                self._mark_triggered(stock_code, "大额低位买入")
                return {"signal": "大额低位买入", "price": close.iloc[-1]}
        except Exception:
            pass
        return None

    # ===== 信号2：均线金叉（短期均线上穿长期均线）=====

    def check_ma_cross(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "均线金叉"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < MA_LONG + 2:
            return None

        close = hist["收盘"]
        ma_short = close.rolling(MA_SHORT).mean()
        ma_long = close.rolling(MA_LONG).mean()

        if ma_short.iloc[-2] <= ma_long.iloc[-2] and ma_short.iloc[-1] > ma_long.iloc[-1]:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号3：MACD 金叉（DIF 上穿 DEA）=====

    def check_macd_cross(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "MACD金叉"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 35:
            return None

        dif, dea, _ = calc_macd(hist["收盘"])

        if dif.iloc[-2] <= dea.iloc[-2] and dif.iloc[-1] > dea.iloc[-1]:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号4：RSI 超卖反弹（RSI < 30 后回升突破 30）=====

    def check_rsi_rebound(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "RSI超卖反弹"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < RSI_PERIOD + 5:
            return None

        rsi = calc_rsi(hist["收盘"], RSI_PERIOD)
        threshold = self.dyn.get("rsi_oversold", RSI_OVERSOLD)

        if rsi.iloc[-2] < threshold <= rsi.iloc[-1]:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号5：放量突破 N 日新高 =====

    def check_volume_breakout(self, stock_code: str, current_price: float,
                              current_volume: float = 0) -> dict | None:
        signal_name = "放量突破新高"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < BREAKOUT_DAYS + 1:
            return None

        close = hist["收盘"]
        volume = hist["成交量"]

        prev_high = close.iloc[-(BREAKOUT_DAYS + 1):-1].max()
        avg_volume = volume.iloc[-(BREAKOUT_DAYS + 1):-1].mean()

        price = current_price if current_price > 0 else close.iloc[-1]
        vol = current_volume if current_volume > 0 else volume.iloc[-1]

        vol_ratio = self.dyn.get("breakout_volume_ratio", BREAKOUT_VOLUME_RATIO)
        if price > prev_high and avg_volume > 0 and vol > avg_volume * vol_ratio:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": price}
        return None

    # ===== 信号6：多指标综合打分 =====
    #
    # 权重：RSI 35% | EMA 25% | MACD 25% | 布林带 10% | 成交量 5%

    def check_multi_score(self, stock_code: str, current_price: float,
                          current_volume: float = 0) -> dict | None:
        signal_name = "综合评分买入"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 35:
            return None

        close = hist["收盘"]
        volume = hist["成交量"]
        price = current_price if current_price > 0 else close.iloc[-1]
        vol = current_volume if current_volume > 0 else volume.iloc[-1]

        # --- RSI (35%) ---
        rsi_val = calc_rsi(close, RSI_PERIOD).iloc[-1]
        if rsi_val < 30:
            rsi_score = 1.0
        elif rsi_val < 40:
            rsi_score = 0.7
        elif rsi_val < 50:
            rsi_score = 0.3
        elif rsi_val < 60:
            rsi_score = 0.0
        else:
            rsi_score = -0.5

        # --- EMA (25%) ---
        ema9 = calc_ema(close, 9).iloc[-1]
        ema21 = calc_ema(close, 21).iloc[-1]
        if price > ema9 > ema21:
            ema_score = 1.0
        elif price > ema9:
            ema_score = 0.5
        else:
            ema_score = 0.0

        # --- MACD (25%) ---
        dif, dea, macd_h = calc_macd(close)
        if dif.iloc[-1] > dea.iloc[-1] and macd_h.iloc[-1] > macd_h.iloc[-2]:
            macd_score = 1.0
        elif dif.iloc[-1] > dea.iloc[-1]:
            macd_score = 0.5
        else:
            macd_score = 0.0

        # --- 布林带 (10%) ---
        upper, _, lower = calc_bollinger(close)
        if pd.notna(lower.iloc[-1]) and pd.notna(upper.iloc[-1]):
            band = upper.iloc[-1] - lower.iloc[-1]
            if band > 0:
                pos = (price - lower.iloc[-1]) / band
                boll_score = 1.0 if pos < 0.2 else (0.5 if pos < 0.5 else 0.0)
            else:
                boll_score = 0.0
        else:
            boll_score = 0.0

        # --- 成交量 (5%) ---
        avg_vol = volume.iloc[-21:-1].mean() if len(volume) > 21 else volume.mean()
        if avg_vol > 0:
            vol_score = 1.0 if vol > avg_vol * 1.5 else (0.5 if vol > avg_vol else 0.0)
        else:
            vol_score = 0.0

        total = (rsi_score * 0.35 + ema_score * 0.25 +
                 macd_score * 0.25 + boll_score * 0.10 + vol_score * 0.05)

        score_threshold = self.dyn.get("multi_score_threshold", MULTI_SCORE_THRESHOLD)
        if total >= score_threshold:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": f"综合评分买入({total:.2f}分)", "price": price}
        return None

    # ==================== K 线形态辅助 ====================

    @staticmethod
    def _is_bullish(row):
        return row["收盘"] > row["开盘"]

    @staticmethod
    def _is_bearish(row):
        return row["收盘"] < row["开盘"]

    @staticmethod
    def _body_pct(row):
        return abs(row["收盘"] - row["开盘"]) / row["开盘"] * 100 if row["开盘"] > 0 else 0

    @staticmethod
    def _is_bottom_area(hist, lookback=60, threshold=0.15):
        """判断是否处于底部区域（价格位于近 N 日振幅的下 15%）"""
        if len(hist) < lookback:
            lookback = len(hist)
        window = hist.iloc[-lookback:]
        lo = window["最低"].min()
        hi = window["最高"].max()
        if hi == lo:
            return True
        return (hist.iloc[-1]["收盘"] - lo) / (hi - lo) <= threshold

    @staticmethod
    def _is_limit_up_day(row, prev_close):
        if prev_close <= 0:
            return False
        return (row["收盘"] - prev_close) / prev_close >= 0.095

    # ===== 信号7：底部倍量阳线 =====

    def check_double_volume_bottom(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "底部倍量阳线"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 10:
            return None

        if not self._is_bottom_area(hist):
            return None

        d1, d0 = hist.iloc[-2], hist.iloc[-1]
        avg_vol_5 = hist["成交量"].iloc[-7:-2].mean()
        if avg_vol_5 <= 0:
            return None

        if (self._is_bullish(d1) and d1["成交量"] >= avg_vol_5 * 1.8 and
            self._is_bullish(d0) and d0["收盘"] > d1["最高"] and
            d0["成交量"] >= avg_vol_5 * 1.8):
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号8：缩量长阴反包 =====

    def check_shrink_bearish_reversal(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "缩量长阴反包"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 10:
            return None

        d1, d0 = hist.iloc[-2], hist.iloc[-1]
        avg_vol_5 = hist["成交量"].iloc[-7:-2].mean()
        if avg_vol_5 <= 0:
            return None

        if (self._is_bearish(d1) and self._body_pct(d1) >= 5 and
            d1["成交量"] <= avg_vol_5 * 0.6 and
            self._is_bullish(d0) and d0["收盘"] > d1["最高"] and
            d0["成交量"] >= avg_vol_5 * 1.8):
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号9：上升途中小阴回踩突破 =====

    def check_uptrend_pullback_breakout(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "小阴回踩突破"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 35:
            return None

        close = hist["收盘"]
        ma10 = close.rolling(10).mean()
        ma30 = close.rolling(30).mean()

        d0 = hist.iloc[-1]
        if not (ma10.iloc[-1] > ma30.iloc[-1] and d0["收盘"] > ma10.iloc[-1]):
            return None

        bearish_count = 0
        rising_lows = True
        idx = len(hist) - 2
        while idx >= max(0, len(hist) - 8):
            row = hist.iloc[idx]
            if not self._is_bearish(row):
                break
            if bearish_count > 0:
                prev_row = hist.iloc[idx + 1]
                if row["最低"] >= prev_row["最低"]:
                    rising_lows = False
                    break
            bearish_count += 1
            idx -= 1

        if bearish_count < 3 or not rising_lows:
            return None

        pullback_start = len(hist) - 2 - bearish_count
        if pullback_start < 0:
            return None
        pre_high = hist.iloc[pullback_start]["最高"]

        if (self._is_bullish(d0) and d0["收盘"] > pre_high and
            abs(d0["最低"] - ma10.iloc[-1]) / ma10.iloc[-1] < 0.03):
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号10：缩量洗盘倍量突破 =====

    def check_washout_volume_breakout(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "缩量洗盘倍量突破"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 20:
            return None

        d0 = hist.iloc[-1]
        if not (self._is_bullish(d0) and self._body_pct(d0) >= 3):
            return None

        shrink_count = 0
        for i in range(2, 7):
            if len(hist) - i < 1:
                break
            row = hist.iloc[-i]
            prev = hist.iloc[-i - 1]
            if row["成交量"] < prev["成交量"]:
                shrink_count += 1
            else:
                break

        if shrink_count < 3:
            return None

        vol_peak = hist["成交量"].iloc[-20:-1].max()
        if d0["成交量"] > vol_peak:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号11：首板涨停二次涨停 =====

    def check_second_limit_up(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "二次涨停"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 15:
            return None

        close = hist["收盘"]
        ma10 = close.rolling(10).mean()
        d0 = hist.iloc[-1]

        first_lu_idx = None
        for i in range(2, min(12, len(hist))):
            row = hist.iloc[-i]
            prev_close = hist.iloc[-i - 1]["收盘"] if len(hist) - i - 1 >= 0 else 0
            if prev_close > 0 and self._is_limit_up_day(row, prev_close):
                first_lu_idx = len(hist) - i
                break

        if first_lu_idx is None:
            return None

        lu_high = hist.iloc[first_lu_idx]["最高"]
        after = hist.iloc[first_lu_idx + 1:]

        if after.empty or len(after) < 1:
            return None

        if (after["收盘"] < lu_high).any():
            return None
        if pd.notna(ma10.iloc[first_lu_idx:]).all():
            if (after["最低"] < ma10.iloc[first_lu_idx + 1:first_lu_idx + 1 + len(after)]).any():
                return None

        prev_close_d0 = hist.iloc[-2]["收盘"]
        if self._is_limit_up_day(d0, prev_close_d0) and d0["成交量"] > after["成交量"].mean() * 1.2:
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 信号12：底部上影阴反包 =====

    def check_bottom_shadow_reversal(self, stock_code: str, current_price: float) -> dict | None:
        signal_name = "底部上影阴反包"
        if not self._signal_enabled(signal_name):
            return None
        if self._is_triggered(stock_code, signal_name):
            return None

        hist = self._get_hist(stock_code)
        if hist is None or len(hist) < 10:
            return None

        if not self._is_bottom_area(hist):
            return None

        d1, d0 = hist.iloc[-2], hist.iloc[-1]

        has_upper_shadow = d1["最高"] > max(d1["开盘"], d1["收盘"]) * 1.005
        if not (self._is_bearish(d1) and has_upper_shadow):
            return None

        if (self._is_bullish(d0) and
            d0["成交量"] >= d1["成交量"] * 2 and
            d0["收盘"] > d1["最高"]):
            self._mark_triggered(stock_code, signal_name)
            return {"signal": signal_name, "price": current_price}
        return None

    # ===== 批量检测所有技术信号 =====

    def check_technical_signals(self, stock_code: str, current_price: float,
                                current_volume: float = 0) -> list:
        """运行所有技术指标 + K线形态信号"""
        results = []
        for check_fn in (
            lambda: self.check_ma_cross(stock_code, current_price),
            lambda: self.check_macd_cross(stock_code, current_price),
            lambda: self.check_rsi_rebound(stock_code, current_price),
            lambda: self.check_volume_breakout(stock_code, current_price, current_volume),
            lambda: self.check_multi_score(stock_code, current_price, current_volume),
            lambda: self.check_double_volume_bottom(stock_code, current_price),
            lambda: self.check_shrink_bearish_reversal(stock_code, current_price),
            lambda: self.check_uptrend_pullback_breakout(stock_code, current_price),
            lambda: self.check_washout_volume_breakout(stock_code, current_price),
            lambda: self.check_second_limit_up(stock_code, current_price),
            lambda: self.check_bottom_shadow_reversal(stock_code, current_price),
        ):
            try:
                r = check_fn()
                if r:
                    results.append(r)
            except Exception:
                pass
        return results

    # ===== 每日重置 =====

    def clear_daily_data(self):
        self.triggered.clear()
        self.reload_params()


detector = SignalDetector()
