# -*- codeing = utf-8 -*-
# @Time :2026/4/8 19:11
# @Autor:吴亦凡
# @File : 2获取经过第一轮筛选后成分股历史k线.py
# @Software: PyCharm


import akshare as ak
import pandas as pd
import time
import random
from datetime import datetime, timedelta
import pymysql

# --- 数据库配置 ---
DB_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',
    'database': 'jiuyangongshe',
    'charset': 'utf8mb4'
}

# --- 数据库初始化函数 ---
def init_database():
    """初始化数据库连接和表结构，并清空K线数据表"""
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
        
        # 创建K线数据表
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_kline (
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
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')
        
        # 清空K线数据表
        cursor.execute("TRUNCATE TABLE stock_kline")
        print("已清空stock_kline表")
        
        conn.commit()
        conn.close()
        print(f"数据库初始化成功: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"初始化数据库时出错: {e}")

# --- 从stock_components表获取股票代码 ---
def get_stock_codes():
    """从stock_components表中获取股票代码"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 查询所有股票代码（去重）
        cursor.execute("SELECT DISTINCT stock_code FROM stock_components")
        
        stocks = cursor.fetchall()
        conn.close()
        
        # 提取股票代码并转换格式
        stock_codes = []
        for stock in stocks:
            code = stock[0]
            # 转换股票代码格式，例如 002141.SZ -> sz002141
            if code.endswith('.SZ'):
                stock_codes.append('sz' + code.split('.')[0])
            elif code.endswith('.SH'):
                stock_codes.append('sh' + code.split('.')[0])
            else:
                # 如果格式不匹配，尝试直接添加
                stock_codes.append(code)
        
        print(f"从数据库获取到 {len(stock_codes)} 个股票代码")
        return stock_codes
    except Exception as e:
        print(f"获取股票代码失败: {e}")
        return []

def get_sina_history_data(symbol, start_date, end_date, max_retries=3):
    """
    使用新浪财经接口获取股票历史K线数据

    Parameters:
    -----------
    symbol : str
        带市场标识的股票代码，例如 "sz301630" 或 "sh600000"
    start_date : str
        开始日期，格式 "YYYYMMDD"，如 "20250301"
    end_date : str
        结束日期，格式 "YYYYMMDD"，如 "20260408"
    max_retries : int
        失败时的最大重试次数

    Returns:
    --------
    pd.DataFrame or None
        成功返回DataFrame，失败返回None
    """
    # 转换日期格式：'YYYYMMDD' -> 'YYYY-MM-DD'
    start_fmt = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
    end_fmt = f"{end_date[:4]}-{end_date[4:6]}-{end_date[6:8]}"

    for attempt in range(max_retries):
        try:
            # 调用新浪财经接口
            df = ak.stock_zh_a_daily(
                symbol=symbol,          # 需要带市场标识，如 "sz301630"
                start_date=start_fmt,
                end_date=end_fmt,
                adjust="qfq"            # 前复权，也可选 "hfq"（后复权）或 ""（不复权）
            )

            if df is None or df.empty:
                print(f"{symbol} 未获取到数据（可能停牌或无交易）")
                return None

            # 标准化列名（新浪返回的列名是英文）
            df.rename(columns={
                'date': '日期',
                'open': '开盘',
                'high': '最高',
                'low': '最低',
                'close': '收盘',
                'volume': '成交量',
                'amount': '成交额',
                'outstanding_share': '流通股',
                'turnover': '换手率'
            }, inplace=True)

            # 确保日期列为 datetime 类型
            df['日期'] = pd.to_datetime(df['日期'])

            # 计算技术指标
            if len(df) >= 18:
                # 1. 计算18日均线 (MA18)
                df['MA18'] = df['收盘'].rolling(window=18).mean()

                # 2. 计算股性活跃度
                # 首先计算每日涨跌幅，然后取近10日的最大值
                df['涨跌幅'] = df['收盘'].pct_change() * 100
                df['近10日最高涨幅'] = df['涨跌幅'].rolling(window=10).max()
                df['股性活跃'] = df['近10日最高涨幅'] >= 5
            else:
                print(f"{symbol} 数据不足18条，无法计算MA18和股性活跃度")
                df['MA18'] = None
                df['股性活跃'] = False

            return df

        except Exception as e:
            print(f"第 {attempt+1} 次获取 {symbol} 失败: {e}")
            if attempt < max_retries - 1:
                wait_time = random.uniform(1, 3)  # 随机等待1-3秒
                print(f"   等待 {wait_time:.1f} 秒后重试...")
                time.sleep(wait_time)
            else:
                print(f"股票 {symbol} 获取失败，已达最大重试次数")

    return None

def print_latest_indicators(df, symbol):
    """打印最新技术指标"""
    if df is None or df.empty:
        return

    latest = df.iloc[-1]
    print(f"\n=== {symbol} 最新技术指标 ===")
    print(f"日期: {latest['日期'].strftime('%Y-%m-%d')}")
    print(f"收盘价: {latest['收盘']:.2f}")
    if pd.notna(latest.get('MA18')):
        deviation = abs(latest['收盘'] - latest['MA18']) / latest['MA18'] * 100
        print(f"18日均线: {latest['MA18']:.2f}")
        print(f"偏离度: {deviation:.2f}%")
    print(f"股性活跃: {'是' if latest.get('股性活跃') else '否'}")

# --- 保存K线数据到数据库 ---
def save_kline_to_database(symbol, df):
    """将K线数据保存到数据库"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 插入数据
        for _, row in df.iterrows():
            # 处理NaN值
            ma18 = row.get('MA18', None)
            if pd.isna(ma18):
                ma18 = None
            
            change_pct = row.get('涨跌幅', 0)
            if pd.isna(change_pct):
                change_pct = 0
            
            max_10d_change_pct = row.get('近10日最高涨幅', 0)
            if pd.isna(max_10d_change_pct):
                max_10d_change_pct = 0
            
            cursor.execute('''
            INSERT INTO stock_kline (stock_code, date, open, high, low, close, volume, amount, outstanding_share, turnover, ma18, change_pct, max_10d_change_pct, is_active, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (
                symbol,
                row['日期'],
                row['开盘'],
                row['最高'],
                row['最低'],
                row['收盘'],
                row['成交量'],
                row['成交额'],
                row.get('流通股', 0),
                row.get('换手率', 0),
                ma18,
                change_pct,
                max_10d_change_pct,
                row.get('股性活跃', False),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))
        
        conn.commit()
        conn.close()
        print(f"已将 {len(df)} 条K线数据保存到数据库")
    except Exception as e:
        print(f"保存K线数据到数据库时出错: {e}")

# ================= 主程序 =================
if __name__ == "__main__":
    # 初始化数据库
    init_database()
    
    # 获取股票代码列表
    stock_codes = get_stock_codes()
    if not stock_codes:
        print("未获取到股票代码，程序退出")
        exit()
    
    # 自动计算日期范围
    today = datetime.now()
    end_date = today.strftime("%Y%m%d")
    start_date = (today - timedelta(days=30)).strftime("%Y%m%d")
    
    print(f"\n日期范围: {start_date} 到 {end_date}")
    print(f"共 {len(stock_codes)} 只股票需要处理")
    print("="*60)
    
    # 处理每只股票
    for i, symbol in enumerate(stock_codes, 1):
        print(f"\n[{i}/{len(stock_codes)}] 开始获取 {symbol} 的历史数据...")
        
        # 获取K线数据
        df = get_sina_history_data(symbol, start_date, end_date)
        
        if df is not None:
            # 保存到数据库
            save_kline_to_database(symbol, df)
            
            # 打印最新技术指标
            print_latest_indicators(df, symbol)
            
            # 预览数据（可选）
            print("\n=== 数据预览（最近5条）===")
            print(df[['日期', '开盘', '收盘', '最高', '最低', 'MA18', '股性活跃']].tail())
        
        # 避免请求过于频繁
        time.sleep(random.uniform(1, 2))
    
    print("\n" + "="*60)
    print("所有股票处理完成")
    print("="*60)