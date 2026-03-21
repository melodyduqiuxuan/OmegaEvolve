"""策略自适应调优模块

每个交易日收盘后运行，根据近期交易表现自动调整买入/卖出参数。

调优维度：
  - 信号开关：禁用胜率过低的信号，一段时间后自动恢复试探
  - 止损/回撤阈值：根据触发频率动态收紧或放松
  - 技术指标参数：RSI 阈值、综合评分门槛、放量倍数
"""
import json
import logging
from datetime import datetime, timedelta

from .config import (
    DATA_DIR,
    PAPER_STOP_LOSS_RATE, PAPER_MAX_DRAWDOWN,
    RSI_OVERSOLD, MULTI_SCORE_THRESHOLD, BREAKOUT_VOLUME_RATIO,
)
from .notifier import send_wechat

log = logging.getLogger(__name__)

PARAMS_FILE = DATA_DIR / "strategy_params.json"
TRADES_FILE = DATA_DIR / "paper_trades.json"
ADJUST_LOG_FILE = DATA_DIR / "adjust_log.json"

ALL_SIGNALS = [
    "大额低位买入", "均线金叉", "MACD金叉",
    "RSI超卖反弹", "放量突破新高", "综合评分买入",
    "底部倍量阳线", "缩量长阴反包", "小阴回踩突破",
    "缩量洗盘倍量突破", "二次涨停", "底部上影阴反包",
]

BOUNDS = {
    "stop_loss_rate":        (-0.08, -0.03),
    "max_drawdown":          (0.03,  0.08),
    "rsi_oversold":          (20,    40),
    "multi_score_threshold": (0.50,  0.90),
    "breakout_volume_ratio": (1.2,   2.5),
}

MIN_TRADES_FOR_DECISION = 5
DISABLE_WIN_RATE = 0.25
REENABLE_AFTER_DAYS = 5
SIGNAL_TIGHTEN_RATE = 0.40
SIGNAL_LOOSEN_RATE = 0.65


def _clamp(val, lo, hi):
    return max(lo, min(hi, val))


def load_params() -> dict:
    """加载当前策略参数（含动态调整）"""
    defaults = {
        "signal_enabled": {s: True for s in ALL_SIGNALS},
        "signal_disabled_date": {},
        "stop_loss_rate": PAPER_STOP_LOSS_RATE,
        "max_drawdown": PAPER_MAX_DRAWDOWN,
        "rsi_oversold": RSI_OVERSOLD,
        "multi_score_threshold": MULTI_SCORE_THRESHOLD,
        "breakout_volume_ratio": BREAKOUT_VOLUME_RATIO,
    }
    if PARAMS_FILE.exists():
        try:
            saved = json.loads(PARAMS_FILE.read_text())
            for k, v in saved.items():
                if k in defaults:
                    if isinstance(defaults[k], dict) and isinstance(v, dict):
                        defaults[k].update(v)
                    else:
                        defaults[k] = v
        except Exception:
            pass
    return defaults


def save_params(params: dict):
    PARAMS_FILE.write_text(json.dumps(params, ensure_ascii=False, indent=2))


def _load_trades() -> list:
    if TRADES_FILE.exists():
        return json.loads(TRADES_FILE.read_text())
    return []


def _get_recent_trades(days: int = 7) -> list:
    """获取最近 N 天的交易"""
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    return [t for t in _load_trades() if t.get("time", "") >= cutoff]


def compute_signal_stats(trades: list) -> dict:
    """
    计算每个信号的胜率和平均收益。
    通过 SELL 交易回溯到对应的 BUY 交易，关联信号类型。
    """
    buys_by_code = {}
    signal_results = {s: {"wins": 0, "losses": 0, "total_profit": 0.0} for s in ALL_SIGNALS}

    for t in trades:
        if t["type"] == "BUY":
            buys_by_code[t["code"]] = t.get("signal", "")
        elif t["type"] == "SELL":
            signal = buys_by_code.get(t["code"], "")
            if not signal:
                continue
            matched = None
            for s in ALL_SIGNALS:
                if s in signal:
                    matched = s
                    break
            if not matched:
                continue

            profit = t.get("profit", 0)
            if profit > 0:
                signal_results[matched]["wins"] += 1
            else:
                signal_results[matched]["losses"] += 1
            signal_results[matched]["total_profit"] += profit

    stats = {}
    for sig, r in signal_results.items():
        total = r["wins"] + r["losses"]
        stats[sig] = {
            "total": total,
            "wins": r["wins"],
            "losses": r["losses"],
            "win_rate": r["wins"] / total if total > 0 else None,
            "total_profit": r["total_profit"],
        }
    return stats


