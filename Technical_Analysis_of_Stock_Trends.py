"""
基于《股市趋势技术分析》第一部分（反转形态 vs 整理/中继形态）的近 5 年量价均线图 + 回测导出
- 反转形态（如 双重顶/M头、双重底/W底、头肩顶/头肩底）统一用 REV_COLOR 标注
- 整理形态（如 对称三角、上升三角、下降三角、矩形震荡）统一用 CONT_COLOR 标注
"""

from datetime import date
from pathlib import Path
import re
import sys

import matplotlib.pyplot as plt
import numpy as np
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
PLOT_YEARS = 5                          # 走势图回溯年数（近 5 年）
WARMUP_DAYS = 400                       # 计算长均线预热历史天数

MA_FAST = 20                            # 快均线周期变量
MA_SLOW = 200                           # 慢均线周期变量
VOL_MA_PERIOD = 20                      # 成交量均线周期变量

# 形态识别参数（调优后更贴合近 3~5 年波段）
SWING_WINDOW = 4                        # 摆动高低点左右窗口（越小越能抓出近3年波段）
SMOOTH_SPAN = 3                         # 极值探测平滑周期（过滤单日毛刺）
MIN_BARS_GAP = 4                        # 两波段最少间隔交易日数
MAX_BARS_SPAN = 55                      # 单个形态最大跨度交易日数
PATTERN_TOLERANCE = 0.03                # 双顶/双底/双肩/上下轨水平对齐容差（3%）
MIN_SWING_PCT = 0.04                    # 形态最小波段起伏幅度（4%，过滤微小杂波）
MAX_REV_PER_CHART = 8                   # 单张图最多标注反转形态数
MAX_CONT_PER_CHART = 8                  # 单张图最多标注整理形态数

# 《股市趋势技术分析》形态标注颜色配置：反转形态一种颜色，整理形态另一种颜色
SHOW_PATTERNS = True                    # 是否在 5 年图表上叠加形态标记
REV_COLOR = "#e03131"                   # 反转形态统一颜色（红）
CONT_COLOR = "#7048e8"                  # 整理形态统一颜色（紫）

DAILY_DROP = 0.10                       # 单日跌幅止损阈值（相对前一日收盘价，0.10 = 10%）
FEE = 0.0                               # 单边交易手续费率（如 0.001 = 0.1%）

RUN_DATE = date.today().strftime("%Y%m%d")  # 今日日期
EXCEL_PREFIX = "backtest_result"        # 导出新 Excel 的前缀名
EXCEL_OUTPUT_FILE = f"{EXCEL_PREFIX}_MA{MA_FAST}_MA{MA_SLOW}_{RUN_DATE}.xlsx"
SHEET_SUMMARY = "策略汇总"                # Excel 汇总表 Sheet 名
SHEET_TRADES = "交易明细"                 # Excel 明细表 Sheet 名

CHARTS_DIR = Path("chart-EMA20-EMA200卖出策略检验图")  # 图片保存目录
CHART_DPI = 150                         # 图片分辨率
FIG_SIZE = (14, 8.5)                    # 上下双图画布尺寸（宽, 高）
HEIGHT_RATIOS = [3.2, 1]                # 上方价格图与下方成交量图的高度比例
VOL_BAR_WIDTH = 1.0                     # 成交量柱状图宽度（天）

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


