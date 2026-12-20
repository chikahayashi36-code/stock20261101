# 385行 改股票代码

from datetime import date, timedelta
from typing import Any, Callable, Dict, List

import numpy as np
import pandas as pd
import yfinance as yf


today = date.today()
start_str = (today - timedelta(days=420)).strftime("%Y-%m-%d")
end_str = (today + timedelta(days=1)).strftime("%Y-%m-%d")
today_str = today.strftime("%Y-%m-%d")

def _safe_float(val: Any, default: float = 0.0) -> float:
  if val is None or (isinstance(val, float) and np.isnan(val)):
    return default
  try:
    return float(val)
  except (TypeError, ValueError):
    return default


def _get_bs_val(bs: pd.DataFrame, names: List[str], col_idx: int = 0) -> float:
  if bs is None or bs.empty or bs.shape[1] <= col_idx:
    return 0.0
  col = bs.iloc[:, col_idx]
  for name in names:
    if name in col.index and pd.notna(col[name]):
      return float(col[name])
  return 0.0


def fetch_market_and_fundamentals(ticker_symbol: str) -> Dict[str, Any]:
  """从 yfinance 拉取日线行情、估值与资产负债表数据。"""
  tk = yf.Ticker(ticker_symbol)
  info = tk.info or {}
  hist = tk.history(start=start_str, end=end_str)

  if isinstance(hist.columns, pd.MultiIndex):
    hist.columns = hist.columns.get_level_values(0)

  hist = hist.dropna(subset=["Open", "High", "Low", "Close", "Volume"]).copy()
  if not hist.empty:
    hist["SMA_20"] = hist["Close"].rolling(20).mean()
    hist["SMA_60"] = hist["Close"].rolling(60).mean()
    hist["SMA_200"] = hist["Close"].rolling(200).mean()
    hist["VOL_MA20"] = hist["Volume"].rolling(20).mean()

  bs = tk.balance_sheet
  price = info.get("currentPrice") or info.get("regularMarketPrice")
  if price is None and not hist.empty:
    price = float(hist["Close"].iloc[-1])

  return {
      "ticker": ticker_symbol.upper(),
      "name": info.get("longName") or info.get("shortName") or ticker_symbol,
      "price": _safe_float(price, 0.0),
      "pbr": info.get("priceToBook"),
      "pe": info.get("trailingPE"),
      "roe": info.get("returnOnEquity"),
      "profit_margin": info.get("profitMargins"),
      "operating_cf": info.get("operatingCashflow"),
      "free_cf": info.get("freeCashflow"),
      "debt_to_equity": info.get("debtToEquity"),
      "hist": hist,
      "bs": bs,
  }


# ==============================================================================
# 6 套框架的规则判断函数（全部无需 API）
# ==============================================================================
def rule_buffett(data: Dict[str, Any]) -> Dict[str, str]:
  """《巴菲特之道》核心逻辑：盈利质量、现金流、杠杆与估值性价比。"""
  roe = data.get("roe")
  fcf = data.get("free_cf")
  ocf = data.get("operating_cf")
  dte = data.get("debt_to_equity")
  pe = data.get("pe")

  notes = []
  score = 0

  if roe is not None:
    roe_pct = float(roe) * 100
    notes.append(f"ROE={roe_pct:.1f}%")
    if roe_pct >= 12:
      score += 1
    elif roe_pct < 5:
      score -= 1

  if fcf is not None or ocf is not None:
    fcf_val = _safe_float(fcf, 0.0)
    ocf_val = _safe_float(ocf, 0.0)
    if fcf_val > 0 and ocf_val > 0:
      notes.append("经营/自由现金流为正")
      score += 1
    else:
      notes.append("现金流偏弱或为负")
      score -= 1

  if dte is not None:
    dte_val = float(dte)
    notes.append(f"Debt/Equity={dte_val:.1f}")
    if dte_val <= 100:
      score += 1
    elif dte_val > 200:
      score -= 1

  if pe is not None and float(pe) > 0:
    notes.append(f"PE={float(pe):.1f}")

  stance = "偏积极观察" if score >= 2 else ("观望/需深挖护城河" if score >= 0 else "偏谨慎/避雷")
  return {
      "framework": "巴菲特之道",
      "stance": stance,
      "summary": " | ".join(notes) if notes else "部分基本面字段缺失，需结合年报核对。",
      "check": "人工确认护城河可持续性、竞争壁垒与长期管理层资本配置纪录。",
  }