def _count_stop_loss_exits(trades: list) -> tuple[int, int]:
    """统计止损退出占比：(止损次数, 总卖出次数)"""
    sells = [t for t in trades if t["type"] == "SELL"]
    stop_count = sum(1 for t in sells if "止损" in t.get("reason", ""))
    return stop_count, len(sells)


def run_adjustment():
    """主调优流程：分析表现 -> 调整参数 -> 保存 -> 通知"""
    log.info("开始策略调优...")
    params = load_params()
    trades = _get_recent_trades(days=7)
    changes = []

    if not trades:
        log.info("近 7 天无交易记录，跳过调优")
        return

    # ---- 1. 信号胜率 -> 开关 ----
    stats = compute_signal_stats(trades)
    today = datetime.now().strftime("%Y-%m-%d")

    for sig, s in stats.items():
        enabled = params["signal_enabled"].get(sig, True)
        disabled_date = params["signal_disabled_date"].get(sig)

        if enabled:
            if s["total"] >= MIN_TRADES_FOR_DECISION and s["win_rate"] is not None:
                if s["win_rate"] < DISABLE_WIN_RATE:
                    params["signal_enabled"][sig] = False
                    params["signal_disabled_date"][sig] = today
                    changes.append(f"禁用 [{sig}]（胜率 {s['win_rate']*100:.0f}%）")
        else:
            if disabled_date:
                days_off = (datetime.now() - datetime.strptime(disabled_date, "%Y-%m-%d")).days
                if days_off >= REENABLE_AFTER_DAYS:
                    params["signal_enabled"][sig] = True
                    params["signal_disabled_date"].pop(sig, None)
                    changes.append(f"重新启用 [{sig}]（已禁用 {days_off} 天）")

    # ---- 2. 止损/回撤阈值 ----
    stop_count, total_sells = _count_stop_loss_exits(trades)
    stop_ratio = stop_count / total_sells if total_sells > 0 else 0

    overall_sells = [t for t in trades if t["type"] == "SELL"]
    overall_wins = sum(1 for t in overall_sells if t.get("profit", 0) > 0)
    overall_win_rate = overall_wins / len(overall_sells) if overall_sells else 0

    old_sl = params["stop_loss_rate"]
    old_dd = params["max_drawdown"]

    if stop_ratio > 0.50:
        params["stop_loss_rate"] = _clamp(old_sl + 0.005, *BOUNDS["stop_loss_rate"])
        params["max_drawdown"] = _clamp(old_dd - 0.005, *BOUNDS["max_drawdown"])
        if params["stop_loss_rate"] != old_sl:
            changes.append(f"收紧止损 {old_sl*100:.1f}% -> {params['stop_loss_rate']*100:.1f}%")
        if params["max_drawdown"] != old_dd:
            changes.append(f"收紧回撤 {old_dd*100:.1f}% -> {params['max_drawdown']*100:.1f}%")
    elif overall_win_rate > 0.60 and stop_ratio < 0.20:
        params["stop_loss_rate"] = _clamp(old_sl - 0.005, *BOUNDS["stop_loss_rate"])
        params["max_drawdown"] = _clamp(old_dd + 0.005, *BOUNDS["max_drawdown"])
        if params["stop_loss_rate"] != old_sl:
            changes.append(f"放松止损 {old_sl*100:.1f}% -> {params['stop_loss_rate']*100:.1f}%")
        if params["max_drawdown"] != old_dd:
            changes.append(f"放松回撤 {old_dd*100:.1f}% -> {params['max_drawdown']*100:.1f}%")

    # ---- 3. RSI 超卖阈值 ----
    rsi_stats = stats.get("RSI超卖反弹", {})
    if rsi_stats.get("total", 0) >= MIN_TRADES_FOR_DECISION:
        old_rsi = params["rsi_oversold"]
        wr = rsi_stats["win_rate"]
        if wr < SIGNAL_TIGHTEN_RATE:
            params["rsi_oversold"] = _clamp(old_rsi - 2, *BOUNDS["rsi_oversold"])
        elif wr > SIGNAL_LOOSEN_RATE:
            params["rsi_oversold"] = _clamp(old_rsi + 2, *BOUNDS["rsi_oversold"])
        if params["rsi_oversold"] != old_rsi:
            changes.append(f"RSI阈值 {old_rsi} -> {params['rsi_oversold']}")

    # ---- 4. 综合评分门槛 ----
    ms_stats = stats.get("综合评分买入", {})
    if ms_stats.get("total", 0) >= MIN_TRADES_FOR_DECISION:
        old_ms = params["multi_score_threshold"]
        wr = ms_stats["win_rate"]
        if wr < SIGNAL_TIGHTEN_RATE:
            params["multi_score_threshold"] = _clamp(old_ms + 0.05, *BOUNDS["multi_score_threshold"])
        elif wr > SIGNAL_LOOSEN_RATE:
            params["multi_score_threshold"] = _clamp(old_ms - 0.05, *BOUNDS["multi_score_threshold"])
        if params["multi_score_threshold"] != old_ms:
            changes.append(f"综合评分阈值 {old_ms:.2f} -> {params['multi_score_threshold']:.2f}")

    # ---- 5. 放量倍数 ----
    bk_stats = stats.get("放量突破新高", {})
    if bk_stats.get("total", 0) >= MIN_TRADES_FOR_DECISION:
        old_bv = params["breakout_volume_ratio"]
        wr = bk_stats["win_rate"]
        if wr < SIGNAL_TIGHTEN_RATE:
            params["breakout_volume_ratio"] = _clamp(old_bv + 0.1, *BOUNDS["breakout_volume_ratio"])
        elif wr > SIGNAL_LOOSEN_RATE:
            params["breakout_volume_ratio"] = _clamp(old_bv - 0.1, *BOUNDS["breakout_volume_ratio"])
        if params["breakout_volume_ratio"] != old_bv:
            changes.append(f"放量倍数 {old_bv:.1f} -> {params['breakout_volume_ratio']:.1f}")

    # ---- 保存 ----
    save_params(params)

    # ---- 记录调优日志 ----
    log_entry = {
        "date": today,
        "signal_stats": {k: {kk: round(vv, 4) if isinstance(vv, float) else vv
                              for kk, vv in v.items()} for k, v in stats.items()},
        "changes": changes,
        "params_snapshot": {
            "stop_loss_rate": params["stop_loss_rate"],
            "max_drawdown": params["max_drawdown"],
            "rsi_oversold": params["rsi_oversold"],
            "multi_score_threshold": params["multi_score_threshold"],
            "breakout_volume_ratio": params["breakout_volume_ratio"],
            "signal_enabled": params["signal_enabled"],
        },
    }
    adjust_log = []
    if ADJUST_LOG_FILE.exists():
        try:
            adjust_log = json.loads(ADJUST_LOG_FILE.read_text())
        except Exception:
            pass
    adjust_log.append(log_entry)
    ADJUST_LOG_FILE.write_text(json.dumps(adjust_log, ensure_ascii=False, indent=2))

    # ---- 通知 ----
    summary = _build_summary(stats, changes, params)
    log.info("\n%s", summary)
    send_wechat("【策略调优】每日报告", summary)
    log.info("调优完成")


