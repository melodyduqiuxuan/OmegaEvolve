# Trading Agent — A 股监控 & 模拟交易系统

自动监控 A 股市场，在关键信号出现时推送微信通知，并进行模拟交易（Paper Trading）。系统内置策略自适应调优，根据近期交易表现自动调整参数。

---

## 系统架构

![系统架构图](docs/architecture.png)

### 数据流概览

1. **scheduler** 按时间表驱动所有模块
2. **screener** → 筛选股票池 → `watchlist.csv`
3. **monitor** → 加载股票池 → 轮询行情 → 调用 **signals** 检测信号
4. 信号触发 → **paper_trading**（模拟买入） + **notifier**（微信通知）
5. **paper_trading** 每轮检查持仓，触发止损/止盈时卖出并推送微信
6. **strategy_adjuster** → 收盘后分析交易表现 → 写入 `strategy_params.json`
7. 次日开盘，**signals** 和 **paper_trading** 自动加载调优后的新参数

### 每日运行时序

```mermaid
sequenceDiagram
    participant SCH as scheduler
    participant SCR as screener
    participant MON as monitor
    participant SIG as signals
    participant PT as paper_trading
    participant SA as strategy_adjuster
    participant NTF as notifier

    Note over SCH: 08:30
    SCH->>SCR: 更新股票池
    SCR-->>SCR: 筛选5个条件 → watchlist.csv

    Note over SCH: 09:25
    SCH->>MON: 启动盘中监控
    MON->>SIG: 预加载历史数据

    loop 09:30 ~ 15:00 每30秒
        MON->>MON: 获取实时行情
        MON->>SIG: 检测12个买入信号
        SIG->>SA: load_params() 读取动态参数
        alt 信号触发
            MON->>NTF: 推送信号通知
            MON->>PT: 模拟买入
        end
        MON->>PT: 检查持仓（止损/涨停规则）
        PT->>SA: load_params() 读取止损阈值
        alt 触发卖出
            PT->>NTF: 推送卖出通知
        end
    end

    Note over SCH: 15:05
    SCH->>SA: 策略调优
    SA->>SA: 读取 paper_trades.json
    SA->>SA: 计算信号胜率 → 调整参数
    SA-->>SA: 写入 strategy_params.json
    SA->>NTF: 推送调优报告

    Note over SCH: 15:10
    SCH->>MON: 每日重置（清空缓存，刷新参数）
```

### 策略调优反馈回路

```mermaid
flowchart LR
    subgraph 盘中["盘中 09:30~15:00"]
        SIG["signals.py<br/>信号检测"] -->|触发买入| PT["paper_trading.py<br/>模拟交易"]
        PT -->|止损/止盈卖出| TRADES[("paper_trades.json<br/>交易记录")]
    end

    subgraph 盘后["盘后 15:05"]
        TRADES -->|读取近7天记录| SA["strategy_adjuster.py<br/>策略调优"]
        SA -->|计算胜率,调整参数| PARAMS[("strategy_params.json<br/>动态参数")]
    end

    subgraph 次日["次日开盘"]
        PARAMS -->|加载新参数| SIG
        PARAMS -->|加载止损阈值| PT
    end

    style SA fill:#e94560,stroke:#e94560,color:#fff
    style PARAMS fill:#ff6b35,stroke:#ff6b35,color:#fff
```

---

## 快速开始

### 1. 创建虚拟环境并安装

```bash
cd /path/to/OmegaEvolve

python3 -m venv .venv
source .venv/bin/activate

# 可编辑模式安装，修改代码后无需重新安装
pip install -e .
```

### 2. 配置 Server酱

将你的 SCKEY 写入 `secrets/sendkey.txt`：

```bash
mkdir -p secrets
echo "你的SCKEY" > secrets/sendkey.txt
```

### 3. 运行

```bash
# 方式一：CLI 命令（推荐）
trading-agent run

# 方式二：模块方式
python -m trading_agent run
```

### 可用命令

| 命令 | 说明 |
|------|------|
| `run` | 启动自动调度（全自动，推荐） |
| `screen` | 仅更新股票池 |
| `monitor` | 仅启动盘中监控（含模拟交易） |
| `adjust` | 手动执行策略调优 |
| `stats` | 查看模拟交易统计 |
| `report` | 查看最近策略调优报告 |
| `test-notify` | 测试微信推送 |
| `help` | 显示帮助信息 |

---

## 目录结构

