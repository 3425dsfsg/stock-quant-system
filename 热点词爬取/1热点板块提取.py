# -*- coding = utf-8 -*-
# @Time :2026/3/31 21:05
# @Autor:吴亦凡
# @File : 1热点板块提取.py
# @Software: PyCharm

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
热点板块分析工具
功能：读取韭菜公社高热度帖子CSV，调用阿里云DashScope qwen-plus模型，
      提取符合新浪财经概念白名单的热点板块，自动模糊匹配并保存结果。
"""

import dashscope
from dashscope import Generation
import json
import csv
import os
import sys
import pymysql
from datetime import datetime
from difflib import get_close_matches

# ================== 1. 配置 API Key ==================
DASHSCOPE_API_KEY = "your_dashscope_api_key_here"
dashscope.api_key = DASHSCOPE_API_KEY

# ================== MySQL数据库配置 ==================
DB_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',
    'database': 'jiuyangongshe',
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}

# ================== 2. 同花顺概念板块白名单 ==================
# 默认白名单（当数据库无法获取时使用）
DEFAULT_CONCEPTS = [
    "阿尔茨海默概念", "AI PC", "AI手机", "AI语料", "阿里巴巴概念", "安防", "白酒概念", "BC电池", "百度概念", "丙烯酸",
    "冰雪产业", "比亚迪概念", "参股保险", "宁德时代概念", "参股券商", "草甘膦", "参股银行", "长安汽车概念",
    "长三角一体化", "超超临界发电", "超导概念", "超级电容", "超级品牌", "车联网(车路协同)", "成飞概念",
    "充电桩", "宠物经济", "重组蛋白", "抽水蓄能", "传感器", "创投", "创新药", "储能", "存储芯片",
    "大豆", "大飞机", "代糖概念", "国家大基金持股", "锂电池概念", "电子竞技", "电子身份证", "低空经济",
    "第三代半导体", "地下管网", "电力物联网", "动力电池回收", "东数西算(算力)", "动物疫苗",
    "抖音概念(字节概念)", "短剧游戏", "独角兽概念", "多模态AI", "电子纸", "EDR概念", "ERP概念",
    "三胎概念", "ETC", "俄乌冲突概念", "F5G概念", "仿制药一致性评价", "钒电池", "飞行汽车(eVTOL)",
    "风电", "芬太尼", "氟化工概念", "福建自贸区", "富士康概念", "辅助生殖", "钙钛矿电池", "肝炎概念",
    "高端装备", "高股息精选", "高铁", "高压快充", "高压氧舱", "共封装光学(CPO)", "共同富裕示范区",
    "工业大麻", "工业互联网", "工业母机", "股权转让(并购重组)", "广东自贸区", "光伏概念", "光刻机",
    "光刻胶", "光热发电", "固废处理", "硅能源", "国产操作系统", "军工", "国企改革", "国资云",
    "固态电池", "金属钴", "共享单车", "供销社", "海工装备", "海南自贸区", "海峡两岸", "航空发动机",
    "国产航母", "航运概念", "毫米波雷达", "合成生物", "核电", "黑龙江自贸区", "横琴新区", "核污染防治",
    "互联网金融", "鸿蒙概念", "猴痘概念", "化肥", "换电概念", "黄金概念", "环氧丙烷", "华为概念",
    "华为海思概念股", "华为鲲鹏", "华为欧拉", "华为汽车", "华为昇腾", "沪股通", "互联网保险",
    "减肥药", "减速器", "建筑节能", "家庭医生", "家用电器", "京津冀一体化", "净水概念", "金属回收",
    "金属铝", "金属锌", "机器人概念", "机器视觉", "基因测序", "军工信息化", "军民融合", "举牌",
    "科创次新股", "可降解塑料", "可控核聚变", "可燃冰", "空间计算", "空气能热泵", "快手概念",
    "跨境电商", "垃圾分类", "冷链物流", "两轮车", "粮食概念", "量子科技", "磷化工", "流感",
    "露营经济", "绿色电力", "生态农业", "旅游概念", "毛发医疗", "蚂蚁集团概念", "煤化工概念",
    "煤炭概念", "免税店", "民爆概念", "MiniLED", "民营医院", "钠离子电池", "脑机接口", "NFT概念",
    "金属镍", "农村电商", "农机", "农业种植", "OLED", "苹果概念", "PM2.5", "POE胶膜", "PPP概念",
    "汽车拆解概念", "汽车电子", "汽车热管理", "汽车芯片", "期货概念", "青蒿素", "氢能源", "禽流感",
    "区块链", "染料", "燃料电池", "人工智能", "人形机器人", "人造肉", "人脸识别", "融资融券",
    "柔性屏(折叠屏)", "柔性直流输电", "乳业", "赛马概念", "上海国企改革", "上海自贸区", "商业航天",
    "深股通", "生物疫苗", "生物质能发电", "深圳国企改革", "时空大数据", "石墨电极", "石墨烯", "PCB概念",
    "食品安全", "手机游戏", "水利", "水泥概念", "数据安全", "数据确权", "数据要素", "数据中心",
    "数字货币", "数字经济", "数字孪生", "数字水印", "数字乡村", "Sora概念(文生视频)", "ST板块",
    "算力租赁", "钛白粉概念", "太赫兹", "碳交易", "碳纤维", "碳中和", "特钢概念", "特高压",
    "腾讯概念", "特色小镇", "特斯拉概念", "天津自贸区", "天然气", "体育产业", "金属铜",
    "同花顺出海50", "同花顺漂亮100", "同花顺中特估100", "铜缆高速连接", "统一大市场", "TOPCON电池",
    "土地流转", "托育服务", "土壤修复", "网红经济", "网络游戏", "网约车", "MCU芯片", "卫星导航",
    "文化传媒概念", "WiFi 6", "物联网", "无人机", "无人驾驶", "无人零售", "污水处理", "无线充电",
    "无线耳机", "物业管理", "雄安新区", "乡村振兴", "先进封装", "消毒剂", "消费电子概念",
    "小金属概念", "小米概念", "小米汽车", "细胞免疫治疗", "信创", "星闪概念", "新股与次新股",
    "新疆振兴", "新能源汽车", "芯片概念", "信托概念", "网络安全", "新型城镇化", "新型工业化",
    "新型烟草(电子烟)", "稀土永磁", "血氧仪", "虚拟电厂", "虚拟数字人", "虚拟现实", "牙科医疗",
    "烟草", "养鸡", "养老概念", "央企国企改革", "盐湖提锂", "眼科医疗", "液冷服务器", "页岩气",
    "一带一路", "移动支付", "医疗废物处理", "医美概念", "英伟达概念", "一体化压铸", "医疗器械概念",
    "有机硅概念", "幽门螺杆菌概念", "元宇宙", "粤港澳大湾区", "玉米", "云办公", "云计算", "云游戏",
    "语音技术", "预制菜", "医药电商", "在线教育", "中船系", "化债概念(AMC概念)", "智慧城市",
    "智慧灯杆", "智慧政务", "智能穿戴", "智能电网", "智能家居", "智能物流", "智能医疗", "智能音箱",
    "智能座舱", "知识产权保护", "职业教育", "中俄贸易概念", "中韩自贸区", "中芯国际概念", "中字头股票",
    "专精特新", "转基因", "注册制次新股", "猪肉", "证金持股", "摘帽", "装配式建筑", "足球概念",
    "租售同权", "自由贸易港", "3D打印", "5G", "6G概念"
]

# 全局变量：概念板块白名单
SINA_CONCEPTS = []

def get_concepts_from_database():
    """从数据库获取概念板块白名单"""
    try:
        conn = pymysql.connect(
            host=DB_CONFIG['host'],
            port=DB_CONFIG['port'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            database=DB_CONFIG['database'],
            charset=DB_CONFIG['charset']
        )
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT sector_name FROM sector_limit_up ORDER BY sector_name")
        results = cursor.fetchall()
        conn.close()
        
        if results:
            concepts = [row[0] for row in results]
            print(f"从数据库获取到 {len(concepts)} 个概念板块")
            return concepts
        else:
            print("数据库中无概念板块数据，使用默认白名单")
            return DEFAULT_CONCEPTS
    except Exception as e:
        print(f"从数据库获取概念板块失败: {e}，使用默认白名单")
        return DEFAULT_CONCEPTS

# ================== 3. 辅助函数 ==================
def read_csv_content(csv_path):
    """
    读取韭菜公社导出的 CSV 文件，提取标题和正文。
    自动识别包含 '标题'/'title' 和 '正文'/'content' 的列名。
    返回合并后的文本字符串。
    """
    contents = []
    try:
        with open(csv_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            if not fieldnames:
                print("CSV 文件无列名")
                return ""
            title_col = None
            content_col = None
            for col in fieldnames:
                if '标题' in col or col.lower() == 'title':
                    title_col = col
                if '正文' in col or col.lower() == 'content':
                    content_col = col
            if not title_col or not content_col:
                print(f"未找到标题或正文列，实际列名: {fieldnames}")
                return ""
            for row in reader:
                title = row.get(title_col, '').strip()
                content = row.get(content_col, '').strip()
                if content:
                    contents.append(f"【标题】{title}\n【内容】{content}")
        return "\n\n".join(contents)
    except Exception as e:
        print(f"读取 CSV 失败: {e}")
        return ""

def read_from_database():
    """
    从数据库的posts表中读取数据，提取标题和正文。
    返回合并后的文本字符串。
    """
    contents = []
    try:
        print(f"尝试连接数据库: {DB_CONFIG['host']}:{DB_CONFIG['port']}")
        conn = pymysql.connect(**DB_CONFIG)
        print("数据库连接成功")
        cursor = conn.cursor()

        cursor.execute("SELECT title, content FROM posts")
        print("SQL语句执行成功")

        posts = cursor.fetchall()
        print(f"查询到 {len(posts)} 个帖子")
        if not posts:
            print("数据库中无帖子数据")
            return ""

        for post in posts:
            title = post.get('title', '').strip() if post.get('title') else ''
            content = post.get('content', '').strip() if post.get('content') else ''
            if content:
                contents.append(f"【标题】{title}\n【内容】{content}")

        conn.close()
        print(f"从数据库读取了 {len(posts)} 个帖子")
        return "\n\n".join(contents)
    except Exception as e:
        print(f"读取数据库失败: {e}")
        import traceback
        traceback.print_exc()
        return ""

def fuzzy_match_concept(name, concept_list, cutoff=0.6):
    """
    模糊匹配：将 name 匹配到 concept_list 中最接近的概念。
    策略：精确匹配（忽略大小写）→ 包含匹配 → difflib 相似度匹配。
    返回匹配到的标准名称，若无匹配则返回 None。
    """
    clean_name = name.replace("概念", "").replace("板块", "").strip()

    name_lower = name.lower()
    for c in concept_list:
        if c.lower() == name_lower:
            return c

    clean_name_lower = clean_name.lower()
    for c in concept_list:
        c_clean = c.replace("概念", "").replace("板块", "").strip()
        if c_clean.lower() == clean_name_lower:
            return c

    for c in concept_list:
        if name in c or c in name:
            return c

    for c in concept_list:
        if clean_name in c or c in clean_name:
            return c

    matches = get_close_matches(clean_name, concept_list, n=1, cutoff=cutoff)
    if matches:
        return matches[0]
    return None

def extract_hot_sectors(news_text):
    """
    使用阿里云 DashScope qwen-plus 模型，强制要求输出必须在白名单内。
    返回 JSON 对象，包含 hot_sectors 和 summary。
    """
    if not news_text:
        print("没有可分析的文本内容")
        return None

    max_len = 12000
    if len(news_text) > max_len:
        news_text = news_text[:max_len] + "..."
        print(f"文本过长，已截断至 {max_len} 字符")

    concepts_str = "、".join(SINA_CONCEPTS)

    prompt = f"""
