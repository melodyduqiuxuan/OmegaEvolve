"""股票池筛选模块 - 满足任一条件即入选"""
import time
import akshare as ak
import pandas as pd
from datetime import datetime
from config import (
    WATCHLIST_PATH, 
    TURNOVER_TOP_PERCENT,
    MIN_ROE,
    TOP_GROWTH_RANK,
    TOP_DUAL_GROWTH_RANK,
)


def retry_request(func, max_retries=3, delay=5):
    """带重试的请求包装器"""
    for attempt in range(max_retries):
        try:
            return func()
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"[screener] 请求失败，{delay}秒后重试 ({attempt + 1}/{max_retries}): {e}")
                time.sleep(delay)
                delay *= 2
            else:
                raise


def get_all_stocks() -> pd.DataFrame:
    """获取所有 A 股股票列表（使用新浪数据源）"""
    try:
        df = retry_request(ak.stock_zh_a_spot)
        cols = {"代码": "code", "名称": "name"}
        selected_cols = ["代码", "名称"]
        
        if "换手率" in df.columns:
            cols["换手率"] = "turnover"
            selected_cols.append("换手率")
        
        result = df[selected_cols].rename(columns=cols)
        if "turnover" not in result.columns:
            result["turnover"] = 0
        return result
    except Exception as e:
        print(f"[screener] 新浪接口失败: {e}")
        raise


def get_yjbb_data() -> pd.DataFrame:
    """
    批量获取最新一期业绩报表（用于条件1/3/4）
    返回包含增长率和 ROE 的完整 DataFrame
    """
    try:
        df = retry_request(lambda: ak.stock_yjbb_em())
        if df is None or df.empty:
            df = retry_request(lambda: ak.stock_yjbb_em(date="20240930"))
        if df is None or df.empty:
            return pd.DataFrame()

        revenue_col = "营业总收入-同比增长"
        profit_col = "净利润-同比增长"
        roe_col = "净资产收益率"

        for col in [revenue_col, profit_col, roe_col]:
            if col not in df.columns:
                print(f"[screener] 业绩报表缺少列：{col}，实际列：{df.columns.tolist()}")
                return pd.DataFrame()

        df["revenue_growth"] = pd.to_numeric(df[revenue_col], errors="coerce").fillna(0)
        df["profit_growth"] = pd.to_numeric(df[profit_col], errors="coerce").fillna(0)
        df["roe"] = pd.to_numeric(df[roe_col], errors="coerce").fillna(0)

        return df
    except Exception as e:
        print(f"[screener] 获取业绩报表失败: {e}")
        return pd.DataFrame()


def get_lhb_stocks() -> pd.DataFrame:
    """获取近期龙虎榜股票"""
    try:
        df = retry_request(lambda: ak.stock_lhb_detail_em(
            start_date=(datetime.now() - pd.Timedelta(days=5)).strftime("%Y%m%d"),
            end_date=datetime.now().strftime("%Y%m%d"),
        ))
        if df is None or df.empty:
            return pd.DataFrame()

        # 去重，只保留股票代码和名称
        result = df[["代码", "名称"]].drop_duplicates(subset=["代码"]).rename(
            columns={"代码": "code", "名称": "name"}
        )
        return result
    except Exception as e:
        print(f"[screener] 获取龙虎榜失败: {e}")
        return pd.DataFrame()


