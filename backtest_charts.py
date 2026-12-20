"""
读取 stocklist 表 A 列的股票代码，下载最近 10 年的日线收盘价（不足 10 年则有多少取多少），
画出：收盘价 + 5日均线 + 200日均线，每只股票保存一张 PNG 到 charts 文件夹。
日股量化回测 + 新 Excel 报表统一导出 + 均线走势图批量生成

短线策略回测：5日线 / 20日线 / 75日线 多头排列
  买入：三条线变成「5日线 > 20日线 > 75日线」的当天（此前一天不满足），
        收盘确认，次日开盘价买入
  卖出：持仓期间满足任一条件，次日开盘价卖出
        1) 不再满足「5日线 > 20日线 > 75日线」（任何一条线的顺序被打破）
        2) 单日跌幅：当天收盘价较前一天收盘价下跌 >= DAILY_DROP（默认6%）

读取 stocklist 表 A 列的股票代码，下载最近 10 年的日线收盘价（不足 10 年则有多少取多少），
画出：上方【收盘价 + 快均线 + 慢均线】、下方【对应当日成交量柱状图】，每只股票保存一张 PNG 到指定文件夹。
日股量化回测 + 新 Excel 报表统一导出 + 量价均线走势图批量生成
"""
"""
读取 stocklist 表 A 列的股票代码，下载最近 10 年的日线收盘价（不足 10 年则有多少取多少），
画出：上方【收盘价 + 快均线 + 慢均线】、下方【对应当日成交量柱状图】，每只股票保存一张 PNG 到指定文件夹。
日股量化回测 + 新 Excel 报表统一导出 + 量价均线走势图批量生成
"""

from datetime import date
from pathlib import Path
import re
import sys

import matplotlib.pyplot as plt
import pandas as pd
import yfinance as yf

# ==============================================================================
# 1. 全局参数配置区
# ==============================================================================
STOCKLIST_BASENAME = "stocklist"          # 自动查找 stocklist.xlsx / .xls / .csv
FALLBACK_TICKERS = [                    # 未找到表格时使用的默认代码列表（仅代码）
    "7011",
]

BACKTEST_YEARS = 5                      # 策略回测年数
PLOT_YEARS = 10                         # 走势图回溯年数
WARMUP_DAYS = 400                       # 计算长均线预热历史天数

MA_FAST = 20                            # 快均线周期变量
MA_SLOW = 200                           # 慢均线周期变量
VOL_MA_PERIOD = 20                      # 成交量均线周期变量

DAILY_DROP = 0.10                       # 单日跌幅止损阈值（相对前一日收盘价，0.10 = 10%）
FEE = 0.0                               # 单边交易手续费率（如 0.001 = 0.1%）

RUN_DATE = date.today().strftime("%Y%m%d")  # 今日日期（如 20261129；如需 2026-11-29 可改 "%Y-%m-%d"）
EXCEL_PREFIX = "backtest_result"        # 导出新 Excel 的前缀名
EXCEL_OUTPUT_FILE = f"{EXCEL_PREFIX}_MA{MA_FAST}_MA{MA_SLOW}_{RUN_DATE}.xlsx"
SHEET_SUMMARY = "策略汇总"                # Excel 汇总表 Sheet 名
SHEET_TRADES = "交易明细"                 # Excel 明细表 Sheet 名

CHARTS_DIR = Path("chart-EMA20-EMA200卖出策略检验图")  # 图片保存目录
CHART_DPI = 150                         # 图片分辨率
FIG_SIZE = (13, 8)                      # 上下双图画布尺寸（宽, 高）
HEIGHT_RATIOS = [3, 1]                  # 上方价格图与下方成交量图的高度比例
VOL_BAR_WIDTH = 1.2                     # 成交量柱状图宽度（天）

FONT_CANDIDATES = [                     # 中文字体回退列表
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "Arial Unicode MS",
    "Noto Sans CJK SC",
    "DejaVu Sans",
]
# ==============================================================================

plt.rcParams["font.sans-serif"] = FONT_CANDIDATES
plt.rcParams["axes.unicode_minus"] = False


def normalize_ticker(raw_code: str) -> str:
  """标准化股票代码：4位东证代码自动补 .T，其余原样保留。"""
  code = str(raw_code).strip().upper()
  if re.fullmatch(r"\d+\.0", code):
    code = code[:-2]
  if re.fullmatch(r"\d{3}[0-9A-Z]", code):
    code = f"{code}.T"
  return code


