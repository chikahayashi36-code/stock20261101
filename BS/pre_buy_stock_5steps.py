from dataclasses import dataclass
import math
from typing import Dict, List, Optional

import pandas as pd
import yfinance as yf


@dataclass
class BuyPlanConfig:
    total_capital_jpy: float = 5_000_000.0  # 总可用资金（默认 500 万日元）
    max_position_pct: float = 15.0        # 单只股票最大仓位占比（%）
    risk_per_trade_pct: float = 1.5       # 单笔交易最大风险预算（占总资金 %）
    stop_loss_pct: float = 8.0            # 预设止损幅度（%）
    lot_size: int = 100                   # 日股最小交易单位（1单元 = 100股）


DEFAULT_WATCHLIST = [
    {"ticker": "2914.T", "name": "JT", "sector": "食品/烟草", "theme": "高股息/内需防御"},
    {"ticker": "6758.T", "name": "索尼", "sector": "消费电子", "theme": "娱乐内容+传感器"},
    {"ticker": "8035.T", "name": "东京电子", "sector": "半导体设备", "theme": "晶圆制造设备/周期"},
    {"ticker": "6146.T", "name": "DISCO", "sector": "半导体设备", "theme": "切割研磨设备/周期"},
    {"ticker": "5016.T", "name": "JX金属", "sector": "非铁金属", "theme": "溅射靶材/有色金属"},
    {"ticker": "5801.T", "name": "古河电工", "sector": "非铁金属", "theme": "光通信/电力线缆"},
]


def _get_field(series: pd.Series, names: List[str], default: float = 0.0) -> float:
    """安全提取财报字段（兼容不同财报的字段命名差异）。"""
    for name in names:
        if name in series.index and pd.notna(series[name]):
            return float(series[name])
    return float(default)


# ==============================================================================
# 第一步：买什么（观察候选池的板块、市值与近期涨跌表现）
# ==============================================================================
def step1_screen_universe(watchlist: Optional[List[Dict]] = None) -> pd.DataFrame:
    items = watchlist or DEFAULT_WATCHLIST
    rows = []

    print("\n【第一步：买什么 —— 候选池板块与行情概览】")
    for item in items:
        ticker = item["ticker"]
        price = None
        pct_change = 0.0
        market_cap = 0.0

        try:
            tk = yf.Ticker(ticker)
            info = tk.info or {}
            price = info.get("currentPrice") or info.get("regularMarketPrice")
            raw_pct = info.get("regularMarketChangePercent")
            if raw_pct is not None:
                pct_change = round(float(raw_pct) * 100, 2)
            else:
                hist = tk.history(period="5d")
                closes = (
                    hist["Close"].dropna()
                    if hist is not None and not hist.empty
                    else pd.Series(dtype=float)
                )
                if len(closes) >= 2 and closes.iloc[-2] != 0:
                    pct_change = round(
                        ((closes.iloc[-1] - closes.iloc[-2]) / closes.iloc[-2]) * 100, 2
                    )
            if price is None:
                hist = tk.history(period="5d")
                closes = (
                    hist["Close"].dropna()
                    if hist is not None and not hist.empty
                    else pd.Series(dtype=float)
                )
                if not closes.empty:
                    price = float(closes.iloc[-1])
            market_cap = float(info.get("marketCap") or 0.0)
        except Exception as exc:
            print(f"  ⚠️ {ticker} 行情获取异常: {exc}")

        rows.append({
            "代码": ticker,
            "名称": item["name"],
            "板块": item["sector"],
            "核心逻辑标签": item["theme"],
            "现价": round(price, 2) if price is not None else None,
            "近期涨跌(%)": pct_change,
            "市值": market_cap,
        })

    df_univ = pd.DataFrame(rows)
    print(df_univ.to_string(index=False))
    print("  💡 提示：热力图与涨跌幅反映盘面情绪，切忌仅因单日大涨而追高。")
    return df_univ


