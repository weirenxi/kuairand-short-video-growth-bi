# -*- coding: utf-8 -*-
"""按依赖顺序执行数据分析与工作簿导出。"""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import json
import subprocess
import sys
import time


# 一、项目目录与 6 张必需原始数据文件清单
PROJECT_ROOT = Path(__file__).resolve().parents[1]  # 锁定项目根目录绝对路径
PYTHON_DIR = PROJECT_ROOT / "python"
RAW_DIR = PROJECT_ROOT / "data" / "raw"

REQUIRED_RAW_FILES = [
    "user_features_pure.csv",
    "video_features_basic_pure.csv",
    "video_features_statistic_pure.csv",
    "log_standard_4_08_to_4_21_pure.csv",
    "log_standard_4_22_to_5_08_pure.csv",
    "log_random_4_22_to_5_08_pure.csv",  # 实验期纯随机对照流水（1,186,059 行）
]

# 二、从业务计算到工作簿导出的执行顺序
PREPROCESS_SCRIPT = (
    "00_download_and_profile_data.py",
    "原始数据下载校验与 6 张官方表结构剖析",
)

PIPELINE_STEPS = [
    ("01_ips_debias_and_video_scoring.py", "主推荐页入口对齐检验与 7,583 条视频逆倾向去偏评分"),
    ("02_export_analysis_tables.py", "基础 BI 汇总表导出"),
    ("04_retention_supply_and_drivers.py", "双维负反馈、跨期深度留存、创作者基尼与多因素回归"),
    ("05_multitask_rerank_and_impact_sizing.py", "防泄露时间切分建模、多目标重排与三档收益测算"),
    ("08_engagement_funnel_duration_bias_and_ope.py", "八阶段互动漏斗、时长偏差、逆倾向拆解与画幅诊断"),
    ("09_filter_bubble_diversity_and_deep_stay.py", "题材多样性熵值留存、评论区停留深度与投稿折损"),
    ("10_survival_freshness_session_and_profile.py", "播放留存、新鲜度衰减、连续观看疲劳、八信号矩阵与 28 表 Excel 封包"),
    ("reporting_data.py", "校验汇总工作簿并补充中文展示列"),
]


def run_step(step_tag: str, script_name: str, desc: str) -> float:
    """运行单个编号脚本并输出中文进度与耗时，遇到非零退出码立即硬拦截中止。"""
    script_path = PYTHON_DIR / script_name
    if not script_path.exists():
        raise FileNotFoundError(f"未找到调度目标脚本：{script_path}")
    print(f"\n[{step_tag}] 开始执行 {script_name} | {desc}")
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(PROJECT_ROOT),  # 显式锁定项目根目录防相对路径漂移
        check=False,
    )
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0:
        print(f"[失败] {script_name} 异常退出（返回码 {proc.returncode}，耗时 {elapsed:.2f} 秒）")
        raise SystemExit(proc.returncode)  # 终止后续步骤，防止错误产物级联污染
    print(f"[完成] {script_name} 运行成功（耗时 {elapsed:.2f} 秒）")
    return elapsed


def ensure_raw_data_ready() -> float:
    """预检 6 张原始 CSV 文件是否齐备；若存在缺失则自动调用 00 号脚本完成准备。"""
    missing = [f for f in REQUIRED_RAW_FILES if not (RAW_DIR / f).exists()]  # 核对缺失文件列表
    if not missing:
        print(f"[预检通过] data/raw/ 下全部 {len(REQUIRED_RAW_FILES)} 张原始数据文件均已就绪。")
        return 0.0  # 预处理耗时记为 0 秒
    print(f"检测到 {len(missing)} 张原始文件缺失：{missing}，自动调用 00 号脚本准备数据...")
    return run_step(f"0/{len(PIPELINE_STEPS)}", PREPROCESS_SCRIPT[0], PREPROCESS_SCRIPT[1])


def validate_inputs(raw_dir: Path, schema_path: Path) -> None:
    """按公开样本的字段顺序、记录宽度和总行数核验输入。"""
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    if set(schema) != set(REQUIRED_RAW_FILES):  # 防止清单漏掉分析入口依赖的表
        raise ValueError("输入清单与运行脚本不一致")
    for name, spec in schema.items():
        path = raw_dir / name
        with path.open(encoding="utf-8-sig", newline="") as stream:  # 兼容带 BOM 的表头，保留引号内的换行
            rows = csv.reader(stream, strict=True)  # 严格解析引号，避免截断的末行被吞并
            columns = spec["columns"]
            if next(rows, None) != columns:  # 按顺序比较，防止按位置导入时字段错配
                raise ValueError(f"{name} 表头或字段顺序不符")
            count = 0
            for row in rows:
                if not row:  # 跳过空行，保留仅含空字段的记录
                    continue
                if len(row) != len(columns):
                    raise ValueError(f"{name} 第 {rows.line_num} 行字段数异常")
                count += 1
            if count != spec["rows"]:
                raise ValueError(f"{name} 应有 {spec['rows']} 条记录，实际 {count} 条")
            print(f"[核验通过] {name} 共 {count:,} 条记录")


def check_inputs() -> None:
    """在分析开始前报告输入异常。"""
    try:
        validate_inputs(RAW_DIR, PROJECT_ROOT / "data" / "input_schema.json")
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"原始数据核验失败，详见 data/README.md。{exc}") from exc


def main() -> None:
    """主入口：执行原始数据预检并依次执行分析与数据导出。"""
    total_t0 = time.perf_counter()
    print("快手短视频内容生态与推荐偏差分析")

    ensure_raw_data_ready()

    total_steps = len(PIPELINE_STEPS)
    for idx, (script_name, desc) in enumerate(PIPELINE_STEPS, start=1):
        run_step(f"{idx}/{total_steps}", script_name, desc)

    total_elapsed = time.perf_counter() - total_t0
    print(f"分析完成，共 {total_steps} 步，耗时 {total_elapsed:.1f} 秒。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="只核验本地公开样本，不下载或写入结果")
    if parser.parse_args().check_only:
        check_inputs()
    else:
        # 操作系统在进程退出时自动释放文件锁，避免并行覆盖工作簿。
        import os
        from pathlib import Path
        import tempfile
        import hashlib
        # 按项目路径区分不同副本，锁只写入系统临时目录。
        key = hashlib.sha256(str(Path(__file__).resolve()).encode()).hexdigest()
        # 保留锁文件，防止不同进程锁住两个同名文件。
        with (Path(tempfile.gettempdir()) / f"analysis-{key}.lock").open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)  # Windows 从当前偏移量开始锁定，统一使用首字节。
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    # Linux 和 macOS 使用非阻塞的整文件排他锁。
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise SystemExit(f"无法锁定输出目录，可能已有分析进程或目录权限不足。{exc}")
            main()