def screen_stocks() -> pd.DataFrame:
    """
    筛选满足条件的股票
    
    满足以下任一条件即入选（"或"关系）：
    1. 连续两年业绩增速市场排名前 100
    2. 当日换手率位居市场前 1%
    3. 净资产收益率（ROE）> 25%
    4. 营收+净利润双增长排名前 100
    5. 近5日龙虎榜股票
    """
    print(f"[screener] 开始筛选（满足任一条件即入选）")
    print(f"  - 条件1：连续两年业绩增速市场排名前 {TOP_GROWTH_RANK}")
    print(f"  - 条件2：当日换手率位居市场前 {TURNOVER_TOP_PERCENT*100}%")
    print(f"  - 条件3：净资产收益率 > {MIN_ROE}%")
    print(f"  - 条件4：营收+净利润双增长排名前 {TOP_DUAL_GROWTH_RANK}")
    print(f"  - 条件5：近5日龙虎榜")
    
    qualified = {}
    all_stocks = None

    # 获取全市场股票（用于条件2）
    try:
        all_stocks = get_all_stocks()
        print(f"[screener] 共 {len(all_stocks)} 只股票")
        all_stocks = all_stocks[~all_stocks["name"].str.contains("ST", na=False)]
        print(f"[screener] 排除 ST 后剩余 {len(all_stocks)} 只")
    except Exception as e:
        print(f"[screener] 获取全市场股票失败，使用 watchlist.csv 缓存：{e}")
        if WATCHLIST_PATH.exists():
            cached = pd.read_csv(WATCHLIST_PATH)
            for _, row in cached.iterrows():
                qualified[row["code"]] = {
                    "code": row["code"],
                    "name": row["name"],
                    "reason": "缓存",
                    "turnover": row["turnover"] if "turnover" in cached.columns else 0,
                }
        else:
            raise
    
    # === 条件2：换手率前 1% ===
    if all_stocks is not None:
        print(f"[screener] 检查条件2：换手率前 {TURNOVER_TOP_PERCENT*100}%...")
        all_stocks["turnover"] = pd.to_numeric(all_stocks["turnover"], errors="coerce").fillna(0)
        sorted_by_turnover = all_stocks.sort_values("turnover", ascending=False)
        top_count = max(1, int(len(sorted_by_turnover) * TURNOVER_TOP_PERCENT))
        high_turnover = sorted_by_turnover.head(top_count)
        
        for _, row in high_turnover.iterrows():
            qualified[row["code"]] = {
                "code": row["code"],
                "name": row["name"],
                "reason": "换手率前1%",
                "turnover": row["turnover"],
            }
        print(f"[screener] 条件2命中：{len(high_turnover)} 只")
    else:
        print(f"[screener] 跳过条件2，保留缓存中的 {len(qualified)} 只")
    
    # === 条件1/3/4：从业绩报表批量筛选 ===
    print(f"[screener] 获取业绩报表（条件1/3/4共用）...")
    yjbb = get_yjbb_data()
    
    if not yjbb.empty:
        # 条件1：连续两年业绩增速市场排名前 N（用营收/净利润同比增长的较大值作为业绩增速）
        yjbb["growth_score"] = yjbb[["revenue_growth", "profit_growth"]].max(axis=1)
        top_growth = yjbb.nlargest(TOP_GROWTH_RANK, "growth_score")
        
        # 条件3：ROE > 25%
        roe_stocks = yjbb[yjbb["roe"] > MIN_ROE]
        
        # 条件4：营收+净利润双增长排名前 N（双增长 = 二者都>0，按营收+净利润增速之和排序）
        dual = yjbb[(yjbb["revenue_growth"] > 0) & (yjbb["profit_growth"] > 0)]
        dual["dual_score"] = dual["revenue_growth"] + dual["profit_growth"]
        top_dual = dual.nlargest(TOP_DUAL_GROWTH_RANK, "dual_score")
        
        new_count = 0
        for _, row in top_growth.iterrows():
            code = row["股票代码"]
            if code not in qualified:
                qualified[code] = {
                    "code": code,
                    "name": row["股票简称"],
                    "reason": "业绩增速前100",
                    "turnover": 0,
                }
                new_count += 1
        
        for _, row in roe_stocks.iterrows():
            code = row["股票代码"]
            if code not in qualified:
                qualified[code] = {
                    "code": code,
                    "name": row["股票简称"],
                    "reason": f"ROE>{MIN_ROE}%",
                    "turnover": 0,
                }
                new_count += 1
        
        for _, row in top_dual.iterrows():
            code = row["股票代码"]
            if code not in qualified:
                qualified[code] = {
                    "code": code,
                    "name": row["股票简称"],
                    "reason": "双增长前100",
                    "turnover": 0,
                }
                new_count += 1
        
        print(f"[screener] 条件1命中：{len(top_growth)} 只（业绩增速前{TOP_GROWTH_RANK}）")
        print(f"[screener] 条件3命中（ROE>{MIN_ROE}%）：{len(roe_stocks)} 只")
        print(f"[screener] 条件4命中：{len(top_dual)} 只（双增长前{TOP_DUAL_GROWTH_RANK}）")
        print(f"[screener] 条件1/3/4新增：{new_count} 只")
    else:
        print(f"[screener] 业绩报表获取失败，跳过条件1/3/4")
    
    # === 条件5：龙虎榜 ===
    print(f"[screener] 检查条件5：近5日龙虎榜...")
    lhb = get_lhb_stocks()
    lhb_count = 0
    
    if not lhb.empty:
        for _, row in lhb.iterrows():
            code = row["code"]
            if code in qualified:
                continue
            
            qualified[code] = {
                "code": code,
                "name": row["name"],
                "reason": "龙虎榜",
                "turnover": 0,
            }
            lhb_count += 1
        print(f"[screener] 条件5命中：{lhb_count} 只（新增）")
    else:
        print(f"[screener] 龙虎榜获取失败，跳过条件5")
    
    result = pd.DataFrame(list(qualified.values()))
    print(f"[screener] 筛选完成，共 {len(result)} 只股票入选")
    return result


def update_watchlist():
    """更新股票池文件"""
    df = screen_stocks()
    df["update_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    df.to_csv(WATCHLIST_PATH, index=False, encoding="utf-8-sig")
    print(f"[screener] 股票池已保存至 {WATCHLIST_PATH}")
    return df


def load_watchlist() -> pd.DataFrame:
    """加载股票池"""
    if not WATCHLIST_PATH.exists():
        print("[screener] 股票池文件不存在，需要先运行 update_watchlist()")
        return pd.DataFrame()
    return pd.read_csv(WATCHLIST_PATH)


if __name__ == "__main__":
    update_watchlist()