# ==============================================================================
# 第二步 ~ 第五步：单只股票买入前完整评估（含财务闯关 + PBR 性价比 + 仓位计算）
# ==============================================================================
def analyze_pre_buy_stock(ticker_symbol: str, config: BuyPlanConfig) -> Optional[Dict]:
    print(f"\n{'=' * 52}")
    print(f" 正在买入前评估目标公司: {ticker_symbol.upper()}")
    print(f"{'=' * 52}")

    try:
        stock = yf.Ticker(ticker_symbol)

        # 1. 获取基本面价格与估值数据
        info = stock.info or {}
        current_price = info.get("currentPrice") or info.get("regularMarketPrice")
        pbr = info.get("priceToBook")
        pe = info.get("trailingPE")
        div_yield = info.get("dividendYield")
        company_name = info.get("longName") or info.get("shortName") or ticker_symbol

        hist = stock.history(period="1y")
        closes = (
            hist["Close"].dropna()
            if hist is not None and not hist.empty
            else pd.Series(dtype=float)
        )
        if current_price is None and not closes.empty:
            current_price = float(closes.iloc[-1])

        if current_price is None or float(current_price) <= 0:
            print("❌ 无法获取有效当前股价，终止仓位计算。")
            return None

        price = float(current_price)

        print(f"公司名称: {company_name}")
        print(f"当前股价: {price:.2f}")
        print(f"市净率 (PBR): {pbr}")

        # 2. 获取资产负债表（取最近一期数据）
        bs = stock.balance_sheet
        if bs is None or bs.empty:
            print("❌ 错误：无法获取该公司的资产负债表数据。")
            return None

        latest_bs = bs.iloc[:, 0]

        total_assets = _get_field(latest_bs, ["Total Assets", "TotalAssets"])
        total_liab = _get_field(
            latest_bs, ["Total Liabilities Net Minority Interest", "Total Liabilities"]
        )
        equity = _get_field(
            latest_bs,
            ["Stockholders Equity", "Common Stock Equity", "Total Stockholder Equity"],
        )
        current_assets = _get_field(latest_bs, ["Total Current Assets", "CurrentAssets"])
        current_liab = _get_field(
            latest_bs, ["Total Current Liabilities", "CurrentLiabilities"]
        )
        inventory = _get_field(latest_bs, ["Inventory", "Inventories"])
        fixed_assets = _get_field(
            latest_bs,
            ["Net PPE", "Property Plant And Equipment", "Properties", "Fixed Assets"],
        )
        long_term_debt = _get_field(
            latest_bs, ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"]
        )

        if total_assets == 0 or equity == 0:
            print("⚠️ 警告：部分核心财务字段缺失，计算结果可能不准确，请参考原始报表")

        # --- 第二步：财务核心数据与偿债/资本结构闯关 ---
        print("\n【第二步：赚钱与财务健康度摘要】")
        print(f"总资产: {total_assets:,.0f}")
        print(f"股东权益 (自己资本): {equity:,.0f}")
        print(f"总负债: {total_liab:,.0f}")
        print(f"流动资产: {current_assets:,.0f} | 流动负债: {current_liab:,.0f}")
        print(f"固定资产: {fixed_assets:,.0f} | 长期负债: {long_term_debt:,.0f}")

        print("\n================ 🤖 智能筛选闯关结果 ================")

        # 第一关：自己资本比率
        equity_ratio = (equity / total_assets) * 100 if total_assets > 0 else 0.0
        print(
            f"【第一关】自己资本比率: {equity_ratio:.2f}% "
            "(安全线: 建议 >= 20%~30%，低于 10% 极度危险)"
        )
        if equity_ratio < 10:
            print("  🛑 结果: 淘汰！杠杆加太高，公司债务过重，随时有破产风险！")
            return None
        print("  ✅ 通过！财务结构稳健，进入下一关。")

        # 第二关：短期偿债能力
        current_ratio = (current_assets / current_liab) * 100 if current_liab > 0 else 0.0
        quick_ratio = (
            ((current_assets - inventory) / current_liab) * 100 if current_liab > 0 else 0.0
        )
        print(f"【第二关】流动比率: {current_ratio:.2f}%")
        print(f"【第二关】速动比率 (当座比例): {quick_ratio:.2f}% (安全线: 建议 > 100%)")
        if current_ratio < 100 or quick_ratio < 100:
            print(
                "  ⚠️ 警告: 短期现金可能周转不灵，短期还债有压力"
                "（存货变现慢或流动资产不足）。"
            )
        else:
            print("  ✅ 通过！短期资金充裕，手头宽裕。")

        # 第三关：长期资金结构
        long_term_capital = equity + long_term_debt
        fixed_suitability = (
            (fixed_assets / long_term_capital) * 100 if long_term_capital > 0 else 999.0
        )
        print(f"【第三关】固定长期适合率: {fixed_suitability:.2f}% (安全线: 必须 <= 100%)")
        if fixed_suitability > 100:
            print(
                "  ⚠️ 警告: 长期资产超出了长期资金，"
                "公司可能挪用了短期借款来买设备！"
            )
        else:
            print("  ✅ 通过！长期资产完全由长期稳定资金支撑，完美。")

        # --- 第三步：市场估值与性价比判断（整合 PBR + PE + 股息率） ---
        print("\n【第三步：市场估值与性价比判断】")
        pe_str = f"{float(pe):.2f}" if pe is not None else "未知"
        div_str = f"{float(div_yield) * 100:.2f}%" if div_yield is not None else "未知"
        print(f"  PBR: {pbr} | PE(TTM): {pe_str} | 股息率参考: {div_str}")

        if pbr is None:
            print("  ℹ️ 提示: 未能获取到实时的 PBR 数据。")
        elif float(pbr) < 1:
            print("  🔍 【发现破净股 (PBR < 1)】：触发捡漏条件！但必须人工甄别：")
            print("     - 检查它是否是连续多年亏损的‘价值陷阱’（如果是，坚决不买）")
            print("     - 检查它账面是否有大量现金/安全资产或行业周期是否见底")
        else:
            print(
                f"  ℹ️ PBR 正常 ({float(pbr):.2f} > 1)，"
                "属于常规市价，按基本面好坏自行判断。"
            )

        # --- 第四步：近期趋势与事件风险检查 ---
        print("\n【第四步：近期趋势与催化/风险检查】")
        if len(closes) >= 200:
            sma200 = float(closes.rolling(200).mean().iloc[-1])
            trend_desc = "在 200 日均线上方" if price >= sma200 else "在 200 日均线下方"
            print(f"  均线位置: 现价 {price:.2f} {trend_desc}（SMA200 = {sma200:.2f}）")
        elif not closes.empty:
            print(f"  近 {len(closes)} 个交易日价格区间: {closes.min():.2f} ~ {closes.max():.2f}")
        print("  ⚠️ 提醒: 下单前请核查近期财报发布日、除权除息日及成交量流动性。")

        # --- 第五步：定买多少（仓位与日股整手计算） ---
        print("\n【第五步：定买多少 —— 仓位与整手计算】")
        max_budget_by_cap = config.total_capital_jpy * (config.max_position_pct / 100.0)
        max_risk_amount = config.total_capital_jpy * (config.risk_per_trade_pct / 100.0)
        stop_loss_per_share = price * (config.stop_loss_pct / 100.0)

        shares_by_cap = math.floor(max_budget_by_cap / price)
        shares_by_risk = (
            math.floor(max_risk_amount / stop_loss_per_share)
            if stop_loss_per_share > 0
            else shares_by_cap
        )

        raw_target_shares = max(0, min(shares_by_cap, shares_by_risk))
        final_shares = (raw_target_shares // config.lot_size) * config.lot_size
        actual_cost = final_shares * price
        actual_weight_pct = (
            (actual_cost / config.total_capital_jpy) * 100
            if config.total_capital_jpy > 0
            else 0.0
        )
        stop_price = price * (1.0 - config.stop_loss_pct / 100.0)
        est_max_loss = final_shares * stop_loss_per_share

        print(
            f"  总资金: {config.total_capital_jpy:,.0f} | "
            f"单票上限: {config.max_position_pct:.1f}% | "
            f"止损线: -{config.stop_loss_pct:.1f}% ({stop_price:.2f})"
        )
        print(
            f"  按仓位上限可买: {shares_by_cap} 股 | "
            f"按单笔风险预算可买: {shares_by_risk} 股"
        )
        print(
            f"  按 {config.lot_size} 股/手取整后建议买入: "
            f"{final_shares} 股（{final_shares // config.lot_size} 手）"
        )
        print(
            f"  预计投入金额: {actual_cost:,.0f}（实际仓位 {actual_weight_pct:.2f}%） | "
            f"止损预计最大亏损: {est_max_loss:,.0f}"
        )

        if final_shares == 0:
            print(
                "  ℹ️ 当前参数下不足 1 手（100 股），"
                "可考虑调整单票仓位上限、止损幅度或分批累积资金。"
            )

        print(f"\n{'=' * 52}")
        print("🏁 综合评估完成：该公司通过了核心财务稳健性测试！")
        print(f"{'=' * 52}")

        return {
            "ticker": ticker_symbol,
            "name": company_name,
            "price": price,
            "pbr": pbr,
            "suggested_shares": final_shares,
            "estimated_cost": actual_cost,
            "actual_weight_pct": round(actual_weight_pct, 2),
        }

    except Exception as e:
        print(f"❌ 运行出错，请检查股票代码或网络连接: {e}")
        return None


if __name__ == "__main__":
    # 第一步：先看候选池概览
    step1_screen_universe()

    # 配置你的买入仓位与风控参数
    plan_config = BuyPlanConfig(
        total_capital_jpy=5_000_000.0,  # 总资金（日元）
        max_position_pct=15.0,          # 单票最大占比（%）
        risk_per_trade_pct=1.5,         # 单笔最大风险预算（%）
        stop_loss_pct=8.0,              # 止损幅度（%）
        lot_size=100,                   # 日股 100 股/手
    )

    # 第二步 ~ 第五步：对目标股票做买入前评估（可改为 "5464.T"、"2914.T"、"5016.T" 等）
    analyze_pre_buy_stock("5464.T", plan_config)