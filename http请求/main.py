# -*- codeing = utf-8 -*-
# @Time :2026/5/16 19:08
# @Autor:吴亦凡
# @File : main.py
# @Software: PyCharm

"""
选股系统 API 服务
后端计算(FastAPI) + 前端展示(API接口)
支持手动触发各步骤执行、查询中间/最终结果、动态调整筛选参数
"""

import subprocess
import sys
import os
import json
import threading
import time
from datetime import datetime, date
from typing import Optional
from contextlib import asynccontextmanager

import pymysql
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# ==================== 路径配置 ====================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK_DIR = os.path.join(BASE_DIR, "股票数据")
SECTOR_DIR = os.path.join(BASE_DIR, "热点词爬取")
HTTP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HTTP_DIR, "static")

SCRIPTS = {
    "step1": {"name": "热点板块提取", "path": os.path.join(SECTOR_DIR, "1热点板块提取.py")},
    "step2": {"name": "涨停家股票池", "path": os.path.join(SECTOR_DIR, "2涨停家股票池.py")},
    "step3": {"name": "热点板块筛选(6维评分)", "path": os.path.join(SECTOR_DIR, "3热点板块筛选.py")},
    "step4": {"name": "成分股筛选", "path": os.path.join(STOCK_DIR, "1筛选热点概念板块下的成分股.py")},
    "step5": {"name": "获取历史K线", "path": os.path.join(STOCK_DIR, "2获取经过第一轮筛选后成分股历史k线.py")},
    "step6": {"name": "最终筛选成分股", "path": os.path.join(STOCK_DIR, "3最终筛选出的成分股.py")},
}

# ==================== 数据库配置 ====================
DB_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',
    'database': 'jiuyangongshe',
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}

# ==================== 全局配置 ====================
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "api_config.json")

DEFAULT_CONFIG = {
    "筛选参数": {
        "市值上限_亿": {"value": 50, "desc": "成分股流通市值上限(亿元)"},
        "涨幅上限_%": {"value": 3.0, "desc": "成分股涨跌幅上限(%)"},
        "偏离度阈值_%": {"value": 2.0, "desc": "远离18日线的最大偏离度(%)"},
        "股性活跃阈值_%": {"value": 5.0, "desc": "近10日最高涨幅阈值(%)"},
    },
    "趋势参数": {
        "高位阈值": {"value": 5, "desc": "涨停家数维持高位的最低值"},
        "连续天数": {"value": 3, "desc": "趋势判断的连续天数"},
        "下降容忍度": {"value": 0, "desc": "连续减少的容忍度"},
        "退潮跳过阈值": {"value": 3, "desc": "连续减少且当前涨停家数低于此值时跳过板块"},
    },
    "评分参数": {
        "涨停绝对热度_强阈值": {"value": 5, "desc": "涨停家数达到此值得满分(家)"},
        "涨停绝对热度_中阈值": {"value": 3, "desc": "涨停家数达到此值得中等分(家)"},
        "涨停绝对热度_低分比例": {"value": 0.2, "desc": "低于中阈值时得分占满分的比例"},
        "涨停密度_强阈值_%": {"value": 10, "desc": "涨停占比达到此值得满分(%)"},
        "涨停密度_中阈值_%": {"value": 5, "desc": "涨停占比达到此值得中等分(%)"},
        "梯队_满分板数": {"value": 5, "desc": "最高连板达到此值得基础分满分(板)"},
        "梯队_中值板数": {"value": 3, "desc": "最高连板达到此值得基础分中值(板)"},
        "梯队_首板阈值": {"value": 3, "desc": "宽度加分所需的最小首板数量(家)"},
        "梯队_宽度比例": {"value": 0.2, "desc": "宽度加分占本维度满分的最大比例"},
        "溢价_封单强阈值_%": {"value": 10, "desc": "封单强度(封单额/流通市值)达到此值得满分(%)"},
        "溢价_封单中阈值_%": {"value": 5, "desc": "封单强度达到此值得中值(%)"},
        "溢价_连板高分阈值": {"value": 5, "desc": "连板天数达到此值结合强封单得满分(板)"},
        "量价_放量倍数": {"value": 1.2, "desc": "放量判断：当日成交量>5日均量的倍数"},
        "量价_连续天数": {"value": 3, "desc": "连续放量上涨的考察天数"},
        "地位_强阈值_%": {"value": 8, "desc": "板块成交额占全市场比例达到此值得满分(%)"},
        "地位_中阈值_%": {"value": 5, "desc": "板块成交额占全市场比例达到此值得中分(%)"},
    }
}

