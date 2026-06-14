# -*- codeing = utf-8 -*-
# @Time :2026/4/16 21:28
# @Autor:吴亦凡
# @File : 3热点板块筛选.py
# @Software: PyCharm

import pymysql
import pandas as pd
import pywencai
import akshare as ak
import re
import json
import os
from datetime import datetime, timedelta
from collections import Counter
import numpy as np

DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '123456',
    'db': 'jiuyangongshe',
    'charset': 'utf8mb4'
}

MY_COOKIE = "your_wencai_cookie_here"

HIGH_THRESHOLD = 5
CONSECUTIVE_DAYS = 3
DECREASE_TOLERANCE = 1
DECREASE_SKIP_THRESHOLD = 3  # 连续减少时，当前涨停家数低于此值才跳过
OUTPUT_FILE = 'hot_sectors_filtered.csv'
# 问财查询超时
PYWENCAI_TIMEOUT = 30

# ================== 评分参数加载函数 ==================

def load_scoring_config():
    config_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "http请求", "api_config.json")
    if os.path.exists(config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        return config.get("评分参数", {})
    return {}

# ================== 数据获取函数 ==================

def get_hot_sectors():
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT sector_name FROM hot_sectors")
        results = cursor.fetchall()
        conn.close()
        return [row[0] for row in results]
    except Exception as e:
        print(f"获取热点板块失败: {e}")
        return []

def get_sector_limit_up_data(sectors):
    if not sectors:
        return pd.DataFrame()
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        all_data = []
        for sector in sectors:
            query = """
            SELECT sector_name, limit_up_count, date
            FROM sector_limit_up
            WHERE sector_name = %s
            ORDER BY date
            """
            cursor.execute(query, (sector,))
            results = cursor.fetchall()
            for row in results:
                all_data.append({
                    'sector_name': row[0],
                    'limit_up_count': row[1],
                    'date': row[2]
                })
        conn.close()
        return pd.DataFrame(all_data)
    except Exception as e:
        print(f"获取涨停家数数据失败: {e}")
        return pd.DataFrame()

def fuzzy_match_sector(sector_name, available_sectors):
    if sector_name in available_sectors:
        return sector_name
    for s in available_sectors:
        if sector_name in s or s in sector_name:
            return s
        if '(' in sector_name and ')' in sector_name:
            short_name = sector_name.split('(')[1].split(')')[0]
            if short_name in s:
                return s
    return None

def find_column(df, patterns):
    for col in df.columns:
        for pat in patterns:
            if re.search(pat, col, re.IGNORECASE):
                return col
    return None

# ================== 涨停股详情获取 ==================

def get_limit_up_stocks_detail(date):
    date_str = date.strftime('%Y%m%d')
    query = f"{date_str}日 涨停股"
    try:
        df = pywencai.get(query=query, cookie=MY_COOKIE, loop=True)
        if df is None or df.empty:
            return pd.DataFrame()
        return df
    except Exception as e:
        print(f"获取涨停股数据失败: {e}")
        return pd.DataFrame()

def parse_sectors_from_reason(reason_str):
    if pd.isna(reason_str) or not reason_str:
        return []
    sectors = [s.strip() for s in str(reason_str).split('+') if s.strip()]
    return sectors

# ================== 6大评分指标 ==================

def score_limit_up_count(count, config):
    """[1] 涨停绝对热度评分 0-20分（参数化）"""
    strong = config.get("涨停绝对热度_强阈值", {}).get("value", 5)
    mid = config.get("涨停绝对热度_中阈值", {}).get("value", 3)
    low_ratio = config.get("涨停绝对热度_低分比例", {}).get("value", 0.2)
    if count >= strong:
        return 20
    elif count >= mid:
        return 12
    elif count >= 1:
        return int(20 * low_ratio)
    return 0

def get_sector_total_stocks(sector_name):
    """获取板块成分股总数"""
    query = f"概念板块{sector_name}成分股"
    try:
        df = pywencai.get(query=query, cookie=MY_COOKIE, loop=True)
        if df is not None and not df.empty:
            return len(df)
    except:
        pass
    return None

def score_limit_up_ratio(limit_up_count, total_stocks, config):
    """[2] 涨停密度评分 0-15分（参数化）"""
    strong_pct = config.get("涨停密度_强阈值_%", {}).get("value", 10)
    mid_pct = config.get("涨停密度_中阈值_%", {}).get("value", 5)
    if total_stocks is None or total_stocks == 0:
        return 0
    ratio = limit_up_count / total_stocks * 100
    if ratio >= strong_pct:
        return 15
    elif ratio >= mid_pct:
        return 9
    else:
        return 3

def score_board_ladder(sector_stocks, config):
    """[3] 梯队高度与完整性评分 0-20分（参数化）
    基础分（满分80%，即16分）+ 宽度加分（满分20%，即4分）
    """
    full_board = config.get("梯队_满分板数", {}).get("value", 5)
    mid_board = config.get("梯队_中值板数", {}).get("value", 3)
    first_threshold = config.get("梯队_首板阈值", {}).get("value", 3)
    width_ratio = config.get("梯队_宽度比例", {}).get("value", 0.2)
    if not sector_stocks:
        return 0
    board_days = [s['连板天数'] for s in sector_stocks if s['连板天数'] >= 1]
    if not board_days:
        return 0
    max_board = max(board_days)
    total_score = 20
    base_max = int(total_score * (1 - width_ratio))
    width_max = total_score - base_max
    if max_board >= full_board:
        base_score = base_max
    elif max_board >= mid_board:
        base_score = int(base_max * 0.6)
    elif max_board >= 2:
        base_score = int(base_max * 0.4)
    else:
        base_score = int(base_max * 0.2)
    unique_boards = len(set(board_days))
    first_board_count = sum(1 for d in board_days if d == 1)
    width_bonus = 0
    if unique_boards >= 2 and first_board_count >= first_threshold:
        width_bonus = width_max
    return base_score + width_bonus

def score_leader_premium(sector_stocks, config, leader_detail=None):
    """[4] 龙头溢价潜力评分 0-15分（参数化）
    取最强龙头股，综合连板高度和封单强度：
    连板≥连板≥连板高分阈值 且 封单强度>强阈值 → 满分
    连板=连板高分阈值-1 或 封单强度≥中阈值且<强阈值 → 高分
    连板=连板高分阈值-2 或 封单强度≥中阈值*0.4且<中阈值 → 中分
    连板=2 或 封单强度≥中阈值*0.2且<中阈值*0.4 → 低分
    其余 → 0分
    """
    fill_strong = config.get("溢价_封单强阈值_%", {}).get("value", 10)
    fill_mid = config.get("溢价_封单中阈值_%", {}).get("value", 5)
    high_board = config.get("溢价_连板高分阈值", {}).get("value", 5)
    if not sector_stocks:
        return 0
    max_board = max(s['连板天数'] for s in sector_stocks)
    leader = sector_stocks[0]
    fill_amount = leader.get('封单额')
    market_cap = leader.get('流通市值')
    ratio = None
    if fill_amount is not None and market_cap is not None and market_cap > 0:
        ratio = fill_amount / market_cap * 100
    board_high = max_board >= high_board
    board_high_minus_1 = max_board == high_board - 1
    board_high_minus_2 = max_board == high_board - 2 or (high_board <= 3 and max_board >= 2)
    board_2 = max_board == 2
    fill_high = ratio is not None and ratio > fill_strong
    fill_mid_range = ratio is not None and fill_mid <= ratio < fill_strong
    fill_low_range = ratio is not None and fill_mid * 0.4 <= ratio < fill_mid
    fill_min_range = ratio is not None and fill_mid * 0.2 <= ratio < fill_mid * 0.4
    if board_high and fill_high:
        return 15
    elif board_high_minus_1 or fill_mid_range:
        return 12
    elif board_high_minus_2 or fill_low_range:
        return 8
    elif board_2 or fill_min_range:
        return 5
    else:
        return 0

def get_daily_sector_metrics(sector_name, date, consecutive_days=3):
    """获取板块成分股逐日量价指标（取前15只成分股估算板块量价趋势）"""
    end = date
    start = date - timedelta(days=consecutive_days + 10)
    query = f"概念板块{sector_name}成分股 股票代码"
    try:
        df = pywencai.get(query=query, cookie=MY_COOKIE, loop=True)
        if df is None or df.empty:
            return None
        code_col = find_column(df, [r'股票代码', r'代码'])
        if code_col is None:
            return None
        codes = df[code_col].head(15).tolist()
    except:
        return None

    daily_data = {}
    for code in codes:
        try:
            hist = ak.stock_zh_a_hist(symbol=code, period="daily",
                                       start_date=start.strftime('%Y%m%d'),
                                       end_date=end.strftime('%Y%m%d'),
                                       adjust="qfq")
            if hist is not None and not hist.empty:
                for _, row in hist.iterrows():
                    d = row['日期']
                    if isinstance(d, pd.Timestamp):
                        d = d.date()
                    if d not in daily_data:
                        daily_data[d] = {'changes': [], 'volumes': []}
                    chg = row.get('涨跌幅')
                    vol = row.get('成交量')
                    if chg is not None and not pd.isna(chg):
                        daily_data[d]['changes'].append(chg)
                    if vol is not None and not pd.isna(vol):
                        daily_data[d]['volumes'].append(vol)
        except:
            continue

    if not daily_data:
        return None

    sorted_dates = sorted(daily_data.keys())
    trading_dates = [d for d in sorted_dates
                     if len(daily_data[d]['changes']) >= 5 and len(daily_data[d]['volumes']) >= 5]
    if len(trading_dates) < consecutive_days + 1:
        return None

    metrics = []
    for d in trading_dates:
        data = daily_data[d]
        up_ratio = sum(1 for c in data['changes'] if c > 0) / len(data['changes'])
        avg_vol = np.mean(data['volumes'])
        metrics.append({'date': d, 'up_ratio': up_ratio, 'avg_volume': avg_vol})

    for i in range(len(metrics)):
        if i >= 4:
            ma5 = np.mean([metrics[j]['avg_volume'] for j in range(i-4, i+1)])
        else:
            ma5 = metrics[i]['avg_volume']
        metrics[i]['ma5_volume'] = ma5
        metrics[i]['volume_ratio'] = metrics[i]['avg_volume'] / ma5 if ma5 > 0 else 1.0

    return metrics

def score_price_volume(sector_name, date, config):
    """[5] 量价配合评分 0-15分（参数化）
    连续N天放量上涨得满分；2天放量+1天缩量整理得高分；
    放量上涨但不连续得中分；价涨量缩得低分；放量下跌得0分。
    """
    volume_mult = config.get("量价_放量倍数", {}).get("value", 1.2)
    cons_days = config.get("量价_连续天数", {}).get("value", 3)

    if isinstance(date, datetime):
        date = date.date()

    metrics = get_daily_sector_metrics(sector_name, date, cons_days)
    if metrics is None or len(metrics) < cons_days + 1:
        return 5

    recent = metrics[-(cons_days + 2):]

    max_streak = 0
    current_streak = 0
    volume_up_days = 0
    price_up_vol_down = 0

    for m in recent:
        is_volume_up = m['volume_ratio'] >= volume_mult
        is_price_up = m['up_ratio'] > 0.5
        if is_price_up and is_volume_up:
            current_streak += 1
            volume_up_days += 1
            max_streak = max(max_streak, current_streak)
        else:
            if is_price_up and not is_volume_up and m['volume_ratio'] < 1.0:
                price_up_vol_down += 1
            current_streak = 0

    if max_streak >= cons_days:
        return 15
    if max_streak >= 2 and volume_up_days >= cons_days - 1:
        return 12
    if max_streak >= 1:
        return 8
    if price_up_vol_down >= 2:
        return 5
    last = recent[-1]
    if last['up_ratio'] < 0.5 and last['volume_ratio'] >= volume_mult:
        return 0
    return 5

# ================== 市场地位评分 ==================

def get_sector_turnover(sector_name):
    """获取板块当日成分股总成交额（从问财获取）"""
    query = f"概念板块{sector_name}成分股 成交额"
    try:
        df = pywencai.get(query=query, cookie=MY_COOKIE, loop=True)
        if df is not None and not df.empty:
            amount_col = find_column(df, [r'成交额'])
            if amount_col:
                return df[amount_col].sum()
    except:
        pass
    return None

def get_market_turnover():
    """获取全市场当日总成交额（从akshare获取全A股成交额求和）"""
    try:
        df = ak.stock_zh_a_spot_em()
        if df is not None and not df.empty:
            amount_col = find_column(df, [r'成交额'])
            if amount_col:
                return df[amount_col].sum()
    except:
        pass
    return None

def score_market_position(sector_name, date, config):
    """[6] 市场地位评分 0-15分（参数化）
    板块成交额占比 >= 强阈值得满分；>= 中阈值得9分；<中阈值得3分
    """
    strong_pct = config.get("地位_强阈值_%", {}).get("value", 8)
    mid_pct = config.get("地位_中阈值_%", {}).get("value", 5)
    sector_amount = get_sector_turnover(sector_name)
    if sector_amount is None or sector_amount == 0:
        return 0

    market_amount = get_market_turnover()
    if market_amount is None or market_amount == 0:
        return 0

    ratio = sector_amount / market_amount * 100

    if ratio >= strong_pct:
        return 15
    elif ratio >= mid_pct:
        return 9
    else:
        return 3

# ================== 梯度分析函数 ==================

def analyze_sector_stocks(df_stocks, target_sector, date):
    """分析指定板块的涨停股详情"""
    if df_stocks.empty:
        return None, None

    reason_col = find_column(df_stocks, [r'涨停原因类别', r'涨停原因', r'涨停概念', r'所属概念'])
    if reason_col is None:
        return None, None

    code_col = find_column(df_stocks, [r'股票代码', r'代码'])
    name_col = find_column(df_stocks, [r'股票简称', r'简称', r'名称'])
    board_col = find_column(df_stocks, [r'连板天数', r'连板', r'涨停统计', r'连续涨停天数'])
    fill_col = find_column(df_stocks, [r'涨停封单量占成交量比'])
    first_time_col = find_column(df_stocks, [r'首次涨停时间'])

    # 从全量数据中查找封单额和流通市值列
    fill_amount_col = find_column(df_stocks, [r'涨停封单额'])
    market_cap_col = find_column(df_stocks, [r'a股市值\(不含限售股\)', r'流通市值'])

    sector_stocks = []
    leader_df = None

    for _, row in df_stocks.iterrows():
        reason = row[reason_col]
        sectors = parse_sectors_from_reason(reason)

        if target_sector in sectors:
            code = row[code_col] if code_col else ''
            name = row[name_col] if name_col else ''
            board_day = 1
            if board_col and pd.notna(row[board_col]):
                try:
                    board_str = str(row[board_col])
                    match = re.search(r'(\d+)', board_str)
                    if match:
                        board_day = int(match.group(1))
                except:
                    pass

            fill_ratio = None
            if fill_col and pd.notna(row[fill_col]):
                try:
                    fill_ratio = float(re.sub(r'[%]', '', str(row[fill_col])))
                except:
                    pass

            first_time = ''
            if first_time_col and pd.notna(row[first_time_col]):
                first_time = str(row[first_time_col])

            sector_stocks.append({
                '股票代码': code,
                '股票名称': name,
                '涨停原因类别': reason,
                '连板天数': board_day,
                '封单比': fill_ratio,
                '首次涨停时间': first_time,
                '封单额': float(row[fill_amount_col]) if fill_amount_col and pd.notna(row[fill_amount_col]) else None,
                '流通市值': float(row[market_cap_col]) if market_cap_col and pd.notna(row[market_cap_col]) else None
            })

    if sector_stocks:
        sector_stocks.sort(key=lambda x: (-x['连板天数'], -(x['封单比'] or 0)))
        leader = sector_stocks[0]
        # 从全量数据中提取龙头股的封单额和流通市值，构建leader_df
        leader_code = leader['股票代码']
        leader_rows = df_stocks[df_stocks[code_col] == leader_code] if code_col else pd.DataFrame()
        if not leader_rows.empty:
            leader_df = leader_rows.copy()

    return sector_stocks, leader_df

def calculate_gradient_health(sector_stocks):
    """计算梯度健康度"""
    if not sector_stocks:
        return 0.0
    board_counts = Counter(s['连板天数'] for s in sector_stocks)
    first = board_counts.get(1, 0)
    second = board_counts.get(2, 0)
    third = board_counts.get(3, 0)
    fourth = sum(board_counts.get(k, 0) for k in board_counts if k >= 4)
    if first == 0:
        return 0.0
    score_val = 0.0
    if first >= 3:
        score_val += 0.3
    elif first >= 1:
        score_val += 0.1
    if second >= 1 and first >= second:
        score_val += 0.2
    if third >= 1:
        score_val += 0.2
    if fourth >= 1:
        score_val += 0.3
    if first >= 2 and second >= 1:
        score_val += 0.2
    return min(score_val, 1.0)

# ================== 趋势判断函数 ==================

def check_recent_trend(counts, consecutive_days=CONSECUTIVE_DAYS, tolerance=DECREASE_TOLERANCE):
    if len(counts) < consecutive_days:
        return 'insufficient_data'
    recent = counts[-consecutive_days:]
    decrease = all(recent[i] - recent[i+1] >= -tolerance for i in range(consecutive_days-1))
    increase = all(recent[i] < recent[i+1] for i in range(consecutive_days-1))
    if decrease and not increase:
        return 'continuous_decrease'
    if increase:
        return 'continuous_increase'
    if all(cnt >= HIGH_THRESHOLD for cnt in recent):
        return 'maintaining_high'
    return 'no_signal'

# ================== 核心筛选 + 评分函数 ==================

def filter_hot_sectors(df, df_stocks_today, today, config=None):
    if df.empty:
        return pd.DataFrame()

    if config is None:
        config = load_scoring_config()

    filtered_sectors = []
    all_scores = []

    for sector, group in df.groupby('sector_name'):
        group_sorted = group.sort_values('date')
        counts = group_sorted['limit_up_count'].tolist()
        latest_count = group_sorted.iloc[-1]['limit_up_count']

        status = check_recent_trend(counts)
        status_text_map = {
            'continuous_decrease': '连续减少(退潮)',
            'continuous_increase': '连续增加(强势)',
            'maintaining_high': '维持高位(强势)',
            'insufficient_data': '数据不足',
            'no_signal': '无明显趋势'
        }
        status_text = status_text_map.get(status, '未知')

        print(f"\n{'='*80}")
        print(f"板块【{sector}】")
        print(f"{'─'*40}")
        print(f"【趋势过滤】")
        print(f"  历史数据: {counts}")
        print(f"  趋势判断: {status_text}")
        if status == 'continuous_decrease':
            if latest_count < DECREASE_SKIP_THRESHOLD:
                print(f"  趋势退潮确认: 连续减少 + 当前涨停{latest_count}家 < {DECREASE_SKIP_THRESHOLD} → 跳过")
            else:
                print(f"  趋势退潮但家数尚可: 连续减少 + 当前涨停{latest_count}家 >= {DECREASE_SKIP_THRESHOLD} → 进入评分(趋势弱)")

        print(f"{'─'*40}")
        print(f"【6维评分】")

        # ────── [1] 涨停绝对热度评分 ──────
        s1 = score_limit_up_count(latest_count, config)
        print(f"  [1] 涨停绝对热度: {latest_count}家 → {s1}/20分")

        # ────── [2] 涨停密度评分 ──────
        print(f"  [2] 正在获取成分股总数...", end='')
        total_stocks = get_sector_total_stocks(sector)
        if total_stocks:
            ratio = latest_count / total_stocks * 100
            s2 = score_limit_up_ratio(latest_count, total_stocks, config)
            print(f" 成分股{total_stocks} 涨停密度{ratio:.1f}% → {s2}/15分")
        else:
            s2 = 0
            print(f" 获取失败 → 0/15分")

        # ────── 涨停股详情分析 ──────
        sector_stocks, leader_detail = analyze_sector_stocks(df_stocks_today, sector, today)
        gradient_data = {'首板': 0, '二板': 0, '三板': 0, '四板及以上': 0}
        max_board = 0
        first_board_count = 0

        if sector_stocks:
            board_counts = Counter(s['连板天数'] for s in sector_stocks)
            gradient_data = {
                '首板': board_counts.get(1, 0),
                '二板': board_counts.get(2, 0),
                '三板': board_counts.get(3, 0),
                '四板及以上': sum(board_counts.get(k, 0) for k in board_counts if k >= 4)
            }
            max_board = max(s['连板天数'] for s in sector_stocks)
            first_board_count = gradient_data['首板']

            print(f"  [详情] 涨停股共 {len(sector_stocks)} 只:")
            for i, st in enumerate(sector_stocks[:8], 1):
                print(f"    {i:2d}. {st['股票代码']} {st['股票名称']}  {st['连板天数']}板  封单:{st['封单比']}%  {st['首次涨停时间']}")
            if len(sector_stocks) > 8:
                print(f"    ... 还有 {len(sector_stocks)-8} 只")
            print(f"  [梯度] 首板{gradient_data['首板']} 二板{gradient_data['二板']} 三板{gradient_data['三板']} 四板+{gradient_data['四板及以上']}")

       # ────── [3] 梯队高度与完整性评分 ──────
            s3 = score_board_ladder(sector_stocks, config)
            print(f"  [3] 梯队高度与完整性: 最高{max_board}板 → {s3}/20分")

            # ────── [4] 龙头溢价潜力评分 ──────
            s4 = score_leader_premium(sector_stocks, config)
            leader = sector_stocks[0]
            fa = leader.get('封单额')
            mc = leader.get('流通市值')
            if fa is not None and mc is not None and mc > 0:
                ratio_str = f"{fa/mc*100:.2f}%"
                print(f"  [4] 龙头溢价潜力: {leader['股票名称']} 封单额/流通市值={ratio_str} 连板{max_board}板 → {s4}/15分")
            else:
                print(f"  [4] 龙头溢价潜力: {leader['股票名称']} {max_board}板(无封单/市值数据) → {s4}/15分")
        else:
            s3 = 0
            s4 = 0
            print(f"  [详情] 无今日涨停股数据")
            print(f"  [3] 梯队高度与完整性: 无数据 → 0/20分")
            print(f"  [4] 龙头溢价潜力: 无数据 → 0/15分")

        # ────── [5] 量价配合评分 ──────
        print(f"  [5] 正在获取板块量价趋势...", end='')
        s5 = score_price_volume(sector, today, config)
        print(f" → {s5}/15分")

        # ────── [6] 市场地位评分 ──────
        print(f"  [6] 正在获取板块市场地位...", end='')
        s6 = score_market_position(sector, today, config)
        print(f" → {s6}/15分")

        # ────── 总分与等级判定 ──────
        total_score = s1 + s2 + s3 + s4 + s5 + s6
        health_score = calculate_gradient_health(sector_stocks) if sector_stocks else 0.0
        if total_score >= 60:
            level = '强势'
        elif total_score >= 40:
            level = '一般'
        else:
            level = '弱势'

        print(f"  [总分] 强度评分: {s1}+{s2}+{s3}+{s4}+{s5}+{s6} = {total_score}/100 -> {level}")
        print(f"  [健康] 梯度健康度: {health_score:.2f}")
        if status == 'continuous_decrease':
            if latest_count < DECREASE_SKIP_THRESHOLD:
                print(f"  [结果] 趋势退潮确认(涨停{latest_count}家<阈值{DECREASE_SKIP_THRESHOLD}) → 不进入最终结果")
            else:
                print(f"  [结果] 趋势退潮但家数尚可(涨停{latest_count}家≥阈值{DECREASE_SKIP_THRESHOLD}) → 进入最终结果(趋势扣分)")
        elif status in ['continuous_increase', 'maintaining_high']:
            print(f"  [结果] 趋势强势 -> 进入最终结果")

        # 记录评分（无论是否被过滤）
        score_record = {
            '板块名称': sector,
            '最近涨停家数': latest_count,
            '最近日期': group_sorted.iloc[-1]['date'],
            '趋势判断': status_text,
            '涨停家数分': s1,
            '涨停占比分': s2,
            '连板梯队分': s3,
            '龙头溢价分': s4,
            '量价配合分': s5,
            '市场地位分': s6,
            '总分': total_score,
            '强度等级': level,
            '最高连板': max_board,
            '首板数量': first_board_count,
            '梯度数据': str(gradient_data),
            '梯度健康度': round(health_score, 2)
        }
        all_scores.append(score_record)

        # 趋势过滤 + 评分过滤: 趋势通过且总分≥40才进入最终结果
        pass_trend = (status in ['continuous_increase', 'maintaining_high']) or \
                     (status == 'continuous_decrease' and latest_count >= DECREASE_SKIP_THRESHOLD)
        if pass_trend:
            if total_score >= 60:
                print(f"  [通过] 趋势通过 + 总分{total_score}≥60 → 强势录入")
                filtered_sectors.append(score_record)
            elif total_score >= 40:
                print(f"  [通过] 趋势通过 + 总分{total_score}≥40 → 一般录入")
                filtered_sectors.append(score_record)
            else:
                print(f"  [剔除] 总分{total_score}<40 → 弱势剔除")
        else:
            print(f"  [跳过] 趋势不满足条件")

    return pd.DataFrame(filtered_sectors), pd.DataFrame(all_scores)

# ================== 数据库存储函数 ==================

def init_database():
    """初始化数据库表结构"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()

        # 创建筛选结果表（存储符合趋势条件的板块）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS filtered_sectors (
                id INT AUTO_INCREMENT PRIMARY KEY,
                sector_name VARCHAR(255) NOT NULL COMMENT '板块名称',
                limit_up_count INT DEFAULT 0 COMMENT '涨停家数',
                trend_status VARCHAR(50) COMMENT '趋势判断',
                total_score INT DEFAULT 0 COMMENT '总分',
                strength_level VARCHAR(10) COMMENT '强度等级',
                max_board INT DEFAULT 0 COMMENT '最高连板',
                first_board_count INT DEFAULT 0 COMMENT '首板数量',
                gradient_health FLOAT DEFAULT 0 COMMENT '梯度健康度',
                limit_up_count_score INT DEFAULT 0 COMMENT '涨停家数分',
                limit_up_ratio_score INT DEFAULT 0 COMMENT '涨停占比分',
                board_ladder_score INT DEFAULT 0 COMMENT '连板梯队分',
                leader_premium_score INT DEFAULT 0 COMMENT '龙头溢价分',
                price_volume_score INT DEFAULT 0 COMMENT '量价配合分',
                market_position_score INT DEFAULT 0 COMMENT '市场地位分',
                gradient_data VARCHAR(500) COMMENT '梯度数据',
                date DATE COMMENT '数据日期',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY unique_sector_date (sector_name, date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='筛选出的强势板块'
        """)

        # 清空旧数据（本脚本每次运行都是全量刷新）
        cursor.execute("TRUNCATE TABLE filtered_sectors")
        print("已清空 filtered_sectors 表")

        conn.commit()
        conn.close()
        print("数据库表初始化成功")
    except Exception as e:
        print(f"数据库初始化失败: {e}")

