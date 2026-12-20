from datetime import datetime, timedelta
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

# 波段高点，波段低点
# ==========================================
# 1. 全局变量配置（只需修改这里的代码即可）
# ==========================================
TICKER = "5801.T"
TODAY_STR = datetime.now().strftime("%Y%m%d")
CSV_FILENAME = f"{TICKER}-{TODAY_STR}.csv"
CHART_FILENAME = f"{TICKER}-{TODAY_STR}_basing_points.png"

LOOKBACK = 4
BREAKOUT_PCT = 0.015


def fetch_half_year_yfinance(ticker: str) -> pd.DataFrame:
    """使用 yfinance 下载约半年（183 天）日线数据并标准化列名。"""
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=183)

    df = yf.download(
        ticker,
        start=start_dt.strftime("%Y-%m-%d"),
        end=(end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
        auto_adjust=False,
        progress=False,
    )

    if df is None or df.empty:
        raise ValueError(f"yfinance 未返回 {ticker} 的有效行情数据，请检查代码或网络环境。")

    df = df.reset_index()

    # 兼容新版 yfinance 可能返回的 MultiIndex 列名，如 ('Close', '5801.T')
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [col[0] if isinstance(col, tuple) else col for col in df.columns]

    # 兼容部分版本索引重置后日期列名为 'Datetime' 或 'index'
    if "Date" not in df.columns:
        for candidate in ("Datetime", "index"):
            if candidate in df.columns:
                df = df.rename(columns={candidate: "Date"})
                break

    df["Date"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    needed_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
    return df[needed_cols].dropna(subset=["Close"]).sort_values("Date").reset_index(drop=True)


def analyze_basing_points_from_csv(
    csv_path: str,
    lookback: int = 4,
    breakout_pct: float = 0.015,
) -> pd.DataFrame:
    """从保存的 CSV 读取数据，识别波段高点、波段低点与迈吉基准点。"""
    df = pd.read_csv(csv_path)
    df["Date"] = pd.to_datetime(df["Date"])

    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    closes = df["Close"].to_numpy(dtype=float)
    n = len(df)

    swing_high = np.full(n, np.nan)
    swing_low = np.full(n, np.nan)

    for i in range(lookback, n - lookback):
        win_h = highs[i - lookback : i + lookback + 1]
        win_l = lows[i - lookback : i + lookback + 1]
        if highs[i] == np.max(win_h) and np.sum(win_h == highs[i]) == 1:
            swing_high[i] = highs[i]
        if lows[i] == np.min(win_l) and np.sum(win_l == lows[i]) == 1:
            swing_low[i] = lows[i]

    df["swing_high"] = swing_high
    df["swing_low"] = swing_low
    df["basing_point"] = np.nan

    cand_low = None
    cand_idx = None
    last_sh = None

    for i in range(n):
        if not np.isnan(df["swing_low"].iloc[i]):
            cand_low = float(df["swing_low"].iloc[i])
            cand_idx = i
        if not np.isnan(df["swing_high"].iloc[i]):
            last_sh = float(df["swing_high"].iloc[i])

        if (
            last_sh is not None
            and cand_low is not None
            and cand_idx is not None
            and cand_idx < i
            and closes[i] > last_sh * (1.0 + breakout_pct)
        ):
            df.iat[cand_idx, df.columns.get_loc("basing_point")] = cand_low
            cand_low = None
            cand_idx = None
            last_sh = None

    return df


def plot_basing_points(df: pd.DataFrame, ticker: str, output_png: str) -> None:
    """绘制收盘价、波段高低点与迈吉基准点。"""
    plt.figure(figsize=(12, 6), dpi=130)
    plt.plot(df["Date"], df["Close"], label="Close", color="#1f77b4", linewidth=1.6)

    sh_mask = df["swing_high"].notna()
    sl_mask = df["swing_low"].notna()
    bp_mask = df["basing_point"].notna()

    plt.scatter(
        df.loc[sh_mask, "Date"],
        df.loc[sh_mask, "swing_high"],
        marker="^",
        s=80,
        color="#d62728",
        label="Swing High",
        zorder=4,
    )
    plt.scatter(
        df.loc[sl_mask, "Date"],
        df.loc[sl_mask, "swing_low"],
        marker="v",
        s=80,
        color="#2ca02c",
        label="Swing Low",
        zorder=4,
    )
    plt.scatter(
        df.loc[bp_mask, "Date"],
        df.loc[bp_mask, "basing_point"],
        marker="o",
        s=115,
        facecolors="none",
        edgecolors="#ff7f0e",
        linewidths=2.2,
        label="Magee Basing Point",
        zorder=5,
    )

    for _, row in df[bp_mask].iterrows():
        plt.annotate(
            f"BP: {row['basing_point']:.1f}",
            xy=(row["Date"], row["basing_point"]),
            xytext=(0, -18),
            textcoords="offset points",
            ha="center",
            fontsize=8.5,
            color="#b85600",
        )

    plt.title(f"{ticker} (~6M via yfinance) - Swing High/Low & Magee Basing Points")
    plt.xlabel("Date")
    plt.ylabel("Price")
    plt.grid(True, linestyle="--", alpha=0.4)
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(output_png)
    plt.show()
    plt.close()


def main() -> None:
    raw_df = fetch_half_year_yfinance(TICKER)
    raw_df.to_csv(CSV_FILENAME, index=False, encoding="utf-8-sig")
    print(f"已导出 CSV: {Path(CSV_FILENAME).resolve()} (共 {len(raw_df)} 行)")

    analyzed_df = analyze_basing_points_from_csv(
        CSV_FILENAME,
        lookback=LOOKBACK,
        breakout_pct=BREAKOUT_PCT,
    )

    print("\n--- 波段高点（Swing High）---")
    print(analyzed_df.loc[analyzed_df["swing_high"].notna(), ["Date", "swing_high"]].to_string(index=False))

    print("\n--- 波段低点（Swing Low）---")
    print(analyzed_df.loc[analyzed_df["swing_low"].notna(), ["Date", "swing_low"]].to_string(index=False))

    print("\n--- 迈吉基准点（Basing Point）---")
    print(analyzed_df.loc[analyzed_df["basing_point"].notna(), ["Date", "Close", "basing_point"]].to_string(index=False))

    plot_basing_points(analyzed_df, TICKER, CHART_FILENAME)
    print(f"\n已生成图表: {Path(CHART_FILENAME).resolve()}")


if __name__ == "__main__":
    main()