你是一位专业的同花顺概念板块分析师。请分析以下韭菜公社高热度帖子内容，提取出今日最有可能成为热点的 15-20 个具体板块。

【核心约束】
1. **必须**从下面提供的「同花顺概念板块白名单」中选择板块名称，不得使用白名单之外的任何名称。
2. 如果无法从白名单中找到匹配的概念，请输出空列表。
3. 每个板块需给出成为热点的核心原因（不超过 20 字）和热度评分（0~1 之间）。
4. 请尽量多提取符合当前市场热点的板块，确保输出数量在 15-20 个之间。

【同花顺概念板块白名单】（共 {len(SINA_CONCEPTS)} 个）：
{concepts_str}

【分析内容】：
{news_text}

【输出格式】必须输出严格的 JSON，不要有任何额外文字：
{{
  "hot_sectors": [
    {{"name": "白名单中的板块名称", "reason": "核心原因", "heat_score": 0.9}}
  ],
  "summary": "市场情绪总结（不超过 50 字）"
}}
"""

    try:
        print("正在调用阿里云 DashScope API...")
        response = Generation.call(
            model='qwen-plus',
            messages=[{'role': 'user', 'content': prompt}],
            result_format='message',
            temperature=0.1,
            max_tokens=3000,
            request_timeout=120
        )

        if response.status_code == 200:
            content = response.output.choices[0].message.content
            if '```json' in content:
                json_str = content.split('```json')[1].split('```')[0]
            elif '```' in content:
                json_str = content.split('```')[1].split('```')[0]
            else:
                json_str = content
            result = json.loads(json_str.strip())

            if 'hot_sectors' in result:
                valid = []
                for sec in result['hot_sectors']:
                    raw_name = sec.get('name')
                    if not raw_name:
                        continue
                    if raw_name in SINA_CONCEPTS:
                        valid.append(sec)
                    else:
                        matched = fuzzy_match_concept(raw_name, SINA_CONCEPTS, cutoff=0.6)
                        if matched:
                            print(f"[警告] 模型输出了 '{raw_name}'，已自动映射到白名单概念 '{matched}'")
                            sec['name'] = matched
                            valid.append(sec)
                        else:
                            print(f"[警告] 模型输出了 '{raw_name}'，无法匹配到白名单概念，已忽略")
                result['hot_sectors'] = valid
            return result
        else:
            print(f"API 调用失败，状态码: {response.status_code}")
            print(f"错误信息: {response.message}")
            return None
    except Exception as e:
        print(f"调用异常: {e}")
        import traceback
        traceback.print_exc()
        return None

# ================== 数据库操作函数 ==================
def init_database():
    """初始化数据库连接和表结构，并清空hot_sectors表"""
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
        CREATE TABLE IF NOT EXISTS hot_sectors (
            id INT PRIMARY KEY AUTO_INCREMENT,
            sector_name VARCHAR(100),
            reason TEXT,
            heat_score FLOAT,
            summary TEXT,
            analysis_date VARCHAR(50),
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')

        cursor.execute("TRUNCATE TABLE hot_sectors")
        print("已清空hot_sectors表")

        conn.commit()
        conn.close()
        print(f"数据库初始化成功: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"初始化数据库时出错: {e}")

def save_sectors_to_database(result):
    """将热点板块分析结果保存到数据库"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()

        today = datetime.now().strftime("%Y-%m-%d")

        if result.get('hot_sectors'):
            for sec in result['hot_sectors']:
                cursor.execute('''
                INSERT INTO hot_sectors (sector_name, reason, heat_score, summary, analysis_date, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ''', (
                    sec.get('name', ''),
                    sec.get('reason', ''),
                    sec.get('heat_score', 0),
                    result.get('summary', ''),
                    today,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                ))

        conn.commit()
        conn.close()
        print(f"\n热点板块数据已保存到数据库: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"保存到数据库时出错: {e}")

# ================== 4. 主程序 ==================
if __name__ == "__main__":
    # 初始化数据库
    init_database()

    # 动态获取概念板块白名单
    print("\n正在获取概念板块白名单...")
    SINA_CONCEPTS = get_concepts_from_database()
    print(f"当前白名单共 {len(SINA_CONCEPTS)} 个概念板块")
    print("-"*60)

    print("正在从数据库读取帖子数据...")
    news_text = read_from_database()
    if not news_text:
        print("未读取到有效内容，请检查数据库中是否有今日帖子数据。")
        sys.exit(1)

    print(f"成功读取内容，总长度: {len(news_text)} 字符")
    print("正在分析热点板块...")

    result = extract_hot_sectors(news_text)

    if result:
        print("\n" + "="*60)
        print("=== 热点板块分析结果 ===")
        print("="*60)
        if result.get('hot_sectors'):
            print(f"\n【热点板块】共提取 {len(result['hot_sectors'])} 个板块")
            for i, sec in enumerate(result['hot_sectors'], 1):
                print(f"\n{i}. {sec.get('name')}")
                print(f"   原因: {sec.get('reason')}")
                print(f"   热度: {sec.get('heat_score')}")
        else:
            print("\n未提取到热点板块（可能没有匹配白名单的概念）")
        if result.get('summary'):
            print(f"\n【市场情绪总结】\n{result['summary']}")
        print("="*60)

        output_dir = r"D:\Python_projects\PythonProject1\热点词爬取"
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, "热点板块分析结果.json")
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n结果已保存至: {output_path}")

        save_sectors_to_database(result)
    else:
        print("分析失败，请检查 API Key 或网络连接。")