def save_filtered_to_database(filtered_df):
    """将筛选结果保存到数据库"""
    if filtered_df.empty:
        print("无筛选结果可保存")
        return

    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()

        saved_count = 0
        for _, row in filtered_df.iterrows():
            cursor.execute("""
                INSERT INTO filtered_sectors
                (sector_name, limit_up_count, trend_status, total_score, strength_level,
                 max_board, first_board_count, gradient_health,
                 limit_up_count_score, limit_up_ratio_score, board_ladder_score,
                 leader_premium_score, price_volume_score, market_position_score, gradient_data, date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                limit_up_count = VALUES(limit_up_count),
                trend_status = VALUES(trend_status),
                total_score = VALUES(total_score),
                strength_level = VALUES(strength_level),
                max_board = VALUES(max_board),
                first_board_count = VALUES(first_board_count),
                gradient_health = VALUES(gradient_health),
                limit_up_count_score = VALUES(limit_up_count_score),
                limit_up_ratio_score = VALUES(limit_up_ratio_score),
                board_ladder_score = VALUES(board_ladder_score),
                leader_premium_score = VALUES(leader_premium_score),
                price_volume_score = VALUES(price_volume_score),
                market_position_score = VALUES(market_position_score),
                gradient_data = VALUES(gradient_data)
            """, (
                row.get('板块名称', ''),
                int(row.get('最近涨停家数', 0)),
                row.get('趋势判断', ''),
                int(row.get('总分', 0)),
                row.get('强度等级', ''),
                int(row.get('最高连板', 0)),
                int(row.get('首板数量', 0)),
                float(row.get('梯度健康度', 0)),
                int(row.get('涨停家数分', 0)),
                int(row.get('涨停占比分', 0)),
                int(row.get('连板梯队分', 0)),
                int(row.get('龙头溢价分', 0)),
                int(row.get('量价配合分', 0)),
                int(row.get('市场地位分', 0)),
                str(row.get('梯度数据', '')),
                row.get('最近日期', None)
            ))
            saved_count += 1

        conn.commit()
        conn.close()
        print(f"已保存 {saved_count} 个筛选结果到数据库 filtered_sectors 表")
    except Exception as e:
        print(f"保存到数据库失败: {e}")