def _extract_swings(
    series_smooth: np.ndarray,
    raw_highs: np.ndarray,
    raw_lows: np.ndarray,
    window: int,
    min_gap: int,
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
  """基于平滑序列定位摆动极值，并取对应窗口内的真实高低点价格。"""
  n = len(series_smooth)
  highs_out: list[tuple[int, float]] = []
  lows_out: list[tuple[int, float]] = []

  for i in range(window, n - window):
    seg = series_smooth[i - window : i + window + 1]
    if np.isnan(seg).any():
      continue
    if series_smooth[i] == np.max(seg):
      lo = max(0, i - window // 2)
      hi = min(n, i + window // 2 + 1)
      pk_idx = lo + int(np.argmax(raw_highs[lo:hi]))
      pk_val = float(raw_highs[pk_idx])
      if not highs_out:
        highs_out.append((pk_idx, pk_val))
      else:
        prev_idx, prev_val = highs_out[-1]
        if pk_idx - prev_idx < min_gap:
          if pk_val > prev_val:
            highs_out[-1] = (pk_idx, pk_val)
        else:
          highs_out.append((pk_idx, pk_val))

    if series_smooth[i] == np.min(seg):
      lo = max(0, i - window // 2)
      hi = min(n, i + window // 2 + 1)
      tr_idx = lo + int(np.argmin(raw_lows[lo:hi]))
      tr_val = float(raw_lows[tr_idx])
      if not lows_out:
        lows_out.append((tr_idx, tr_val))
      else:
        prev_idx, prev_val = lows_out[-1]
        if tr_idx - prev_idx < min_gap:
          if tr_val < prev_val:
            lows_out[-1] = (tr_idx, tr_val)
        else:
          lows_out.append((tr_idx, tr_val))

  return highs_out, lows_out


def _overlaps_existing(
    start_idx: int, end_idx: int, used_spans: list[tuple[int, int]]
) -> bool:
  """避免同一区间重复堆叠过多标签。"""
  for s, e in used_spans:
    overlap = max(0, min(end_idx, e) - max(start_idx, s))
    span_len = max(1, min(end_idx - start_idx, e - s))
    if overlap / span_len > 0.55:
      return True
  return False


def detect_chart_patterns(df_win: pd.DataFrame) -> list[dict]:
  """
  按《股市趋势技术分析》第一部分识别近 3~5 年常见结构：
  - kind = "reversal"（反转形态：双重顶/M头、双重底/W底、头肩顶、头肩底）
  - kind = "continuation"（整理形态：对称三角、上升三角、下降三角、矩形震荡）
  """
  if df_win is None or len(df_win) < SWING_WINDOW * 4:
    return []

  close_s = df_win["Close"].astype(float)
  smooth = close_s.ewm(span=SMOOTH_SPAN, adjust=False).mean().to_numpy()
  raw_highs = (
      df_win["High"].astype(float).to_numpy()
      if "High" in df_win.columns
      else close_s.to_numpy()
  )
  raw_lows = (
      df_win["Low"].astype(float).to_numpy()
      if "Low" in df_win.columns
      else close_s.to_numpy()
  )
  dates = df_win.index

  swing_highs, swing_lows = _extract_swings(
      smooth, raw_highs, raw_lows, SWING_WINDOW, MIN_BARS_GAP
  )

  def _close_pct(a: float, b: float) -> bool:
    denom = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / denom <= PATTERN_TOLERANCE

  rev_candidates: list[dict] = []
  cont_candidates: list[dict] = []

  # --- 1) 反转形态：双重顶(M头) ---
  for k in range(len(swing_highs) - 1):
    i1, h1 = swing_highs[k]
    i2, h2 = swing_highs[k + 1]
    if not (MIN_BARS_GAP <= i2 - i1 <= MAX_BARS_SPAN):
      continue
    if not _close_pct(h1, h2):
      continue
    mid_lows = [(idx, val) for idx, val in swing_lows if i1 < idx < i2]
    if not mid_lows:
      continue
    neck_val = min(val for _, val in mid_lows)
    swing_depth = (min(h1, h2) - neck_val) / max(min(h1, h2), 1e-9)
    if swing_depth >= MIN_SWING_PCT:
      rev_candidates.append({
          "kind": "reversal",
          "label": "双重顶(反转)",
          "start_idx": i1,
          "end_idx": i2,
          "x": [dates[i1], dates[i2]],
          "y": [h1, h2],
      })

  # --- 2) 反转形态：双重底(W底) ---
  for k in range(len(swing_lows) - 1):
    i1, l1 = swing_lows[k]
    i2, l2 = swing_lows[k + 1]
    if not (MIN_BARS_GAP <= i2 - i1 <= MAX_BARS_SPAN):
      continue
    if not _close_pct(l1, l2):
      continue
    mid_highs = [(idx, val) for idx, val in swing_highs if i1 < idx < i2]
    if not mid_highs:
      continue
    neck_val = max(val for _, val in mid_highs)
    swing_height = (neck_val - max(l1, l2)) / max(max(l1, l2), 1e-9)
    if swing_height >= MIN_SWING_PCT:
      rev_candidates.append({
          "kind": "reversal",
          "label": "双重底(反转)",
          "start_idx": i1,
          "end_idx": i2,
          "x": [dates[i1], dates[i2]],
          "y": [l1, l2],
      })

  # --- 3) 反转形态：头肩顶 ---
  for k in range(len(swing_highs) - 2):
    i_l, h_l = swing_highs[k]
    i_hd, h_hd = swing_highs[k + 1]
    i_r, h_r = swing_highs[k + 2]
    if not (MIN_BARS_GAP * 2 <= i_r - i_l <= MAX_BARS_SPAN):
      continue
    head_prom = (h_hd - max(h_l, h_r)) / max(h_hd, 1e-9)
    if head_prom >= MIN_SWING_PCT * 0.75 and _close_pct(h_l, h_r):
      rev_candidates.append({
          "kind": "reversal",
          "label": "头肩顶(反转)",
          "start_idx": i_l,
          "end_idx": i_r,
          "x": [dates[i_l], dates[i_hd], dates[i_r]],
          "y": [h_l, h_hd, h_r],
      })

  # --- 4) 反转形态：头肩底 ---
  for k in range(len(swing_lows) - 2):
    i_l, l_l = swing_lows[k]
    i_hd, l_hd = swing_lows[k + 1]
    i_r, l_r = swing_lows[k + 2]
    if not (MIN_BARS_GAP * 2 <= i_r - i_l <= MAX_BARS_SPAN):
      continue
    head_deep = (min(l_l, l_r) - l_hd) / max(min(l_l, l_r), 1e-9)
    if head_deep >= MIN_SWING_PCT * 0.75 and _close_pct(l_l, l_r):
      rev_candidates.append({
          "kind": "reversal",
          "label": "头肩底(反转)",
          "start_idx": i_l,
          "end_idx": i_r,
          "x": [dates[i_l], dates[i_hd], dates[i_r]],
          "y": [l_l, l_hd, l_r],
      })

  # --- 5) 整理形态：对称三角 / 上升三角 / 下降三角 / 矩形震荡 ---
  for kh in range(len(swing_highs) - 1):
    ha_i, ha_v = swing_highs[kh]
    hb_i, hb_v = swing_highs[kh + 1]
    if not (MIN_BARS_GAP <= hb_i - ha_i <= MAX_BARS_SPAN):
      continue
    pair_lows = [
        (li, lv)
        for li, lv in swing_lows
        if ha_i - SWING_WINDOW <= li <= hb_i + SWING_WINDOW
    ]
    if len(pair_lows) < 2:
      continue
    la_i, la_v = pair_lows[0]
    lb_i, lb_v = pair_lows[-1]
    if lb_i <= la_i:
      continue

    start_i = min(ha_i, la_i)
    end_i = max(hb_i, lb_i)
    if end_i - start_i > MAX_BARS_SPAN:
      continue

    high_diff_pct = (hb_v - ha_v) / max(abs(ha_v), 1e-9)
    low_diff_pct = (lb_v - la_v) / max(abs(la_v), 1e-9)

    high_flat = abs(high_diff_pct) <= PATTERN_TOLERANCE
    low_flat = abs(low_diff_pct) <= PATTERN_TOLERANCE
    high_falling = high_diff_pct < -PATTERN_TOLERANCE * 0.6
    low_rising = low_diff_pct > PATTERN_TOLERANCE * 0.6

    # 要求初始振幅足够，避免贴线噪音
    init_amp = (ha_v - la_v) / max(abs(la_v), 1e-9)
    if init_amp < MIN_SWING_PCT * 0.75:
      continue

    if high_falling and low_rising:
      p_label = "对称三角(整理)"
    elif high_flat and low_rising:
      p_label = "上升三角(整理)"
    elif high_falling and low_flat:
      p_label = "下降三角(整理)"
    elif high_flat and low_flat:
      p_label = "矩形震荡(整理)"
    else:
      continue

    cont_candidates.append({
        "kind": "continuation",
        "label": p_label,
        "start_idx": start_i,
        "end_idx": end_i,
        "top_x": [dates[ha_i], dates[hb_i]],
        "top_y": [ha_v, hb_v],
        "bot_x": [dates[la_i], dates[lb_i]],
        "bot_y": [la_v, lb_v],
        "tag_x": dates[end_i],
        "tag_y": max(ha_v, hb_v),
    })

  # 优先保留较近时期（近 3 年）且不重叠的形态，数量上限受参数控制
  selected: list[dict] = []
  used_rev_spans: list[tuple[int, int]] = []
  used_cont_spans: list[tuple[int, int]] = []

  for item in reversed(rev_candidates):
    if len(used_rev_spans) >= MAX_REV_PER_CHART:
      break
    if not _overlaps_existing(item["start_idx"], item["end_idx"], used_rev_spans):
      used_rev_spans.append((item["start_idx"], item["end_idx"]))
      selected.append(item)

  for item in reversed(cont_candidates):
    if len(used_cont_spans) >= MAX_CONT_PER_CHART:
      break
    if not _overlaps_existing(
        item["start_idx"], item["end_idx"], used_cont_spans
    ):
      used_cont_spans.append((item["start_idx"], item["end_idx"]))
      selected.append(item)

  return selected


def save_ma_chart(
    ticker: str, df_plot_full: pd.DataFrame, plot_cutoff: pd.Timestamp
) -> Path | None:
  """绘制近 5 年【收盘价 + MA_FAST + MA_SLOW + 形态着色】与【当日成交量】双图。"""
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

  # --- 上图：收盘价 + 双均线 ---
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

  # --- 叠加《股市趋势技术分析》反转形态（红） vs 整理形态（紫） ---
  if SHOW_PATTERNS:
    pats = detect_chart_patterns(df_win)
    used_rev_legend = False
    used_cont_legend = False
    for p in pats:
      if p["kind"] == "reversal":
        lbl = "反转形态（红）" if not used_rev_legend else "_nolegend_"
        used_rev_legend = True
        ax_price.plot(
            p["x"],
            p["y"],
            color=REV_COLOR,
            linestyle="--",
            marker="o",
            markersize=4.5,
            linewidth=1.5,
            alpha=0.9,
            label=lbl,
        )
        ax_price.annotate(
            p["label"],
            xy=(p["x"][-1], p["y"][-1]),
            xytext=(0, 7),
            textcoords="offset points",
            fontsize=7.5,
            color=REV_COLOR,
            ha="center",
            bbox=dict(
                boxstyle="round,pad=0.16",
                fc="#fff5f5",
                ec=REV_COLOR,
                lw=0.7,
                alpha=0.85,
            ),
        )
      else:
        lbl = "整理形态（紫）" if not used_cont_legend else "_nolegend_"
        used_cont_legend = True
        ax_price.plot(
            p["top_x"],
            p["top_y"],
            color=CONT_COLOR,
            linestyle="-.",
            linewidth=1.4,
            alpha=0.85,
            label=lbl,
        )
        ax_price.plot(
            p["bot_x"],
            p["bot_y"],
            color=CONT_COLOR,
            linestyle="-.",
            linewidth=1.4,
            alpha=0.85,
            label="_nolegend_",
        )
        ax_price.annotate(
            p["label"],
            xy=(p["tag_x"], p["tag_y"]),
            xytext=(0, 7),
            textcoords="offset points",
            fontsize=7.5,
            color=CONT_COLOR,
            ha="center",
            bbox=dict(
                boxstyle="round,pad=0.16",
                fc="#f3f0ff",
                ec=CONT_COLOR,
                lw=0.7,
                alpha=0.85,
            ),
        )

  period_note = (
      f"（{years_avail:.1f}年数据）"
      if years_avail < PLOT_YEARS - 0.1
      else f"（近{PLOT_YEARS}年）"
  )
  ax_price.set_title(f"{ticker}  {period_note} | {RUN_DATE}", fontsize=14)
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
  out_path = CHARTS_DIR / f"{ticker_safe}_MA{MA_FAST}_MA{MA_SLOW}.png"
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

    # 2) 画图（近 5 年价格双均线 + 反转/整理形态颜色 + 当日成交量）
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