def find_stocklist_file(cli_arg: str | None = None) -> Path | None:
  """查找指定表格或默认 stocklist.* 文件。"""
  if cli_arg:
    p = Path(cli_arg)
    if not p.exists():
      sys.exit(f"未找到指定文件: {p}")
    return p
  for ext in (".xlsx", ".xls", ".csv"):
    p = Path(f"{STOCKLIST_BASENAME}{ext}")
    if p.exists():
      return p
  return None


def load_tickers_only(cli_arg: str | None = None) -> list[str]:
  """仅读取表格第一列（A列）的股票代码；若无表格则使用 FALLBACK_TICKERS。"""
  table_path = find_stocklist_file(cli_arg)
  if table_path is None:
    print(f"未找到 {STOCKLIST_BASENAME}.xlsx/.xls/.csv，使用内置 FALLBACK_TICKERS。")
    return [normalize_ticker(c) for c in FALLBACK_TICKERS]

  if table_path.suffix.lower() == ".csv":
    try:
      df = pd.read_csv(
          table_path, header=None, dtype=str, usecols=[0], encoding="utf-8-sig"
      )
    except UnicodeDecodeError:
      df = pd.read_csv(
          table_path, header=None, dtype=str, usecols=[0], encoding="gbk"
      )
  else:
    df = pd.read_excel(table_path, header=None, dtype=str, usecols=[0])

  tickers: list[str] = []
  for val in df.iloc[:, 0].dropna():
    s = str(val).strip().upper()
    if not s or not s.isascii():
      continue
    if re.fullmatch(r"\d+\.0", s):
      s = s[:-2]
    if s in ("CODE", "SYMBOL", "TICKER", "ID"):
      continue
    code = normalize_ticker(s)
    if code not in tickers:
      tickers.append(code)

  print(f"从 {table_path} 第一列读取到 {len(tickers)} 只股票代码。")
  return tickers


def run_backtest_for_df(
    df: pd.DataFrame, start_ts: pd.Timestamp
) -> pd.DataFrame:
  """执行 MA_FAST / MA_SLOW 金叉买入、死叉或单日跌幅止损卖出回测。"""
  close = df["Close"]
  open_ = df["Open"]
  ma_fast = close.rolling(MA_FAST).mean()
  ma_slow = close.rolling(MA_SLOW).mean()

  above = (ma_fast > ma_slow).fillna(False)
  prev_valid = ma_slow.shift(1).notna()
  cross_up = above & ~above.shift(1, fill_value=False) & prev_valid

  dates = df.index
  trades = []
  pos = None

  for i in range(len(dates) - 1):
    d = dates[i]
    if d < start_ts:
      continue
    nxt_open = open_.iloc[i + 1]
    nxt_date = dates[i + 1]

    if pos is None:
      if cross_up.iloc[i]:
        pos = {
            "buy_date": nxt_date,
            "buy_price": nxt_open * (1 + FEE),
            "buy_idx": i + 1,
        }
    else:
      reason = None
      day_ret = close.iloc[i] / close.iloc[i - 1] - 1
      if i > pos["buy_idx"] and day_ret <= -DAILY_DROP:
        reason = f"单日跌幅{day_ret:.1%}"
      elif ma_fast.iloc[i] < ma_slow.iloc[i]:
        reason = f"{MA_FAST}日线<{MA_SLOW}日线"

      if reason:
        sell_price = nxt_open * (1 - FEE)
        trades.append({
            "买入日期": pos["buy_date"].date(),
            "买入价": round(float(pos["buy_price"]), 2),
            "卖出日期": nxt_date.date(),
            "卖出价": round(float(sell_price), 2),
            "持有天数(自然日)": (nxt_date - pos["buy_date"]).days,
            "持有天数(交易日)": (i + 1) - pos["buy_idx"],
            "收益率%": round(
                (float(sell_price) / float(pos["buy_price"]) - 1) * 100, 2
            ),
            "卖出原因": reason,
            "状态": "已平仓",
        })
        pos = None

  if pos is not None:
    last_price = close.iloc[-1]
    last_date = dates[-1]
    trades.append({
        "买入日期": pos["buy_date"].date(),
        "买入价": round(float(pos["buy_price"]), 2),
        "卖出日期": last_date.date(),
        "卖出价": round(float(last_price), 2),
        "持有天数(自然日)": (last_date - pos["buy_date"]).days,
        "持有天数(交易日)": len(dates) - 1 - pos["buy_idx"],
        "收益率%": round(
            (float(last_price) / float(pos["buy_price"]) - 1) * 100, 2
        ),
        "卖出原因": "期末未平仓(按最新收盘价)",
        "状态": "持仓中",
    })

  return pd.DataFrame(trades)


