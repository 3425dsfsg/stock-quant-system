# -*- codeing = utf-8 -*-
# @Time :2026/4/8 18:37
# @Autor:吴亦凡
# @File : 3最终筛选出的成分股.py
# @Software: PyCharm

import pymysql
import pandas as pd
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

# --- 从数据库读取K线数据 ---
def get_kline_data():
    """从stock_kline表中读取K线数据"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor(pymysql.cursors.DictCursor)
        
        # 查询所有K线数据
        cursor.execute("SELECT * FROM stock_kline")
        
        data = cursor.fetchall()
        conn.close()
        
        # 转换为DataFrame
        df = pd.DataFrame(data)
        # 按股票代码+日期去重，保留最新一条
        before = len(df)
        df = df.drop_duplicates(subset=['stock_code', 'date'], keep='last')
        after = len(df)
        if before != after:
            print(f"去重: {before - after} 条重复记录已移除")
        print(f"从数据库读取到 {len(df)} 条K线数据")
        return df
    except Exception as e:
        print(f"读取数据库失败: {e}")
        return pd.DataFrame()

# --- 筛选成分股 ---
def filter_stocks(df):
    """按照规则筛选成分股"""
    if df.empty:
        print("没有数据可筛选")
        return pd.DataFrame()
    
    # 计算偏离度
    df['偏离度(%)'] = abs(df['close'] - df['ma18']) / df['ma18'] * 100
    
    # 计算墓碑线标志
    df['是墓碑线'] = df.apply(lambda row:
        (row['high'] - max(row['open'], row['close'])) >= (abs(row['close'] - row['open']) * 2)
        and (min(row['open'], row['close']) - row['low']) <= (abs(row['close'] - row['open']) * 0.5), axis=1)
    
    # 最终筛选
    final = df[
        (df['偏离度(%)'] <= 2) &       # 靠近18日线
        (~df['是墓碑线']) &            # 非墓碑线
        (df['is_active'] == True)       # 股性活跃
    ]
    
    print(f"筛选后剩余 {len(final)} 条数据")
    return final

# --- 初始化数据库（创建表 + 清空旧数据） ---
def init_database():
    """初始化数据库和表结构，并清空旧数据"""
    try:
        conn = pymysql.connect(
            host=DB_CONFIG['host'],
            port=DB_CONFIG['port'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            charset=DB_CONFIG['charset']
        )
        cursor = conn.cursor()
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DB_CONFIG['database']}")
        conn.select_db(DB_CONFIG['database'])
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS filtered_stocks (
            id INT PRIMARY KEY AUTO_INCREMENT,
            stock_code VARCHAR(20),
            date DATE,
            open FLOAT,
            high FLOAT,
            low FLOAT,
            close FLOAT,
            volume BIGINT,
            amount BIGINT,
            outstanding_share BIGINT,
            turnover FLOAT,
            ma18 FLOAT,
            change_pct FLOAT,
            max_10d_change_pct FLOAT,
            is_active BOOLEAN,
            deviation_pct FLOAT,
            is_tombstone BOOLEAN,
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')
        cursor.execute("TRUNCATE TABLE filtered_stocks")
        print("已清空 filtered_stocks 表")
        conn.commit()
        conn.close()
        print("数据库初始化成功")
    except Exception as e:
        print(f"数据库初始化失败: {e}")

# --- 保存筛选结果到数据库 ---
def save_filtered_to_database(df):
    """将筛选结果保存到数据库"""
    if df.empty:
        print("没有数据可保存")
        return
    
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 创建筛选结果表
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS filtered_stocks (
            id INT PRIMARY KEY AUTO_INCREMENT,
            stock_code VARCHAR(20),
            date DATE,
            open FLOAT,
            high FLOAT,
            low FLOAT,
            close FLOAT,
            volume BIGINT,
            amount BIGINT,
            outstanding_share BIGINT,
            turnover FLOAT,
            ma18 FLOAT,
            change_pct FLOAT,
            max_10d_change_pct FLOAT,
            is_active BOOLEAN,
            deviation_pct FLOAT,
            is_tombstone BOOLEAN,
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')
        
        # 清空表
        cursor.execute("TRUNCATE TABLE filtered_stocks")
        
        # 插入数据
        for _, row in df.iterrows():
            cursor.execute('''
            INSERT INTO filtered_stocks (stock_code, date, open, high, low, close, volume, amount, outstanding_share, turnover, ma18, change_pct, max_10d_change_pct, is_active, deviation_pct, is_tombstone, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (
                row['stock_code'],
                row['date'],
                row['open'],
                row['high'],
                row['low'],
                row['close'],
                row['volume'],
                row['amount'],
                row['outstanding_share'],
                row['turnover'],
                row['ma18'],
                row['change_pct'],
                row['max_10d_change_pct'],
                row['is_active'],
                row['偏离度(%)'],
                row['是墓碑线'],
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))
        
        conn.commit()
        conn.close()
        print(f"已将 {len(df)} 条筛选结果保存到数据库")
    except Exception as e:
        print(f"保存到数据库时出错: {e}")

# --- 保存筛选结果到CSV ---
def save_filtered_to_csv(df):
    """将筛选结果保存到CSV文件"""
    if df.empty:
        print("没有数据可保存")
        return
    
    # 整理输出列
    output_df = df[['stock_code', 'date', 'open', 'high', 'low', 'close', 'ma18', '偏离度(%)', 'is_active', '是墓碑线']].copy()
    output_df.rename(columns={
        'stock_code': '股票代码',
        'date': '日期',
        'open': '开盘',
        'high': '最高',
        'low': '最低',
        'close': '收盘',
        'ma18': 'MA18',
        'is_active': '股性活跃'
    }, inplace=True)
    
    # 保存到CSV
    output_df.to_csv("最终筛选成分股.csv", index=False, encoding='utf-8-sig')
    print("筛选结果已保存至: 最终筛选成分股.csv")

# --- 主程序 ---
def main():
    # 从数据库读取K线数据
    df = get_kline_data()
    
    # 筛选成分股
    filtered_df = filter_stocks(df)
    
    if not filtered_df.empty:
        # 保存到数据库
        save_filtered_to_database(filtered_df)

        # 保存到CSV
        save_filtered_to_csv(filtered_df)
        
        # 输出筛选结果预览
        print("\n=== 筛选结果预览（前10条）===")
        preview_df = filtered_df[['stock_code', 'date', 'close', 'ma18', '偏离度(%)', 'is_active', '是墓碑线']].head(10)
        preview_df.rename(columns={
            'stock_code': '股票代码',
            'date': '日期',
            'close': '收盘',
            'ma18': 'MA18',
            'is_active': '股性活跃'
        }, inplace=True)
        print(preview_df)
    else:
        print("没有股票符合筛选条件")

if __name__ == "__main__":
    main()