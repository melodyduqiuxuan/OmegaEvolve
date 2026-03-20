"""配置项管理"""
from pathlib import Path

BASE_DIR = Path(__file__).parent

# Server酱推送 Key
SENDKEY_PATH = BASE_DIR / "secrets" / "sendkey.txt"
SCKEY = SENDKEY_PATH.read_text().strip() if SENDKEY_PATH.exists() else ""

# 股票池文件
WATCHLIST_PATH = BASE_DIR / "watchlist.csv"

# 筛选参数
GROWTH_YEARS = 3           # 连续增长年数
MIN_GROWTH_RATE = 0.20     # 最低增长率 20%
TURNOVER_TOP_PERCENT = 0.01    # 换手率前 1%

# 信号参数
LARGE_TRADE_THRESHOLD = 1e8    # 大额定义：1亿元
LOW_POSITION_DAYS = 120        # 低位判断周期（交易日）
LOW_POSITION_DOWN_RATIO = 2/3  # 下跌日占比阈值

# 监控时间点
SNAPSHOT_TIMES = {
    "morning": "09:45",
    "afternoon": "13:15",
}

# 交易时段
TRADING_SESSIONS = [
    ("09:30", "11:30"),
    ("13:00", "15:00"),
]

# 筛选参数（排名类）
MIN_ROE = 25                    # 净资产收益率阈值（%）
TOP_GROWTH_RANK = 100           # 条件1：业绩增速排名前 N
TOP_DUAL_GROWTH_RANK = 100      # 条件4：双增长排名前 N

# ========== 模拟交易参数 ==========
PAPER_MIN_SHARES = 100          # 最少买入股数
PAPER_MIN_AMOUNT = 10000        # 最少买入金额（元）
PAPER_STOP_LOSS_RATE = -0.05    # 止损线：当日跌幅 -5%
PAPER_MAX_DRAWDOWN = 0.05       # 最大回撤：5%