def rule_graham(data: Dict[str, Any]) -> Dict[str, str]:
  """《格雷厄姆证券分析》核心逻辑：安全边际、偿债垫子与低估值。"""
  bs = data.get("bs")
  pbr = data.get("pbr")
  pe = data.get("pe")

  notes = []
  score = 0

  if bs is not None and not bs.empty:
    total_assets = _get_bs_val(bs, ["Total Assets", "TotalAssets"])
    equity = _get_bs_val(bs, ["Stockholders Equity", "Common Stock Equity"])
    curr_assets = _get_bs_val(bs, ["Total Current Assets", "CurrentAssets"])
    curr_liab = _get_bs_val(bs, ["Total Current Liabilities", "CurrentLiabilities"])

    if total_assets > 0:
      eq_ratio = (equity / total_assets) * 100
      notes.append(f"自己资本比率={eq_ratio:.1f}%")
      if eq_ratio >= 30:
        score += 1
      elif eq_ratio < 15:
        score -= 1

    if curr_liab > 0:
      curr_ratio = (curr_assets / curr_liab) * 100
      notes.append(f"流动比率={curr_ratio:.1f}%")
      if curr_ratio >= 150:
        score += 1
      elif curr_ratio < 100:
        score -= 1

  if pbr is not None:
    pbr_val = float(pbr)
    notes.append(f"PBR={pbr_val:.2f}")
    if pbr_val < 1.0:
      score += 1
    elif pbr_val > 2.5:
      score -= 1

  if pe is not None and 0 < float(pe) <= 15:
    notes.append(f"PE={float(pe):.1f}(<=15)")
    score += 1

  stance = "具备安全边际线索" if score >= 2 else ("中性/估值一般" if score >= 0 else "安全垫偏薄/谨慎")
  return {
      "framework": "格雷厄姆证券分析",
      "stance": stance,
      "summary": " | ".join(notes) if notes else "资产负债表/估值数据不足。",
      "check": "若是低 PBR，重点排查是否为业务衰退或连续亏损的‘价值陷阱’。",
  }


def rule_candlestick(data: Dict[str, Any]) -> Dict[str, str]:
  """日本蜡烛图逻辑：识别最新一根 K 线实体、上下影线与吞没/锤子/射击之星形态。"""
  hist: pd.DataFrame = data.get("hist")
  if hist is None or len(hist) < 2:
    return {
        "framework": "日本蜡烛图",
        "stance": "数据不足",
        "summary": "K 线历史不足 2 根。",
        "check": "结合前一日高低点与成交量确认 K 线信号。",
    }

  prev = hist.iloc[-2]
  curr = hist.iloc[-1]
  o, h, l, c = float(curr["Open"]), float(curr["High"]), float(curr["Low"]), float(curr["Close"])
  po, pc = float(prev["Open"]), float(prev["Close"])

  body = abs(c - o)
  rng = max(h - l, 1e-9)
  upper_shadow = h - max(o, c)
  lower_shadow = min(o, c) - l

  patterns = []
  stance = "中性/震荡K线"

  # 阳线/阴线吞没
  if pc < po and c > o and c >= po and o <= pc:
    patterns.append("看涨吞没")
    stance = "偏多信号（需次日确认）"
  elif pc > po and c < o and c <= po and o >= pc:
    patterns.append("看跌吞没")
    stance = "偏空/防回撤"

  # 锤子线 / 上吊线（下影线长，实体小）
  if lower_shadow >= body * 2 and upper_shadow <= body * 0.5 and body > 0:
    patterns.append("锤子线/长下影")
    if stance == "中性/震荡K线":
      stance = "下档承接信号（看位置）"

  # 射击之星 / 流星线（上影线长，实体小）
  if upper_shadow >= body * 2 and lower_shadow <= body * 0.5 and body > 0:
    patterns.append("射击之星/长上影")
    if stance == "中性/震荡K线":
      stance = "上方抛压信号（看位置）"

  if not patterns:
    patterns.append("阳线" if c >= o else "阴线")

  return {
      "framework": "日本蜡烛图",
      "stance": stance,
      "summary": f"最新K线: {'/'.join(patterns)} | 实体占比={body / rng * 100:.0f}%",
      "check": "单根K线只是线索，放在支撑/阻力位及次日收盘确认才更有意义。",
  }


