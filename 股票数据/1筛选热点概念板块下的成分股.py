# -*- codeing = utf-8 -*-
# @Time :2026/4/8 11:08
# @Autor:吴亦凡
# @File : 1筛选热点概念板块下的成分股.py
# @Software: PyCharm

import pywencai
import pandas as pd
import pymysql
import re
from datetime import datetime

# --- 数据库配置 ---
DB_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',
    'database': 'jiuyangongshe',
    'charset': 'utf8mb4'
}

# --- 你的 Cookie ---
MY_COOKIE = "your_wencai_cookie_here"

# --- 筛选参数 ---
MAX_MARKET_CAP_YI = 50      # 流通市值上限（亿元）
MAX_CHANGE_PCT = 3.0        # 涨跌幅上限（%）

# --- 辅助函数：查找列名 ---
def find_column(df, keywords):
    """根据关键词列表查找列名（不区分大小写）"""
    for col in df.columns:
        for kw in keywords:
            if kw in col.lower():
                return col
    return None

# --- 辅助函数：清洗市值（单位：元 -> 数值）---
def clean_market_cap(series):
    """将市值列转换为数值（单位：元）"""
    cleaned = series.astype(str).str.replace(',', '').str.replace(' ', '')
    return pd.to_numeric(cleaned, errors='coerce')

# --- 辅助函数：清洗涨跌幅（去除 %，转为数值）---
def clean_change_pct(series):
    """将涨跌幅列转换为数值（单位：%）"""
    cleaned = series.astype(str).str.replace('%', '').str.replace(' ', '')
    return pd.to_numeric(cleaned, errors='coerce')

