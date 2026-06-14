# -*- codeing = utf-8 -*-
# @Time :2026/4/16 20:42
# @Autor:吴亦凡
# @File : 2涨停家股票池.py
# @Software: PyCharm



import pywencai
import pandas as pd
from datetime import datetime, timedelta
import time
import re
import pymysql
from pymysql.cursors import DictCursor

# ================== 配置区 ==================
# 请替换为你的有效 Cookie
MY_COOKIE = "your_wencai_cookie_here"

DAYS_TO_FETCH = 5  # 获取最近 N 个交易日

# 数据库配置
DB_CONFIG = {
    'host': 'localhost',  # 数据库主机
    'user': 'root',       # 数据库用户名
    'password': '123456', # 数据库密码
    'db': 'jiuyangongshe', # 数据库名称
    'charset': 'utf8mb4',  # 字符集
    'cursorclass': DictCursor
}

# ================== 数据库函数 ==================
def init_database():
    """初始化数据库，创建必要的表结构"""
    try:
        # 连接数据库
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 创建板块涨停家数表
        create_table_sql = """
        CREATE TABLE IF NOT EXISTS sector_limit_up (
            id INT AUTO_INCREMENT PRIMARY KEY,
            sector_name VARCHAR(255) NOT NULL,
            limit_up_count INT NOT NULL,
            date DATE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY unique_sector_date (sector_name, date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """
        cursor.execute(create_table_sql)
        
        # 清空旧数据（本脚本每次运行都是全量刷新）
        cursor.execute("TRUNCATE TABLE sector_limit_up")
        print("已清空 sector_limit_up 表")
        
        # 提交更改
        conn.commit()
        print("数据库初始化成功")
    except Exception as e:
        print(f"数据库初始化失败: {e}")
    finally:
        if 'conn' in locals() and conn:
            conn.close()

def save_to_database(df):
    """将数据保存到数据库"""
    if df.empty:
        print("⚠️ 无数据可保存到数据库")
        return
    
    try:
        # 连接数据库
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 批量插入数据
        insert_sql = """
        INSERT INTO sector_limit_up (sector_name, limit_up_count, date)
        VALUES (%s, %s, %s)
        ON DUPLICATE KEY UPDATE
        limit_up_count = VALUES(limit_up_count)
        """
        
        # 准备数据
        data = []
        for _, row in df.iterrows():
            data.append((
                row['板块名称'],
                row['涨停家数'],
                row['日期']
            ))
        
        # 执行批量插入
        cursor.executemany(insert_sql, data)
        conn.commit()
        print(f"数据已保存到数据库，共 {len(data)} 条记录")
    except Exception as e:
        print(f"数据保存失败: {e}")
        conn.rollback()
    finally:
        if 'conn' in locals() and conn:
            conn.close()

# ================== 辅助函数 ==================
def find_column(df, patterns):
    """
    在 DataFrame 列名中查找匹配任一 patterns 的列名（支持正则）
    patterns: list of str or regex patterns
    返回第一个匹配的列名，未找到返回 None
    """
    for col in df.columns:
        for pat in patterns:
            if re.search(pat, col, re.IGNORECASE):
                return col
    return None

def get_limit_up_stocks(date):
    """获取指定日期的涨停股票数据"""
    date_str = date.strftime('%Y%m%d')
    query = f"{date_str}日 涨停股"
    print(f"  查询: {query}")
    try:
        df = pywencai.get(query=query, cookie=MY_COOKIE, loop=True)
        if df is None or df.empty:
            print(f"  无数据")
            return pd.DataFrame()
        print(f"  获取到 {len(df)} 只涨停股")
        return df
    except Exception as e:
        print(f"  获取失败: {e}")
        return pd.DataFrame()

def parse_sectors_from_reason(reason_str):
    """从涨停原因类别字段中解析板块名称（按 '+' 分割）"""
    if pd.isna(reason_str) or not reason_str:
        return []
    # 去除可能的空格，按 '+' 分割
    sectors = [s.strip() for s in str(reason_str).split('+') if s.strip()]
    return sectors

def get_sector_limit_up_counts_for_date(date):
    """获取指定日期所有板块的涨停家数统计"""
    df_stocks = get_limit_up_stocks(date)
    if df_stocks.empty:
        return pd.DataFrame()

    # 动态查找涨停原因列（支持带日期后缀，如 '涨停原因类别[20260410]'）
    reason_col = find_column(df_stocks, [r'涨停原因类别', r'涨停原因', r'涨停概念', r'所属概念'])
    if reason_col is None:
        print(f"  未找到涨停原因列，实际列名: {df_stocks.columns.tolist()}")
        return pd.DataFrame()

    print(f"  使用列: {reason_col}")

    # 解析板块并统计
    sector_counts = {}
    for _, row in df_stocks.iterrows():
        reason = row[reason_col]
        sectors = parse_sectors_from_reason(reason)
        for sector in sectors:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1

    if not sector_counts:
        print(f"  未能解析出板块信息")
        return pd.DataFrame()

    # 转换为 DataFrame
    df_counts = pd.DataFrame(sector_counts.items(), columns=['板块名称', '涨停家数'])
    df_counts['日期'] = date.strftime('%Y-%m-%d')
    df_counts = df_counts.sort_values('涨停家数', ascending=False).reset_index(drop=True)

    return df_counts

def get_recent_trading_dates(end_date, days):
    """获取最近 days 个交易日（跳过周末）"""
    dates = []
    current = end_date
    while len(dates) < days:
        if current.weekday() < 5:  # 周一到周五
            dates.append(current)
        current -= timedelta(days=1)
    return dates[::-1]

# ================== 主程序 ==================
def main():
    print("="*60)
    print(f"获取连续 {DAYS_TO_FETCH} 天板块涨停家数")
    print("="*60)

    # 初始化数据库
    init_database()
    print("-"*60)

    end_date = datetime.now()
    trading_dates = get_recent_trading_dates(end_date, DAYS_TO_FETCH)
    print(f"交易日列表: {[d.strftime('%Y-%m-%d') for d in trading_dates]}")
    print("-"*60)

    all_results = []
    for i, date in enumerate(trading_dates, 1):
        print(f"\n[{i}/{DAYS_TO_FETCH}] 正在处理: {date.strftime('%Y-%m-%d')}")
        df_counts = get_sector_limit_up_counts_for_date(date)
        if not df_counts.empty:
            print(f"  共 {len(df_counts)} 个板块有涨停股")
            print(f"  涨停家数 TOP5:")
            print(df_counts.head(5).to_string(index=False))
            all_results.append(df_counts)
        else:
            print(f"  未能获取到板块统计数据")
        time.sleep(1)  # 避免请求过快

    if all_results:
        final_df = pd.concat(all_results, ignore_index=True)
        output_file = "historical_sector_limit_up.csv"
        final_df.to_csv(output_file, index=False, encoding='utf-8-sig')
        print("\n" + "="*60)
        print(f"数据已保存至: {output_file}")
        print(f"总记录数: {len(final_df)} 条")

        # 保存到数据库
        save_to_database(final_df)

        # 示例：查看某个板块的连续趋势
        if not final_df.empty:
            sample_sector = final_df['板块名称'].iloc[0]
            sample_data = final_df[final_df['板块名称'] == sample_sector].sort_values('日期')
            print(f"\n示例板块【{sample_sector}】近 {len(sample_data)} 天涨停家数:")
            print(sample_data[['日期', '涨停家数']].to_string(index=False))
    else:
        print("\n未获取到任何数据")

if __name__ == "__main__":
    main()