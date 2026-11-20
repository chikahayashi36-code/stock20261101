from datetime import date, timedelta
import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import MACD, SMAIndicator
import yfinance as yf

# 1. 配置参数（end_date 自动读取电脑本地当前日期 + 1 天，确保包含当日收盘数据）
stock_symbol = "290A.T"  # 可替换为其他日股代码，如 7203.T、9984.T
start_date = "2025-01-01"
today_local = date.today()
today_str = today_local.strftime("%Y-%m-%d")
end_date = (today_local + timedelta(days=1)).strftime("%Y-%m-%d")

print(f"正在获取日股 {stock_symbol} 的历史行情数据（区间: {start_date} ~ {end_date}）...")
df = yf.download(stock_symbol, start=start_date, end=end_date)

# 兼容不同版本 yfinance 的列名多重索引（MultiIndex）问题
if isinstance(df.columns, pd.MultiIndex):
  df.columns = df.columns.get_level_values(0)

# 2. 计算技术指标 (MACD, RSI, 趋势均线: 5日 / 22日 / 75日 / 200日)
print("正在计算 MACD、RSI 及 5/22/75/200 日均线指标...")

# RSI (14日)
rsi_indicator = RSIIndicator(close=df["Close"], window=14)
df["RSI"] = rsi_indicator.rsi()

# MACD (12, 26, 9)
macd_indicator = MACD(
    close=df["Close"], window_slow=26, window_fast=12, window_sign=9
)
df["MACD"] = macd_indicator.macd()
df["MACD_Signal"] = macd_indicator.macd_signal()
df["MACD_Diff"] = macd_indicator.macd_diff()

# 均线组合（5日 / 22日 / 75日 / 200日）
df["SMA_5"] = SMAIndicator(close=df["Close"], window=5).sma_indicator()
df["SMA_22"] = SMAIndicator(close=df["Close"], window=22).sma_indicator()
df["SMA_75"] = SMAIndicator(close=df["Close"], window=75).sma_indicator()
df["SMA_200"] = SMAIndicator(close=df["Close"], window=200).sma_indicator()

# 3. 简单的量化交易信号逻辑
# 买入条件：股价在200日均线上方 + MACD金叉(柱状图>0) + RSI从低位回升(<45)
# 卖出条件：MACD死叉(柱状图<0) 或 RSI超买(>70)
df["Signal"] = 0
conditions_buy = (
    (df["Close"] > df["SMA_200"]) & (df["MACD_Diff"] > 0) & (df["RSI"] < 45)
)
conditions_sell = (df["MACD_Diff"] < 0) | (df["RSI"] > 70)

df.loc[conditions_buy, "Signal"] = 1  # 1 代表买入/持仓
df.loc[conditions_sell, "Signal"] = -1  # -1 代表卖出/空仓

# 4. 打印最近几天的分析结果
display_cols = [
    "Close",
    "SMA_5",
    "SMA_22",
    "SMA_75",
    "SMA_200",
    "RSI",
    "MACD",
    "Signal",
]
print("\n--- 最近 5 个交易日的量化分析结果 ---")
print(df[display_cols].tail())

# 导出为 CSV（文件名格式：股票代码_今日日期.csv）
output_csv = f"{stock_symbol}_{today_str}.csv"
df.to_csv(output_csv)
print(f"\n结果已保存至 {output_csv}")