task_status = {}
task_status_lock = threading.Lock()


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return dict(DEFAULT_CONFIG)


def save_config(config):
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def get_db():
    return pymysql.connect(**DB_CONFIG)


# ==================== Pydantic 模型 ====================

class ParamUpdate(BaseModel):
    path: str = Field(..., description="参数路径，如 '筛选参数.市值上限_亿'")
    value: float = Field(..., description="新的参数值")


class RunResponse(BaseModel):
    task_id: str
    message: str
    status_url: str


class TaskStatus(BaseModel):
    task_id: str
    step: str
    status: str
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    output: Optional[str] = None
    error: Optional[str] = None


# ==================== 应用初始化 ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_config()
    yield

app = FastAPI(
    title="选股系统 API",
    description="Python量化选股系统后端服务\n\n数据流程: 热点板块提取 → 涨停统计 → 5维评分筛选 → 成分股筛选 → K线获取 → 最终筛选",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ==================== 数据库查询工具 ====================

def query_table(table: str, fields: list = None, where: str = None, params: tuple = None,
                 order: str = None, limit: int = None, offset: int = None) -> list:
    try:
        conn = get_db()
        cursor = conn.cursor()
        cols = ", ".join(fields) if fields else "*"
        sql = f"SELECT {cols} FROM {table}"
        if where:
            sql += f" WHERE {where}"
        if order:
            sql += f" ORDER BY {order}"
        if limit:
            sql += f" LIMIT {limit}"
        if offset:
            sql += f" OFFSET {offset}"
        cursor.execute(sql, params or ())
        rows = cursor.fetchall()
        conn.close()
        return rows
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {e}")


def get_table_count(table: str, where: str = None, params: tuple = None) -> int:
    try:
        conn = get_db()
        cursor = conn.cursor()
        sql = f"SELECT COUNT(*) as cnt FROM {table}"
        if where:
            sql += f" WHERE {where}"
        cursor.execute(sql, params or ())
        result = cursor.fetchone()
        conn.close()
        return result['cnt'] if result else 0
    except Exception as e:
        return 0


# ==================== 脚本运行工具 ====================

def run_script(step_key: str):
    script_info = SCRIPTS.get(step_key)
    if not script_info:
        return {"error": f"未知步骤: {step_key}"}

    task_id = f"{step_key}_{int(time.time())}"
    with task_status_lock:
        task_status[task_id] = {
            "task_id": task_id,
            "step": step_key,
            "step_name": script_info["name"],
            "status": "running",
            "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": None,
            "output": "",
            "error": None
        }

    def _run():
        try:
            result = subprocess.run(
                [sys.executable, script_info["path"]],
                capture_output=True, text=True, timeout=600,
                cwd=os.path.dirname(script_info["path"])
            )
            with task_status_lock:
                status = "completed" if result.returncode == 0 else "failed"
                task_status[task_id]["status"] = status
                task_status[task_id]["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                task_status[task_id]["output"] = (result.stdout or "")[-3000:]
                if result.returncode != 0:
                    task_status[task_id]["error"] = (result.stderr or "")[-1000:]
        except subprocess.TimeoutExpired:
            with task_status_lock:
                task_status[task_id]["status"] = "timeout"
                task_status[task_id]["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                task_status[task_id]["error"] = "执行超时(>600秒)"
        except Exception as e:
            with task_status_lock:
                task_status[task_id]["status"] = "failed"
                task_status[task_id]["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                task_status[task_id]["error"] = str(e)[:500]

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return task_id


# ==================== API 端点 ====================

@app.get("/")
def root():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {
        "service": "选股系统 API",
        "version": "1.0.0",
        "docs": "/docs",
        "frontend": "请创建 static/index.html 前端页面",
        "数据流程": [
            "step1: 热点板块提取 (韭菜公社帖子 → AI分析 → hot_sectors表)",
            "step2: 涨停家股票池 (涨停股数据 → sector_limit_up表)",
            "step3: 热点板块筛选 (趋势过滤+6维评分 → filtered_sectors表)",
            "step4: 成分股筛选 (成分股+市值涨幅筛选 → stock_components表)",
            "step5: 获取历史K线 (akshare拉取K线 → stock_kline表)",
            "step6: 最终筛选成分股 (偏离度+股性筛选 → filtered_stocks表)",
        ]
    }


# -------------------- 状态检查 --------------------

@app.get("/api/status", summary="获取各步骤数据状态")
def get_system_status():
    tables_info = [
        ("posts", "原始帖子"),
        ("hot_sectors", "热点板块"),
        ("sector_limit_up", "板块涨停统计"),
        ("filtered_sectors", "筛选后强势板块"),
        ("stock_components", "成分股(第一轮)"),
        ("stock_kline", "历史K线数据"),
        ("filtered_stocks", "最终筛选成分股"),
    ]
    results = []
    for table, label in tables_info:
        count = get_table_count(table)
        results.append({"表名": table, "说明": label, "数据量": count})
    return {"各步骤数据状态": results}


@app.get("/api/tasks/{task_id}", summary="查询任务执行状态")
def get_task_status(task_id: str):
    with task_status_lock:
        status = task_status.get(task_id)
    if not status:
        raise HTTPException(status_code=404, detail="任务不存在")
    return status


@app.get("/api/tasks", summary="查询所有任务状态")
def list_tasks():
    with task_status_lock:
        return list(task_status.values())


# -------------------- 参数管理 --------------------

@app.get("/api/params", summary="获取当前筛选参数")
def get_params():
    return load_config()


@app.post("/api/params", summary="更新筛选参数")
def update_params(update: ParamUpdate):
    config = load_config()
    parts = update.path.split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=400, detail="参数路径格式错误，应为 '分类.参数名'")
    category, key = parts
    if category not in config or key not in config[category]:
        valid = [f"{cat}.{k}" for cat in config for k in config[cat]]
        raise HTTPException(status_code=400, detail=f"无效参数路径，可用参数: {valid}")
    config[category][key]["value"] = update.value
    save_config(config)
    return {"message": f"参数 '{update.path}' 已更新为 {update.value}", "config": config}


# -------------------- 数据查询 --------------------

@app.get("/api/data/posts", summary="查询原始帖子数据")
def get_posts(limit: int = Query(50, ge=1, le=200)):
    rows = query_table("posts", order="hotness DESC", limit=limit)
    return {"数据量": len(rows), "帖子列表": rows}


@app.get("/api/data/sector-limit-up", summary="查询板块涨停统计")
def get_sector_limit_up(limit: int = Query(50, ge=1, le=200)):
    rows = query_table("sector_limit_up", order="date DESC, limit_up_count DESC", limit=limit)
    return {"数据量": len(rows), "涨停统计": rows}


@app.get("/api/data/hot-sectors", summary="查询热点板块列表")
def get_hot_sectors(limit: int = Query(50, ge=1, le=200)):
    rows = query_table("hot_sectors", order="heat_score DESC", limit=limit)
    return {"数据量": len(rows), "热点板块": rows}


@app.get("/api/data/filtered-sectors", summary="查询筛选后的强势板块")
def get_filtered_sectors(limit: int = Query(50, ge=1, le=200)):
    rows = query_table("filtered_sectors", order="total_score DESC", limit=limit)
    return {"数据量": len(rows), "筛选结果": rows}


@app.get("/api/data/stock-components", summary="查询第一轮成分股")
def get_stock_components(
    sector: Optional[str] = Query(None, description="按板块名称筛选"),
    max_market_cap: Optional[float] = Query(None, description="流通市值上限(亿元)"),
    max_change: Optional[float] = Query(None, description="涨跌幅上限(%)"),
    limit: int = Query(100, ge=1, le=500)
):
    config = load_config()
    params_config = config["筛选参数"]
    mc = max_market_cap if max_market_cap is not None else params_config["市值上限_亿"]["value"]
    cp = max_change if max_change is not None else params_config["涨幅上限_%"]["value"]

    where_parts = [f"market_cap_yuan_billion <= {mc}", f"change_pct <= {cp}"]
    where_params = []
    if sector:
        where_parts.append("sector_name = %s")
        where_params.append(sector)

    rows = query_table(
        "stock_components",
        where=" AND ".join(where_parts),
        params=tuple(where_params) if where_params else None,
        order="change_pct DESC",
        limit=limit
    )
    return {
        "数据量": len(rows),
        "筛选条件": {"市值上限(亿)": mc, "涨幅上限(%)": cp, "板块": sector or "全部"},
        "成分股": rows
    }


@app.get("/api/data/stock-kline", summary="查询股票K线数据")
def get_stock_kline(
    code: Optional[str] = Query(None, description="股票代码(如 sz002599)"),
    limit: int = Query(60, ge=1, le=500)
):
    if code:
        rows = query_table(
            "stock_kline",
            where="stock_code = %s",
            params=(code,),
            order="date DESC",
            limit=limit
        )
    else:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT stock_code FROM stock_kline ORDER BY stock_code")
        codes = [r['stock_code'] for r in cursor.fetchall()]
        conn.close()
        return {"可选股票代码": codes, "提示": "使用 ?code=xxx 查询具体K线数据"}

    return {"股票代码": code, "数据量": len(rows), "K线数据": rows}


@app.get("/api/data/filtered-stocks", summary="查询最终筛选成分股")
def get_filtered_stocks(
    max_deviation: Optional[float] = Query(None, description="偏离度上限(%)"),
    is_active: Optional[bool] = Query(None, description="是否股性活跃"),
    limit: int = Query(100, ge=1, le=500)
):
    config = load_config()
    dev = max_deviation if max_deviation is not None else config["筛选参数"]["偏离度阈值_%"]["value"]

    where_parts = [f"deviation_pct <= {dev}"]
    if is_active is not None:
        where_parts.append(f"is_active = {1 if is_active else 0}")

    rows = query_table(
        "filtered_stocks",
        where=" AND ".join(where_parts),
        order="deviation_pct ASC",
        limit=limit
    )
    return {
        "数据量": len(rows),
        "筛选条件": {"偏离度上限(%)": dev, "仅股性活跃": is_active if is_active is not None else "全部"},
        "成分股": rows
    }


# -------------------- 触发执行 --------------------

@app.post("/api/run/{step}", summary="触发运行指定步骤")
def run_step(step: str, background_tasks: BackgroundTasks):
    if step not in SCRIPTS:
        all_steps = list(SCRIPTS.keys())
        raise HTTPException(status_code=400, detail=f"未知步骤: {step}，可选: {all_steps}")

    task_id = run_script(step)
    if isinstance(task_id, dict):
        raise HTTPException(status_code=500, detail=task_id["error"])

    return RunResponse(
        task_id=task_id,
        message=f"开始执行: {SCRIPTS[step]['name']}",
        status_url=f"/api/tasks/{task_id}"
    )


@app.post("/api/run/all", summary="触发运行全流程(所有步骤)")
def run_all(background_tasks: BackgroundTasks):
    task_ids = {}
    for step in ["step1", "step2", "step3", "step4", "step5", "step6"]:
        task_id = run_script(step)
        if isinstance(task_id, dict):
            task_ids[step] = {"error": task_id["error"]}
        else:
            task_ids[step] = {"task_id": task_id, "status_url": f"/api/tasks/{task_id}"}
        time.sleep(1)

    return {
        "message": "全流程触发完成，各步骤依次执行",
        "tasks": task_ids
    }


# ==================== 启动入口 ====================

if __name__ == "__main__":
    import uvicorn
    print("=" * 60)
    print("选股系统 API 服务启动")
    print(f"API文档: http://localhost:8000/docs")
    print(f"接口地址: http://localhost:8000")
    print("=" * 60)
    uvicorn.run(app, host="0.0.0.0", port=8000)