def save_ma_chart(
    ticker: str, df_plot_full: pd.DataFrame, plot_cutoff: pd.Timestamp
) -> Path | None:
  """绘制上方【收盘价 + MA_FAST + MA_SLOW】、下方【当日成交量】，并按【代码_MA_FAST_MA_SLOW.png】保存。"""
  if df_plot_full is None or df_plot_full.empty:
    print(f"[跳过画图] {ticker}: 无行情数据")
    return None

  df_clean = df_plot_full.dropna(subset=["Close"]).copy()
  if df_clean.empty:
    print(f"[跳过画图] {ticker}: 收盘价为空")
    return None

  df_clean["MA_FAST_VAL"] = df_clean["Close"].rolling(MA_FAST).mean()
  df_clean["MA_SLOW_VAL"] = df_clean["Close"].rolling(MA_SLOW).mean()
  if "Volume" in df_clean.columns:
    df_clean["VOL_MA_VAL"] = df_clean["Volume"].rolling(VOL_MA_PERIOD).mean()

  df_win = df_clean[df_clean.index >= plot_cutoff].copy()
  if df_win.empty:
    df_win = df_clean.copy()

  close = df_win["Close"]
  ma_fast_series = df_win["MA_FAST_VAL"]
  ma_slow_series = df_win["MA_SLOW_VAL"]
  years_avail = (close.index[-1] - close.index[0]).days / 365.25

  fig, (ax_price, ax_vol) = plt.subplots(
      2,
      1,
      figsize=FIG_SIZE,
      sharex=True,
      gridspec_kw={"height_ratios": HEIGHT_RATIOS},
  )

  # --- 上图：收盘价与双均线 ---
  ax_price.plot(
      close.index, close.values, color="#4a4a4a", linewidth=1.0, label="收盘价"
  )
  ax_price.plot(
      ma_fast_series.index,
      ma_fast_series.values,
      color="#e8590c",
      linewidth=1.1,
      label=f"{MA_FAST}日均线",
  )
  ax_price.plot(
      ma_slow_series.index,
      ma_slow_series.values,
      color="#1971c2",
      linewidth=1.6,
      label=f"{MA_SLOW}日均线",
  )

  period_note = (
      f"（{years_avail:.1f}年数据）"
      if years_avail < PLOT_YEARS - 0.1
      else f"（近{PLOT_YEARS}年）"
  )
  ax_price.set_title(f"{ticker}  {period_note}", fontsize=14)
  ax_price.set_ylabel("价格（复权，当地货币）")
  ax_price.grid(alpha=0.3)
  ax_price.legend(loc="upper left")

  # --- 下图：对应当日成交量柱状图 ---
  if "Volume" in df_win.columns and df_win["Volume"].notna().any():
    vol = df_win["Volume"].fillna(0)
    if "Open" in df_win.columns and df_win["Open"].notna().any():
      is_up = df_win["Close"] >= df_win["Open"]
    else:
      is_up = df_win["Close"].diff().fillna(0) >= 0

    bar_colors = ["#d9480f" if up else "#2b8a3e" for up in is_up]
    ax_vol.bar(
        vol.index,
        vol.values,
        color=bar_colors,
        width=VOL_BAR_WIDTH,
        alpha=0.75,
        label="当日成交量",
    )
    if "VOL_MA_VAL" in df_win.columns:
      ax_vol.plot(
          df_win.index,
          df_win["VOL_MA_VAL"].values,
          color="#495057",
          linewidth=1.0,
          label=f"{VOL_MA_PERIOD}日均量",
      )
    ax_vol.set_ylabel("成交量")
    ax_vol.grid(alpha=0.3)
    ax_vol.legend(loc="upper left")
  else:
    ax_vol.text(
        0.5,
        0.5,
        "无成交量数据",
        transform=ax_vol.transAxes,
        ha="center",
        va="center",
    )

  fig.tight_layout()

  CHARTS_DIR.mkdir(parents=True, exist_ok=True)
  ticker_safe = ticker.replace(".", "_")
  out_path = CHARTS_DIR / f"{ticker_safe}_MA{MA_FAST}_MA{MA_SLOW}_{RUN_DATE}.png"
  fig.savefig(out_path, dpi=CHART_DPI)
  plt.close(fig)
  print(f"[图表已保存] {out_path}")
  return out_path