# 5. 查看最新交易日的各项技术指标参数与状态解读
valid_df = df.dropna(subset=["Close", "RSI", "MACD", "MACD_Signal", "MACD_Diff"])
if not valid_df.empty:
  latest = valid_df.iloc[-1]
  prev = valid_df.iloc[-2] if len(valid_df) >= 2 else None
  latest_date = valid_df.index[-1].strftime("%Y-%m-%d")

  close_val = float(latest["Close"])
  rsi_val = float(latest["RSI"])
  macd_val = float(latest["MACD"])
  signal_line_val = float(latest["MACD_Signal"])
  macd_diff_val = float(latest["MACD_Diff"])
  sig_val = int(latest["Signal"])

  sma_vals = {
      "SMA_5": float(latest["SMA_5"]) if pd.notna(latest["SMA_5"]) else None,
      "SMA_22": float(latest["SMA_22"]) if pd.notna(latest["SMA_22"]) else None,
      "SMA_75": float(latest["SMA_75"]) if pd.notna(latest["SMA_75"]) else None,
      "SMA_200": float(latest["SMA_200"]) if pd.notna(latest["SMA_200"]) else None,
  }

  def format_sma_line(label: str, val: float | None) -> str:
    if val is None or val <= 0:
      return f"{label:<8}: 数据不足"
    bias_pct = ((close_val - val) / val) * 100
    pos_txt = "上方" if close_val >= val else "下方"
    return f"{label:<8}: {val:8.2f} | 现价在其{pos_txt}（乖离 {bias_pct:+.2f}%）"

  if all(sma_vals[k] is not None for k in ("SMA_5", "SMA_22", "SMA_75")):
    if sma_vals["SMA_5"] > sma_vals["SMA_22"] > sma_vals["SMA_75"]:
      ma_order_desc = "短中线多头排列（5日 > 22日 > 75日）"
    elif sma_vals["SMA_5"] < sma_vals["SMA_22"] < sma_vals["SMA_75"]:
      ma_order_desc = "短中线空头排列（5日 < 22日 < 75日）"
    else:
      ma_order_desc = "均线交织/震荡整理中"
  else:
    ma_order_desc = "部分均线周期数据不足"

  signal_map = {1: "买入/持仓 (1)", -1: "卖出/空仓 (-1)", 0: "观望 (0)"}

  if rsi_val >= 70:
    rsi_status = "超买区 (>= 70)"
  elif rsi_val <= 30:
    rsi_status = "超卖区 (<= 30)"
  elif rsi_val < 45:
    rsi_status = "偏弱/低位回升观察 (< 45)"
  else:
    rsi_status = "中性偏强 (45 ~ 70)"

  macd_status = (
      "多头/金叉上方 (Diff > 0)"
      if macd_diff_val > 0
      else "空头/死叉下方 (Diff < 0)"
  )
  cross_note = ""
  if prev is not None and pd.notna(prev["MACD_Diff"]):
    prev_diff = float(prev["MACD_Diff"])
    if prev_diff <= 0 < macd_diff_val:
      cross_note = "（刚发生金叉）"
    elif prev_diff >= 0 > macd_diff_val:
      cross_note = "（刚发生死叉）"

  print(
      f"\n================ 📌 最新指标参数快照 ({stock_symbol} | {latest_date}) ================"
  )
  print(f"最新收盘价 (Close)      : {close_val:.2f}")
  print(f"均线排列状态            : {ma_order_desc}")
  print(f"  {format_sma_line('5日均线', sma_vals['SMA_5'])}")
  print(f"  {format_sma_line('22日均线', sma_vals['SMA_22'])}")
  print(f"  {format_sma_line('75日均线', sma_vals['SMA_75'])}")
  print(f"  {format_sma_line('200日均线', sma_vals['SMA_200'])}")
  print(f"RSI (14日)              : {rsi_val:.2f} -> {rsi_status}")
  print(
      f"MACD (12, 26, 9)        : DIF={macd_val:.4f} | DEA(Signal)={signal_line_val:.4f}"
  )
  print(
      f"MACD 柱状图 (MACD_Diff) : {macd_diff_val:+.4f} -> {macd_status}{cross_note}"
  )
  print(f"当前策略信号 (Signal)   : {signal_map.get(sig_val, sig_val)}")
  print("=" * 72)
else:
  print("\n⚠️ 可用指标数据不足，无法输出最新参数快照。")