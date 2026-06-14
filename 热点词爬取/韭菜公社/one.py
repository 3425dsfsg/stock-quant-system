# -*- codeing = utf-8 -*-
# @Time :2026/3/31 17:00
# @Autor:吴亦凡
# @File : one.py
# @Software: PyCharm

import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime, timedelta
import csv
import os
import time
import pymysql
from playwright.sync_api import sync_playwright

# 目标网站URL
BASE_URL = "https://www.jiuyangongshe.com/?type=wx&login=1"

# 头部信息
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}

# 请求配置
REQUEST_TIMEOUT = 30
MAX_RETRIES = 3
RETRY_DELAY = 5

# 获取当前日期
today = datetime.now().strftime("%Y-%m-%d")

# 存储帖子数据
posts = []

# MySQL数据库连接信息
DB_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',  # 请修改为你的MySQL密码
    'database': 'jiuyangongshe',  # 数据库名
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}

# 初始化数据库
def init_database():
    """初始化数据库连接和表结构，并清空posts表"""
    try:
        # 首先连接到MySQL服务器
        conn = pymysql.connect(
            host=DB_CONFIG['host'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            charset=DB_CONFIG['charset']
        )
        cursor = conn.cursor()
        
        # 创建数据库（如果不存在）
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DB_CONFIG['database']}")
        
        # 切换到创建的数据库
        conn.select_db(DB_CONFIG['database'])
        
        # 创建帖子表
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS posts (
            id INT PRIMARY KEY AUTO_INCREMENT,
            title VARCHAR(255),
            author VARCHAR(100),
            content TEXT,
            hotness FLOAT,
            post_time VARCHAR(50),
            read_count INT,
            comment_count INT,
            link VARCHAR(255),
            created_at VARCHAR(50)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        ''')
        
        # 清空posts表
        cursor.execute("TRUNCATE TABLE posts")
        print("已清空posts表")
        
        conn.commit()
        conn.close()
        print(f"数据库初始化成功: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"初始化数据库时出错: {e}")

# 爬取帖子列表
def crawl_posts():
    print("开始爬取帖子列表...")
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(BASE_URL, headers=headers, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            
            # 保存页面内容用于调试
            with open("debug.html", "w", encoding="utf-8") as f:
                f.write(response.text)
            print("页面内容已保存到 debug.html")
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            # 查找帖子列表 - 使用class选择器（避免data-v-*哈希变化）
            community_bar = soup.find("div", class_="community-bar")
            if not community_bar:
                print("未找到community-bar容器")
                return
            
            post_list = community_bar.find("ul")
            if not post_list:
                print("未找到帖子列表ul")
                return
            
            post_items = post_list.find_all("li")
            print(f"找到 {len(post_items)} 个帖子项")
        
            for i, item in enumerate(post_items):
                try:
                    # 提取标题
                    title_elem = item.find("div", class_="book-title")
                    if not title_elem:
                        continue
                    title = title_elem.text.strip()
                    
                    # 提取链接 - 从内容区域的<a>标签中找
                    link = ""
                    all_links = item.find_all("a", href=True)
                    for a in all_links:
                        href = a.get("href")
                        if href and "/a/" in href:
                            link = href
                            break
                    
                    if not link:
                        continue
                    
                    # 提取发布时间
                    time_elem = item.find("div", class_="fs13-ash")
                    if not time_elem:
                        continue
                    post_time = time_elem.text.strip()
                    
                    # 提取作者
                    author_elem = item.find("div", class_="fs16-bold")
                    author = author_elem.text.strip() if author_elem else ""
                    
                    # 提取阅读量和评论数
                    read_count = 0
                    comment_count = 0
                    
                    handle_box = item.find("div", class_="handle-box")
                    if handle_box:
                        handles = handle_box.find_all("div", class_="handle")
                        for j, handle in enumerate(handles):
                            span = handle.find("span")
                            if span:
                                try:
                                    count = int(span.text.strip())
                                    if j == 0:  # 转发数
                                        pass
                                    elif j == 1:  # 评论数
                                        comment_count = count
                                    elif j == 2:  # 点赞数
                                        pass
                                except:
                                    pass
                    
                    # 检查是否为当日发布
                    if today in post_time:
                        # 爬取详情页（使用Playwright获取完整内容）
                        content, detail_read_count, detail_comment_count = crawl_detail_with_playwright(link)
                        
                        # 使用详情页的阅读量和评论数
                        if detail_read_count > 0:
                            read_count = detail_read_count
                        if detail_comment_count > 0:
                            comment_count = detail_comment_count
                        
                        posts.append({
                            "title": title,
                            "author": author,
                            "link": link,
                            "post_time": post_time,
                            "read_count": read_count,
                            "comment_count": comment_count,
                            "content": content
                        })
                        print(f"已爬取: {title}")
                        
                except Exception as e:
                    print(f"处理帖子 {i} 时出错: {e}")
                    continue
            
            break

        except Exception as e:
            if attempt < MAX_RETRIES:
                print(f"爬取帖子列表失败(第{attempt}次): {e}，{RETRY_DELAY}秒后重试...")
                time.sleep(RETRY_DELAY)
            else:
                print(f"爬取帖子列表失败(已重试{MAX_RETRIES}次): {e}")
            continue

# 使用Playwright爬取详情页（处理动态加载）
def crawl_detail_with_playwright(link):
    try:
        # 构建完整URL
        if not link.startswith("http"):
            link = "https://www.jiuyangongshe.com" + link
        
        content = ""
        read_count = 0
        comment_count = 0
        
        with sync_playwright() as p:
            # 启动浏览器
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            
            # 访问详情页
            page.goto(link, timeout=60000)
            
            # 等待页面加载完成
            page.wait_for_load_state('networkidle', timeout=60000)
            
            # 尝试点击"展开阅读全文"按钮
            try:
                # 等待按钮出现
                expand_buttons = page.query_selector_all('button:has-text("展开阅读全文"), .expand-button, .read-more')
                if expand_buttons:
                    for button in expand_buttons:
                        if button.is_visible():
                            button.click()
                            # 等待内容加载
                            page.wait_for_load_state('networkidle')
                            break
            except Exception as e:
                print(f"点击展开按钮时出错: {e}")
            
            # 提取正文内容
            try:
                # 尝试不同的选择器获取正文
                content_selectors = [
                    '.text-box',
                    '.article-content',
                    '.post-content',
                    '.content',
                    'section',
                    '.detail-container'
                ]
                
                for selector in content_selectors:
                    content_elem = page.query_selector(selector)
                    if content_elem:
                        content = content_elem.inner_text().strip()
                        # 过滤掉无关内容
                        lines = content.split('\n')
                        filtered_lines = []
                        for line in lines:
                            line = line.strip()
                            if line and len(line) > 20 and not any(keyword in line for keyword in [
                                "作者利益披露", "声明：", "评论（", "只看TA", "打赏作者", 
                                "转发", "收藏", "投诉", "复制链接", "分享到微信",
                                "有用", "无用", "真知无价", "个人打赏", "导入文档",
                                "同时转发", "发布", "热度排序", "最新发布", "最新互动"
                            ]):
                                filtered_lines.append(line)
                        content = '\n'.join(filtered_lines)
                        break
                
                # 如果没有找到正文，尝试从meta标签提取
                if not content:
                    meta_desc = page.query_selector('meta[name="description"]')
                    if meta_desc:
                        content = meta_desc.get_attribute('content') or ""
            except Exception as e:
                print(f"提取正文时出错: {e}")
            
            # 提取阅读量
            try:
                # 尝试不同的选择器获取阅读量
                read_selectors = [
                    '.read-count',
                    '.view-count',
                    'span:has-text("阅读")',
                    'div:has-text("阅读")'
                ]
                
                for selector in read_selectors:
                    read_elem = page.query_selector(selector)
                    if read_elem:
                        read_text = read_elem.inner_text()
                        match = re.search(r'(\d+)', read_text)
                        if match:
                            read_count = int(match.group(1))
                            break
            except Exception as e:
                print(f"提取阅读量时出错: {e}")
            
            # 提取评论数
            try:
                # 尝试不同的选择器获取评论数
                comment_selectors = [
                    '.comment-count',
                    '.reply-count',
                    'span:has-text("评论")',
                    'div:has-text("评论")'
                ]
                
                for selector in comment_selectors:
                    comment_elem = page.query_selector(selector)
                    if comment_elem:
                        comment_text = comment_elem.inner_text()
                        match = re.search(r'(\d+)', comment_text)
                        if match:
                            comment_count = int(match.group(1))
                            break
                
                # 如果没找到，尝试从评论区获取
                if comment_count == 0:
                    comment_list = page.query_selector_all('.comment-item, .comment-content li')
                    comment_count = len(comment_list)
            except Exception as e:
                print(f"提取评论数时出错: {e}")
            
            # 关闭浏览器
            browser.close()
        
        return content, read_count, comment_count
    except Exception as e:
        print(f"使用Playwright爬取详情页时出错: {e}")
        return "", 0, 0

# 计算时间衰减因子
def calculate_time_decay(post_time_str):
    try:
        # 解析时间
        post_time = datetime.strptime(post_time_str, "%Y-%m-%d %H:%M:%S")
        current_time = datetime.now()
        time_diff = current_time - post_time
        hours_diff = time_diff.total_seconds() / 3600
        
        # 计算时间衰减因子
        if hours_diff <= 2:
            return 1.0
        elif hours_diff <= 4:
            return 0.8
        elif hours_diff <= 6:
            return 0.5
        elif hours_diff <= 12:
            return 0.2
        else:
            return 0.0
    except Exception as e:
        print(f"计算时间衰减因子时出错: {e}")
        return 0.0

# 计算热度得分
def calculate_hotness(posts):
    if not posts:
        return []
    
    # 计算当日最大值用于归一化
    max_read = max(post["read_count"] for post in posts)
    max_comment = max(post["comment_count"] for post in posts)
    
    # 避免除零错误
    max_read = max(max_read, 1)
    max_comment = max(max_comment, 1)
    
    # 计算热度得分
    for post in posts:
        # 归一化
        read_norm = post["read_count"] / max_read
        comment_norm = post["comment_count"] / max_comment
        
        # 计算时间衰减因子
        time_decay = calculate_time_decay(post["post_time"])
        
        # 计算热度得分
        hotness = 0.4 * read_norm + 0.3 * comment_norm + 0.3 * time_decay
        post["hotness"] = round(hotness, 2)
    
    return posts

# 筛选高热度帖子
def filter_hot_posts(posts, threshold=0.3):
    return [post for post in posts if post.get("hotness", 0) > threshold]

# 按热度排序
def sort_by_hotness(posts):
    return sorted(posts, key=lambda x: x.get("hotness", 0), reverse=True)

# 保存为CSV文件
def save_to_csv(posts, output_dir):
    # 确保输出目录存在
    os.makedirs(output_dir, exist_ok=True)
    
    # 生成文件名
    filename = f"韭菜公社高热度帖子_{today}.csv"
    filepath = os.path.join(output_dir, filename)
    
    # 定义CSV字段
    fields = ['标题', '作者', '正文', '热度', '时间', '阅读量', '评论数', '链接']
    
    try:
        with open(filepath, 'w', newline='', encoding='utf-8-sig') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fields)
            writer.writeheader()
            
            for post in posts:
                row = {
                    '标题': post['title'],
                    '作者': post.get('author', ''),
                    '正文': post['content'],
                    '热度': post['hotness'],
                    '时间': post['post_time'],
                    '阅读量': post['read_count'],
                    '评论数': post['comment_count'],
                    '链接': post['link']
                }
                writer.writerow(row)
        
        print(f"\n数据已保存到: {filepath}")
    except Exception as e:
        print(f"保存CSV文件时出错: {e}")

# 保存到数据库
def save_to_database(posts):
    """将帖子数据保存到数据库"""
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        # 插入数据
        for post in posts:
            # 检查链接是否已存在，避免重复插入
            cursor.execute("SELECT id FROM posts WHERE link = %s", (post['link'],))
            if not cursor.fetchone():
                cursor.execute('''
                INSERT INTO posts (title, author, content, hotness, post_time, read_count, comment_count, link, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ''', (
                    post['title'],
                    post.get('author', ''),
                    post['content'],
                    post['hotness'],
                    post['post_time'],
                    post['read_count'],
                    post['comment_count'],
                    post['link'],
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                ))
        
        conn.commit()
        conn.close()
        print(f"\n数据已保存到数据库: {DB_CONFIG['database']}")
    except Exception as e:
        print(f"保存到数据库时出错: {e}")

# 输出结果
def output_results(posts):
    print("\n=== 当日高热度帖子 ===")
    for post in posts:
        try:
            print(f"【标题】{post['title']}")
            print(f"【正文】{post['content'][:200]}...")  # 只显示前200字符
            print(f"【热度】{post['hotness']}")
            print(f"【时间】{post['post_time']}")
            print("-" * 80)
        except UnicodeEncodeError:
            # 处理编码错误
            title = post['title'].encode('gbk', 'ignore').decode('gbk')
            content = post['content'][:200].encode('gbk', 'ignore').decode('gbk')
            post_time = post['post_time'].encode('gbk', 'ignore').decode('gbk')
            print(f"【标题】{title}")
            print(f"【正文】{content}...")
            print(f"【热度】{post['hotness']}")
            print(f"【时间】{post_time}")
            print("-" * 80)

# 主函数
def main():
    # 初始化数据库
    init_database()
    
    # 爬取帖子
    crawl_posts()
    
    # 计算热度
    posts_with_hotness = calculate_hotness(posts)
    
    # 筛选高热度帖子
    hot_posts = filter_hot_posts(posts_with_hotness)
    
    # 按热度排序
    sorted_hot_posts = sort_by_hotness(hot_posts)
    
    # 输出结果
    output_results(sorted_hot_posts)
    
    # 保存为CSV文件
    output_dir = "d:/Python_projects/PythonProject1/热点词爬取/韭菜公社"
    save_to_csv(sorted_hot_posts, output_dir)
    
    # 保存到数据库
    save_to_database(sorted_hot_posts)
    
    print(f"\n共找到 {len(sorted_hot_posts)} 个高热度帖子")

if __name__ == "__main__":
    main()


