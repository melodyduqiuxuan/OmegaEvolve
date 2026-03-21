"""配置项管理"""
import logging
from pathlib import Path

log = logging.getLogger(__name__)

# src/trading_agent/config.py -> src/trading_agent/ -> src/ -> OmegaEvolve/
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Server酱推送 Key
SENDKEY_PATH = PROJECT_ROOT / "secrets" / "sendkey.txt"
SCKEY = SENDKEY_PATH.read_text().strip() if SENDKEY_PATH.exists() else ""

# 股票池文件
WATCHLIST_PATH = PROJECT_ROOT / "watchlist.csv"

# 运行时数据目录
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

# 筛选参数
GROWTH_YEARS = 3           # 连续增长年数
MIN_GROWTH_RATE = 0.20     # 最低增长率 20%
TURNOVER_TOP_PERCENT = 0.01    # 换手率前 1%

# 信号参数
LARGE_TRADE_THRESHOLD = 1e8    # 大额定义：1亿元
LOW_POSITION_DAYS = 120        # 低位判断周期（交易日）
LOW_POSITION_DOWN_RATIO = 2/3  # 下跌日占比阈值

# 交易时段
TRADING_SESSIONS = [
    ("09:30", "11:30"),
    ("13:00", "15:00"),
]

# 筛选参数（排名类）
MIN_ROE = 25                    # 净资产收益率阈值（%）
TOP_GROWTH_RANK = 100           # 条件1：业绩增速排名前 N
TOP_DUAL_GROWTH_RANK = 100      # 条件4：双增长排名前 N

# ========== 技术指标参数 ==========
MA_SHORT = 10                       # 短期均线天数
MA_LONG = 30                        # 长期均线天数
RSI_PERIOD = 14                     # RSI 计算周期
RSI_OVERSOLD = 30                   # RSI 超卖阈值
BREAKOUT_DAYS = 20                  # 突破观察天数
BREAKOUT_VOLUME_RATIO = 1.5         # 放量倍数（相对 N 日均量）
MULTI_SCORE_THRESHOLD = 0.7         # 综合评分买入阈值（0~1）

# ========== 模拟交易参数 ==========
PAPER_MIN_SHARES = 100          # 最少买入股数
PAPER_MIN_AMOUNT = 10000        # 最少买入金额（元）
PAPER_STOP_LOSS_RATE = -0.05    # 止损线：当日跌幅 -5%
PAPER_MAX_DRAWDOWN = 0.05       # 最大回撤：5%