# ================== 主程序 ==================

def main():
    config = load_scoring_config()
    print("="*60)
    print("热点板块筛选（含趋势过滤 + 6维强度评分系统）")
    print(f"连续天数: {CONSECUTIVE_DAYS} 下降容忍度: {DECREASE_TOLERANCE} 高位阈值: {HIGH_THRESHOLD} 退潮跳过阈值: {DECREASE_SKIP_THRESHOLD}")
    print("趋势过滤: 连续增加/维持高位→进入 连续减少+家数<阈值→跳过 连续减少+家数≥阈值→进入(趋势扣分)")
    print("评分体系: 涨停绝对热度20+涨停密度15+梯队高度与完整性20+龙头溢价潜力15+量价配合15+市场地位15=100")
    if config:
        print(f"评分参数: 绝对热度(强{config.get('涨停绝对热度_强阈值',{}).get('value',5)}/中{config.get('涨停绝对热度_中阈值',{}).get('value',3)}) "
              f"密度(强{config.get('涨停密度_强阈值_%',{}).get('value',10)}%/中{config.get('涨停密度_中阈值_%',{}).get('value',5)}%) "
              f"梯队(满{config.get('梯队_满分板数',{}).get('value',5)}板/宽{config.get('梯队_首板阈值',{}).get('value',3)}首板) "
              f"溢价(封{config.get('溢价_封单强阈值_%',{}).get('value',10)}%/板{config.get('溢价_连板高分阈值',{}).get('value',5)}板) "
              f"量价(倍{config.get('量价_放量倍数',{}).get('value',1.2)}/天{config.get('量价_连续天数',{}).get('value',3)}) "
              f"地位(强{config.get('地位_强阈值_%',{}).get('value',8)}%/中{config.get('地位_中阈值_%',{}).get('value',5)}%)")
    print("="*60)

    # 初始化数据库表
    init_database()

    hot_sectors = get_hot_sectors()
    if not hot_sectors:
        print("未获取到热点板块数据")
        return
    print(f"获取到 {len(hot_sectors)} 个热点板块: {hot_sectors}")
    print("-"*60)

    conn = pymysql.connect(**DB_CONFIG)
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT sector_name FROM sector_limit_up")
    available_sectors = [row[0] for row in cursor.fetchall()]
    conn.close()
    print(f"sector_limit_up表中有 {len(available_sectors)} 个板块")
    print("-"*60)

    matched_sectors = []
    for sector in hot_sectors:
        if sector in available_sectors:
            print(f"  {sector} -> 精确匹配")
            matched_sectors.append(sector)
        else:
            matched = fuzzy_match_sector(sector, available_sectors)
            if matched:
                print(f"  {sector} -> 模糊匹配到 {matched}")
                matched_sectors.append(matched)
            else:
                print(f"  {sector} -> 未匹配")
    print("-"*60)

    df_data = get_sector_limit_up_data(matched_sectors)
    if df_data.empty:
        print("未获取到涨停家数数据")
        return
    print(f"获取到 {len(df_data)} 条涨停家数数据")
    print("-"*60)

    today = datetime.now()
    print(f"\n正在获取 {today.strftime('%Y-%m-%d')} 涨停股详细数据...")
    df_stocks_today = get_limit_up_stocks_detail(today)

    if df_stocks_today.empty:
        print("今日非交易日，尝试最近交易日...")
        for i in range(1, 7):
            check_date = today - timedelta(days=i)
            if check_date.weekday() < 5:
                df_stocks_today = get_limit_up_stocks_detail(check_date)
                if not df_stocks_today.empty:
                    today = check_date
                    print(f"使用 {check_date.strftime('%Y-%m-%d')} 数据")
                    break
    else:
        print(f"获取到 {len(df_stocks_today)} 条涨停股数据")

    if df_stocks_today.empty:
        print("无法获取涨停股数据，仅计算家数和占比评分")
    print("-"*60)

    df_filtered, df_all_scores = filter_hot_sectors(df_data, df_stocks_today, today)

    # 保存完整评分到CSV
    df_all_scores.to_csv(OUTPUT_FILE, index=False, encoding='utf-8-sig')

    # 保存筛选结果到数据库
    save_filtered_to_database(df_filtered)

    print("\n" + "="*80)
    print(f"分析完成！共分析 {len(df_all_scores)} 个板块")
    print(f"完整评分已保存至: {OUTPUT_FILE}")

    if not df_filtered.empty:
        df_filtered = df_filtered.sort_values('总分', ascending=False)
        print(f"\n{'='*80}")
        print(f"符合趋势条件的板块共 {len(df_filtered)} 个（已按总分排序）:")
        print(f"{'='*80}")
        cols = ['板块名称', '最近涨停家数', '总分', '强度等级', '最高连板', '首板数量', '趋势判断']
        display_cols = [c for c in cols if c in df_filtered.columns]
        print(df_filtered[display_cols].to_string(index=False))

        print(f"\n评分明细:")
        score_cols = ['板块名称', '涨停家数分', '涨停占比分', '连板梯队分', '龙头溢价分', '量价配合分', '市场地位分', '总分']
        print(df_filtered[score_cols].to_string(index=False))
    else:
        print("\n未筛选出符合趋势条件的热点板块")
        print("但完整评分数据已保存至CSV，可查看所有板块的评分详情")

    print(f"\n{'='*80}")
    print("评分体系说明:")
    print("  【趋势过滤】(第一层):")
    print("    连续增加/维持高位 → 进入评分")
    print(f"    连续减少+涨停家数<{DECREASE_SKIP_THRESHOLD} → 跳过(退潮确认)")
    print(f"    连续减少+涨停家数≥{DECREASE_SKIP_THRESHOLD} → 进入评分(趋势扣分)")
    print("  【6维评分】(第二层):")
    print("    ①涨停绝对热度(20) + ②涨停密度(15) + ③梯队高度与完整性(20) + ④龙头溢价潜力(15) + ⑤量价配合(15) + ⑥市场地位(15) = 100分")
    print(f"    强度等级: >=60强势  >=40一般  <40弱势")

if __name__ == "__main__":
    main()