def _build_summary(stats: dict, changes: list, params: dict) -> str:
    lines = ["## 信号表现（近 7 天）\n"]
    for sig, s in stats.items():
        enabled = "+" if params["signal_enabled"].get(sig, True) else "-"
        if s["total"] == 0:
            lines.append(f"- {enabled} **{sig}**：无交易")
        else:
            wr = s["win_rate"] * 100 if s["win_rate"] is not None else 0
            lines.append(
                f"- {enabled} **{sig}**：{s['total']}笔 | "
                f"胜率 {wr:.0f}% | 盈亏 {s['total_profit']:.0f}元"
            )

    lines.append("\n## 参数调整\n")
    if changes:
        for c in changes:
            lines.append(f"- {c}")
    else:
        lines.append("- 无调整")

    lines.append("\n## 当前参数\n")
    lines.append(f"- 止损线：{params['stop_loss_rate']*100:.1f}%")
    lines.append(f"- 最大回撤：{params['max_drawdown']*100:.1f}%")
    lines.append(f"- RSI 超卖阈值：{params['rsi_oversold']}")
    lines.append(f"- 综合评分阈值：{params['multi_score_threshold']:.2f}")
    lines.append(f"- 放量倍数：{params['breakout_volume_ratio']:.1f}")

    return "\n".join(lines)


def print_report():
    """打印最近一次调优报告"""
    if not ADJUST_LOG_FILE.exists():
        print("暂无调优记录")
        return
    adjust_log = json.loads(ADJUST_LOG_FILE.read_text())
    if not adjust_log:
        print("暂无调优记录")
        return
    entry = adjust_log[-1]
    print(f"\n最近调优日期：{entry['date']}")
    params = entry["params_snapshot"]
    stats = entry["signal_stats"]
    changes = entry["changes"]
    print(_build_summary(stats, changes, {"signal_enabled": params["signal_enabled"], **params}))