```
OmegaEvolve/
├── pyproject.toml              # 项目配置 & 依赖声明
├── .gitignore
├── README.md
├── PLAN.md
├── requirements.txt
├── docs/
│   └── architecture.png        # 系统架构图
├── secrets/
│   └── sendkey.txt             # Server酱 SCKEY（不入库）
├── src/
│   └── trading_agent/          # 源码
│       ├── __init__.py
│       ├── __main__.py         # python -m trading_agent 入口
│       ├── main.py             # CLI 入口 & 日志初始化
│       ├── config.py           # 默认参数 & 路径配置
│       ├── screener.py         # 股票池筛选（5个条件）
│       ├── signals.py          # 信号检测（12个买入信号）
│       ├── monitor.py          # 盘中实时监控循环
│       ├── paper_trading.py    # 模拟交易（买入/卖出/持仓）
│       ├── strategy_adjuster.py# 策略自适应调优（反馈回路）
│       ├── notifier.py         # 微信推送（Server酱）
│       └── scheduler.py        # 定时调度（每日4个任务）
├── data/                       # 运行时数据（自动创建，不入库）
│   ├── strategy_params.json    # 动态策略参数
│   ├── adjust_log.json         # 调优历史日志
│   ├── paper_trades.json       # 交易记录
│   ├── paper_positions.json    # 当前持仓
│   └── paper_stats.json        # 统计数据
└── watchlist.csv               # 当前股票池（运行时生成）
```

---

## 模块详解

### 股票池筛选（screener.py）

满足以下**任一条件**即入选（"或"关系）：

| 条件 | 说明 |
|------|------|
| 条件1 | 业绩增速排名市场前 100 |
| 条件2 | 当日换手率位居市场前 1% |
| 条件3 | 净资产收益率（ROE）> 25% |
| 条件4 | 营收 + 净利润双增长排名前 100 |
| 条件5 | 近 5 日龙虎榜 |

### 买入信号（signals.py）

#### 技术指标信号

| # | 信号 | 触发条件 |
|---|------|----------|
| 1 | 大额低位买入 | 半年内下跌日占比 >= 2/3 + 当日大单净买入 >= 1 亿 |
| 2 | 均线金叉 | 10 日均线上穿 30 日均线 |
| 3 | MACD 金叉 | DIF 上穿 DEA |
| 4 | RSI 超卖反弹 | RSI(14) 从 < 30 回升突破 30 |
| 5 | 放量突破新高 | 价格突破 20 日最高价 + 成交量 > 20 日均量 x 1.5 |
| 6 | 综合评分买入 | RSI/EMA/MACD/布林带/成交量 加权评分 >= 0.7 |

#### K 线形态信号

| # | 信号 | 触发条件 |
|---|------|----------|
| 7 | 底部倍量阳线 | 底部区域 + 连续两根倍量阳线（量 >= 5日均量x1.8） |
| 8 | 缩量长阴反包 | 阴线实体 >= 5% 且缩量，次日放量阳线反包 |
| 9 | 小阴回踩突破 | 上升趋势 + >= 3 根小阴线低点逐级抬高 + 放量突破前高 |
| 10 | 缩量洗盘倍量突破 | 连续 3-5 日缩量回调 + 阳线实体 >= 3% + 量超近期峰值 |
| 11 | 二次涨停 | 近 10 日首板涨停 + 回调不破涨停高点 + 再度放量涨停 |
| 12 | 底部上影阴反包 | 底部带上影阴线 + 次日大阳吞没放量 >= 2 倍 |

### 模拟交易规则（paper_trading.py）

**买入：** 信号触发时自动买入，至少 100 股且总金额 >= 1 万元

**卖出：**

| 条件 | 操作 |
|------|------|
| 当日跌幅 >= 5% | 全部卖出 |
| 最大回撤 >= 5% | 全部卖出 |
| 涨停中 | 不卖，继续持有 |
| 涨停后次日，开盘 2h 内未涨停 | 卖出 50% |
| 涨停后次日，开盘 1h 后仍未高于前日收盘 | 全部卖出 |

### 策略自适应调优（strategy_adjuster.py）

每日 15:05 收盘后自动运行，基于近 7 天交易表现调整 5 个维度：

| 调优维度 | 收紧条件 | 放松条件 | 步长 | 边界 |
|----------|----------|----------|------|------|
| **信号开关** | 胜率 < 25%（>= 5笔） | 禁用满 5 天 | on/off | — |
| **止损线** | 止损退出 > 50% | 胜率 > 60% 且止损 < 20% | 0.5% | [-8%, -3%] |
| **最大回撤** | 同上 | 同上 | 0.5% | [3%, 8%] |
| **RSI 阈值** | 该信号胜率 < 40% | 胜率 > 65% | 2 | [20, 40] |
| **综合评分** | 该信号胜率 < 40% | 胜率 > 65% | 0.05 | [0.50, 0.90] |
| **放量倍数** | 该信号胜率 < 40% | 胜率 > 65% | 0.1 | [1.2, 2.5] |

---

## 运行时间表

| 时间 | 任务 | 模块 |
|------|------|------|
| 08:30 | 更新股票池 | screener |
| 09:25 | 启动盘中监控 | monitor |
| 09:30 ~ 15:00 | 实时监控信号 + 模拟交易 | monitor + signals + paper_trading |
| 15:05 | 策略自适应调优 | strategy_adjuster |
| 15:10 | 每日重置（清空缓存，刷新参数） | monitor |