def rule_dow_theory(data: Dict[str, Any]) -> Dict[str, str]:
  """道氏理论逻辑：以近 20/60 日高低点与 200 日均线近似观察主趋势结构。"""
  hist: pd.DataFrame = data.get("hist")
  if hist is None or len(hist) < 60:
    return {
        "framework": "道氏理论",
        "stance": "数据不足",
        "summary": "交易日不足 60 天，难以观察波段高低点。",
        "check": "对照大盘指数与成交量确认趋势是否同步。",
    }

  close_now = float(hist["Close"].iloc[-1])
  high_20_prev = float(hist["High"].iloc[-21:-1].max())
  low_20_prev = float(hist["Low"].iloc[-21:-1].min())
  sma_200 = hist["SMA_200"].iloc[-1]

  if close_now > high_20_prev:
    struct = "突破近20日波段高点（偏多结构）"
    stance = "趋势偏多"
  elif close_now < low_20_prev:
    struct = "跌破近20日波段低点（偏空结构）"
    stance = "趋势偏弱/观望"
  else:
    struct = "处于近20日高低点区间内（次级整理）"
    stance = "区间震荡/等待突破"

  if pd.notna(sma_200):
    struct += f" | {'站稳SMA200上方' if close_now >= float(sma_200) else '位于SMA200下方'}"

  return {
      "framework": "道氏理论",
      "stance": stance,
      "summary": struct,
      "check": "道氏强调趋势延续直至出现明确反转信号，切忌逆主趋势摸顶抄底。",
  }


def rule_elliott_wave(data: Dict[str, Any]) -> Dict[str, str]:
  """波浪理论逻辑：通过近 60 日相对位置与 20/60 日动量估算所在阶段（客观近似）。"""
  hist: pd.DataFrame = data.get("hist")
  if hist is None or len(hist) < 60:
    return {
        "framework": "波浪理论",
        "stance": "数据不足",
        "summary": "样本不足 60 日，暂难判断波段位置。",
        "check": "波浪划分存在多解性，重点看关键支撑位是否守住。",
    }

  sub = hist.iloc[-60:]
  low_60 = float(sub["Low"].min())
  high_60 = float(sub["High"].max())
  close_now = float(sub["Close"].iloc[-1])
  span = max(high_60 - low_60, 1e-9)
  pos_pct = (close_now - low_60) / span * 100

  sma_20 = float(sub["SMA_20"].iloc[-1])
  sma_60 = float(sub["SMA_60"].iloc[-1])

  if close_now > sma_20 > sma_60 and pos_pct >= 65:
    phase = f"60日区间 {pos_pct:.0f}% 位 + 均线向上（近似推动浪/主升段）"
    stance = "顺势关注回调买点，防末端衰竭"
  elif close_now < sma_20 and pos_pct <= 35:
    phase = f"60日区间 {pos_pct:.0f}% 位 + 均线偏弱（近似调整浪/筑底段）"
    stance = "耐心等止跌结构，不急于重仓接刀"
  else:
    phase = f"60日区间 {pos_pct:.0f}% 位（近似ABC调整或中继波段）"
    stance = "观望/等结构明朗"

  return {
      "framework": "波浪理论",
      "stance": stance,
      "summary": phase,
      "check": "波浪数法高度依赖主观视角，务必搭配明确止损位使用。",
  }