# --- 数据库初始化函数 ---
def init_database():
    """初始化数据库连接和表结构，并清空成分股表"""
    try:
        # 首先连接到MySQL服务器
        conn = pymysql.connect(
            host=DB_CONFIG['host'],
            port=DB_CONFIG['port'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            charset=DB_CONFIG['charset']
        )
        cursor = conn.cursor()
        
        # 创建数据库（如果不存在）
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DB_CONFIG['database']}")
        
        # 切换到创建的数据库
        conn.select_db(DB_CONFIG['database'])
        
        # 创建成分股表
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_components (
            id INT PRIMARY KEY AUTO_INCREMENT,
            sector_name VARCHAR(100),
            stock_code VARCHAR(20),
            stock_name VARCHAR(50),
            market_cap_yuan BIGINT,
            change_pct FLOAT,
            market_cap_yuan_billion FLOAT,
            analysis_date VARCHAR(50),
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')
        
        # 清空成分股表
        cursor.execute("TRUNCATE TABLE stock_components")
        print("已清空stock_components表")
        
        conn.commit()
        conn.close()
        print(f"数据库初始化成功: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"初始化数据库时出错: {e}")

# --- 从数据库获取热点概念 ---
def get_hot_sectors():
    """从filtered_sectors表中获取筛选后的热点板块名称"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT sector_name
            FROM filtered_sectors
            ORDER BY total_score DESC
        """)
        sectors = cursor.fetchall()
        conn.close()
        sector_names = [row[0] for row in sectors]
        print(f"从filtered_sectors表获取到 {len(sector_names)} 个筛选后的热点板块")
        return sector_names
    except Exception as e:
        print(f"获取热点板块失败: {e}")
        return []

# --- 保存筛选结果到数据库 ---
def save_to_database(sector, filtered_df):
    """将筛选结果保存到数据库"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        today = datetime.now().strftime("%Y-%m-%d")
        
        # 插入数据
        for _, row in filtered_df.iterrows():
            cursor.execute('''
            INSERT INTO stock_components (sector_name, stock_code, stock_name, market_cap_yuan, change_pct, market_cap_yuan_billion, analysis_date, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ''', (
                sector,
                row['股票代码'],
                row['股票简称'],
                int(row['market_cap_yuan']),
                row['change_pct'],
                row['market_cap_yuan'] / 1e8,  # 转换为亿元
                today,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))
        
        conn.commit()
        conn.close()
        print(f"已将 {len(filtered_df)} 条数据保存到数据库")
    except Exception as e:
        print(f"保存到数据库时出错: {e}")

# --- 对单个概念进行筛选 ---
def process_concept(sector):
    print(f"\n" + "="*60)
    print(f"正在处理热点概念: {sector}")
    print("="*60)

    # 1. 获取概念股数据
    print(f"正在获取 {sector} 概念股数据...")
    raw_df = pywencai.get(query=f"概念板块{sector}成分股", cookie=MY_COOKIE, loop=True)

    if raw_df is None or raw_df.empty:
        print(f"获取 {sector} 数据失败，请检查 Cookie 是否有效")
        return

    print(f"原始数据共 {len(raw_df)} 条")

    # 2. 动态查找关键列
    market_cap_col = find_column(raw_df, ['a股市值(不含限售股)', '流通市值'])
    change_col = find_column(raw_df, ['最新涨跌幅', '涨跌幅'])

    if market_cap_col is None:
        print(f"未找到市值列，实际列名: {raw_df.columns.tolist()}")
        return
    if change_col is None:
        print(f"未找到涨跌幅列，实际列名: {raw_df.columns.tolist()}")
        return

    print(f"使用市值列: {market_cap_col}")
    print(f"使用涨跌幅列: {change_col}")

    # 3. 数据清洗
    # 市值：转换为数值（单位：元）
    raw_df['market_cap_yuan'] = clean_market_cap(raw_df[market_cap_col])
    # 涨跌幅：转换为数值（单位：%）
    raw_df['change_pct'] = clean_change_pct(raw_df[change_col])

    # 4. 应用筛选条件
    # 第一步：先按流通市值筛选（< MAX_MARKET_CAP_YI 亿元）
    cap_condition = raw_df['market_cap_yuan'] < (MAX_MARKET_CAP_YI * 1e8)
    step_cap = raw_df[cap_condition].copy()
    print(f"满足市值条件的股票数（市值<{MAX_MARKET_CAP_YI}亿）: {len(step_cap)}")

    if step_cap.empty:
        print("市值筛选后无股票，跳过")
        return

    # 第二步：在市值筛选结果中，再按涨跌幅筛选（≤ MAX_CHANGE_PCT %）
    pct_condition = step_cap['change_pct'] <= MAX_CHANGE_PCT
    filtered = step_cap[pct_condition].copy()
    print(f"满足涨跌幅条件的股票数（涨幅≤{MAX_CHANGE_PCT}%）: {len(filtered)}")
    print(f"最终符合所有条件的股票数: {len(filtered)}")

    # 5. 输出预览并保存
    if filtered.empty:
        print("没有股票符合筛选条件。")
        return

    # 整理输出列
    output_df = filtered[['股票代码', '股票简称', 'market_cap_yuan', 'change_pct']].copy()
    # 添加流通市值（亿元）列，便于阅读
    output_df['流通市值(亿元)'] = output_df['market_cap_yuan'] / 1e8
    output_df = output_df.drop(columns=['market_cap_yuan'])
    output_df.rename(columns={'change_pct': '涨跌幅(%)'}, inplace=True)

    print("\n筛选结果预览（前10只）:")
    print(output_df.head(10).to_string(index=False))

    # 保存到 CSV（文件名避免特殊字符）
    safe_name = re.sub(r'[\\/*?:"<>|]', "", sector)
    filename = f"{safe_name}_筛选结果.csv"
    output_df.to_csv(filename, index=False, encoding='utf-8-sig')
    print(f"结果已保存至: {filename}")
    
    # 保存到数据库
    save_to_database(sector, filtered)

# --- 主程序 ---
def main():
    # 初始化数据库
    init_database()
    
    hot_sectors = get_hot_sectors()
    if not hot_sectors:
        print("未获取到热点概念，程序退出")
        return

    for sector in hot_sectors:
        process_concept(sector)

    print("\n" + "="*60)
    print("所有热点概念处理完成")
    print("="*60)

if __name__ == "__main__":
    main()