def export_excel_report(
    summary_df: pd.DataFrame, trades_df: pd.DataFrame, excel_path: str
) -> None:
  """将回测汇总与交易明细统一写入同一个新的 Excel 文件。"""
  with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
    summary_df.to_excel(writer, sheet_name=SHEET_SUMMARY, index=False)
    if trades_df is not None and not trades_df.empty:
      trades_df.to_excel(writer, sheet_name=SHEET_TRADES, index=False)
    else:
      pd.DataFrame(columns=["提示"]).to_excel(
          writer, sheet_name=SHEET_TRADES, index=False
      )
  print(f"[新 Excel 已保存] {Path(excel_path).resolve()}")


def main() -> None:
  cli_table = sys.argv[1] if len(sys.argv) > 1 else None
  tickers = load_tickers_only(cli_table)
  if not tickers:
    sys.exit("第一列未读取到任何股票代码。")

  end_ts = pd.Timestamp.today().normalize()
  bt_start_ts = end_ts - pd.DateOffset(years=BACKTEST_YEARS)
  bt_download_start = bt_start_ts - pd.DateOffset(days=WARMUP_DAYS)
  plot_download_start = end_ts - pd.DateOffset(
      years=PLOT_YEARS, days=WARMUP_DAYS
  )
  plot_cutoff = end_ts - pd.DateOffset(years=PLOT_YEARS)

  summary_rows = []
  all_trades = []

  for ticker in tickers:
    # 1) 回测
    df_bt = yf.download(
        ticker,
        start=bt_download_start,
        end=end_ts + pd.Timedelta(days=1),
        auto_adjust=True,
        progress=False,
    )
    if df_bt is None or df_bt.empty:
      print(f"[跳过回测] {ticker}: 下载失败")
      continue
    if isinstance(df_bt.columns, pd.MultiIndex):
      df_bt.columns = df_bt.columns.get_level_values(0)
    df_bt = df_bt.dropna(subset=["Open", "Close"])

    trades = run_backtest_for_df(df_bt, bt_start_ts)
    period_df = df_bt[df_bt.index >= bt_start_ts]
    buy_hold_pct = (
        (float(period_df["Close"].iloc[-1]) / float(period_df["Open"].iloc[0]) - 1)
        * 100
        if not period_df.empty
        else 0.0
    )

    if trades.empty:
      summary_rows.append({
          "代码": ticker,
          "买入次数": 0,
          "卖出次数": 0,
          "胜率%": None,
          "策略累计收益%": 0.0,
          "平均持有天数": None,
          "买入持有收益%": round(buy_hold_pct, 2),
      })
    else:
      trades_tagged = trades.copy()
      trades_tagged.insert(0, "代码", ticker)
      all_trades.append(trades_tagged)

      closed_cnt = int((trades["状态"] == "已平仓").sum())
      cum_pct = float(((1 + trades["收益率%"] / 100).prod() - 1) * 100)
      summary_rows.append({
          "代码": ticker,
          "买入次数": len(trades),
          "卖出次数": closed_cnt,
          "胜率%": round(float((trades["收益率%"] > 0).mean() * 100), 1),
          "策略累计收益%": round(cum_pct, 2),
          "平均持有天数": round(float(trades["持有天数(自然日)"].mean()), 1),
          "买入持有收益%": round(buy_hold_pct, 2),
      })

    # 2) 画图
    df_plot_full = yf.download(
        ticker,
        start=plot_download_start,
        end=end_ts + pd.Timedelta(days=1),
        auto_adjust=True,
        progress=False,
    )
    if df_plot_full is not None and not df_plot_full.empty:
      if isinstance(df_plot_full.columns, pd.MultiIndex):
        df_plot_full.columns = df_plot_full.columns.get_level_values(0)
      save_ma_chart(ticker, df_plot_full, plot_cutoff)

  summary_df = pd.DataFrame(summary_rows)
  trades_df = (
      pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame()
  )

  pd.set_option(
      "display.width",
      200,
      "display.max_columns",
      30,
      "display.unicode.east_asian_width",
      True,
  )
  if not summary_df.empty:
    print(f"\n===== 每只股票回测汇总（MA{MA_FAST} / MA{MA_SLOW}）=====")
    print(summary_df.to_string(index=False))
    print(
        f"\n等权平均：策略累计收益 {summary_df['策略累计收益%'].mean():.2f}%  |  "
        f"买入持有 {summary_df['买入持有收益%'].mean():.2f}%"
    )

  if not trades_df.empty:
    print("\n===== 每笔交易明细 =====")
    print(trades_df.to_string(index=False))

  export_excel_report(summary_df, trades_df, EXCEL_OUTPUT_FILE)


if __name__ == "__main__":
  main()