def rule_wyckoff(data: Dict[str, Any]) -> Dict[str, str]:
  """威科夫操盘法逻辑：结合量价配合与低位探底回升（Spring 近似）观察供求变化。"""
  hist: pd.DataFrame = data.get("hist")
  if hist is None or len(hist) < 25:
    return {
        "framework": "威科夫操盘法",
        "stance": "数据不足",
        "summary": "历史数据不足 25 日，难以评估量价供求。",
        "check": "重点观察放量突破后缩量回测是否守住。",
    }

  curr = hist.iloc[-1]
  prev = hist.iloc[-2]
  low_20_prev = float(hist["Low"].iloc[-21:-1].min())
  high_20_prev = float(hist["High"].iloc[-21:-1].max())

  c = float(curr["Close"])
  o = float(curr["Open"])
  l = float(curr["Low"])
  vol = float(curr["Volume"])
  vol_ma20 = float(curr["VOL_MA20"]) if pd.notna(curr["VOL_MA20"]) else vol
  vol_ratio = vol / max(vol_ma20, 1.0)

  # 近似 Spring（盘中跌破近20日低点但收盘收回上方）或放量突破
  if l < low_20_prev and c > low_20_prev and c >= o:
    desc = f"疑似 Spring 试探（量比 {vol_ratio:.2f}x，下探收回区间）"
    stance = "关注需求介入信号"
  elif c > high_20_prev and vol_ratio >= 1.2:
    desc = f"放量突破近20日高点（量比 {vol_ratio:.2f}x）"
    stance = "供求转强/观察回测"
  elif c < float(prev["Close"]) and vol_ratio >= 1.5:
    desc = f"放量下跌（量比 {vol_ratio:.2f}x，供应较重）"
    stance = "注意派发或恐慌抛压"
  else:
    desc = f"常规量价运行（量比 {vol_ratio:.2f}x）"
    stance = "持续观察量价配合"

  return {
      "framework": "威科夫操盘法",
      "stance": stance,
      "summary": desc,
      "check": "威科夫核心是看‘成交量是否推动价格’以及回测时的缩量承接。",
  }


# ==============================================================================
# 循环列表主入口：依次走一遍所有书本/理论的判断逻辑
# ==============================================================================
BOOK_RULES: List[Callable[[Dict[str, Any]], Dict[str, str]]] = [
    rule_buffett,
    rule_graham,
    rule_candlestick,
    rule_dow_theory,
    rule_elliott_wave,
    rule_wyckoff,
]


def run_multi_book_loop(ticker_symbol: str = "290A.T") -> List[Dict[str, str]]:
  data = fetch_market_and_fundamentals(ticker_symbol)
  print(f"\n{'=' * 72}")
  print(
      f" 多流派循环评估: {data['name']} ({data['ticker']}) | {today_str} | "
      f"现价: {data['price']:.2f}"
  )
  print(f"{'=' * 72}")

  results: List[Dict[str, str]] = []
  for idx, rule_fn in enumerate(BOOK_RULES, start=1):
    res = rule_fn(data)
    results.append(res)
    print(f"\n[{idx}/{len(BOOK_RULES)}] 《{res['framework']}》 -> {res['stance']}")
    print(f"    要点: {res['summary']}")
    print(f"    复核: {res['check']}")

  print(f"\n{'=' * 72}")
  return results


if __name__ == "__main__":
  run_multi_book_loop("9514.T")