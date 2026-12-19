# -*- coding: utf-8 -*-
"""下载并核对快手短视频原始数据。"""

from __future__ import annotations

import json
import shutil
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import pandas as pd


# 一、全局变量与文件路径配置
ZENODO_URL = "https://zenodo.org/api/records/10439422/files/KuaiRand-Pure.tar.gz/content"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
ARCHIVE_PATH = PROJECT_ROOT / ".local" / "KuaiRand-Pure.tar.gz"
PROFILE_JSON_PATH = PROCESSED_DIR / "raw_schema_profile.json"


def download_archive(url: str = ZENODO_URL, dest: Path = ARCHIVE_PATH) -> Path:
    """下载官方数据集压缩包；如果本地已有完整文件则跳过重复下载。"""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 40 * 1024 * 1024:  # 检查文件是否已存在且大于 40 MB
        size_mb = dest.stat().st_size / 1024 / 1024  # 换算压缩包大小为兆字节
        print(f"[1/3] 压缩包已存在，自动跳过下载（{size_mb:.2f} MB）：{dest}")
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(".tar.gz.part")  # 先写入临时文件防止下载中断损坏
    headers = {"User-Agent": "Mozilla/5.0 (KuaiRand-BI-Pipeline)"}  # 设置请求头避免被服务器拦截
    req = urllib.request.Request(url, headers=headers)
    t0 = time.perf_counter()
    downloaded = 0
    chunk_size = 1024 * 1024

    print("[1/3] 正在从官方数据源下载 KuaiRand-Pure.tar.gz ...")
    with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out_f:
        total_bytes = int(resp.headers.get("Content-Length", "0") or 0)
        while True:
            buf = resp.read(chunk_size)
            if not buf:
                break
            out_f.write(buf)
            downloaded += len(buf)
            if total_bytes > 0 and (downloaded % (10 * chunk_size) < chunk_size or downloaded == total_bytes):
                pct = downloaded * 100.0 / total_bytes
                done_mb = downloaded / 1024 / 1024  # 换算已下载兆字节数
                all_mb = total_bytes / 1024 / 1024  # 换算总兆字节数
                print(f"      已下载 {done_mb:.2f} / {all_mb:.2f} MB ({pct:.1f}%)", flush=True)

    tmp_path.replace(dest)
    cost_s = time.perf_counter() - t0
    print(f"      下载完成，用时 {cost_s:.2f} 秒 -> {dest}")
    return dest


def extract_csvs(archive_path: Path = ARCHIVE_PATH, raw_dir: Path = RAW_DIR) -> list[Path]:
    """安全解压压缩包里的全部 CSV 数据文件并平铺放入 data/raw 目录。"""
    extracted: list[Path] = []
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            member_name = Path(member.name).name  # 只保留纯文件名，去掉多层子目录
            if not member_name.lower().endswith(".csv"):
                continue
            target_path = raw_dir / member_name
            if target_path.exists() and target_path.stat().st_size == member.size:
                extracted.append(target_path)
                continue
            src_stream = tf.extractfile(member)
            if src_stream is None:
                continue
            with src_stream, target_path.open("wb") as out_f:
                shutil.copyfileobj(src_stream, out_f)
            extracted.append(target_path)

    extracted.sort(key=lambda p: p.name)
    print(f"[2/3] 已准备就绪 {len(extracted)} 张原始 CSV 表（位于 {raw_dir}）")
    return extracted


def profile_csv(csv_path: Path) -> dict[str, Any]:
    """逐张检查单份 CSV 的行数、列数、缺失占比以及观看互动基准指标。"""
    df = pd.read_csv(csv_path, low_memory=False)
    n_rows, n_cols = int(df.shape[0]), int(df.shape[1])
    size_mb = round(csv_path.stat().st_size / 1024 / 1024, 2)

    missing_pct = (df.isna().mean() * 100.0).sort_values(ascending=False)  # 计算每列的空值百分比并从高到低排序
    top_missing = [  # 整理缺失比例最高的前 5 个字段
        {"column": str(col), "missing_pct": round(float(pct), 2)}
        for col, pct in missing_pct.items()
        if pct > 0  # 只保留确实存在空值的字段
    ][:5]

    info: dict[str, Any] = {
        "file": csv_path.name,
        "size_mb": size_mb,
        "rows": n_rows,
        "cols": n_cols,
        "columns": [str(c) for c in df.columns],
        "top_missing": top_missing,  # 缺失值排行摘要
        "is_log_table": csv_path.name.startswith("log_"),
    }

    if info["is_log_table"]:
        log_summary: dict[str, Any] = {
            "unique_users": int(df["user_id"].nunique()) if "user_id" in df.columns else None,  # 去重用户数
            "unique_videos": int(df["video_id"].nunique()) if "video_id" in df.columns else None,  # 去重视频数
        }
        if "date" in df.columns:
            log_summary["date_min"] = str(df["date"].min())
            log_summary["date_max"] = str(df["date"].max())
        if "is_rand" in df.columns:
            log_summary["is_rand_counts"] = {
                str(k): int(v) for k, v in df["is_rand"].value_counts(dropna=False).to_dict().items()
            }
        for sig in ("is_click", "long_view", "is_like", "is_follow", "is_hate"):
            if sig in df.columns:
                log_summary[f"{sig}_rate_pct"] = round(float(df[sig].mean() * 100.0), 2)
        if "play_time_ms" in df.columns:
            log_summary["avg_play_time_s"] = round(float(df["play_time_ms"].mean() / 1000.0), 2)
        info["log_metrics"] = log_summary

    return info


def main() -> None:
    """主入口：依次执行下载、解压与六表结构体检并写入 JSON 报告。"""
    # 六张原始表齐全时直接复用，缺失时只在临时目录保存压缩包。
    import tempfile
    schema = json.loads((PROJECT_ROOT / "data/input_schema.json").read_text(encoding="utf-8"))
    csv_files = sorted(RAW_DIR / name for name in schema)
    if not all(p.is_file() and p.stat().st_size for p in csv_files):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / ARCHIVE_PATH.name
            download_archive(dest=archive)
            csv_files = extract_csvs(archive)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    profiles = [profile_csv(p) for p in csv_files]
    total_log_rows = sum(p["rows"] for p in profiles if p["is_log_table"])

    payload = {
        "source": ZENODO_URL,
        "csv_count": len(profiles),
        "total_log_rows": total_log_rows,
        "tables": profiles,
    }
    PROFILE_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("=" * 84)
    print(f"[3/3] 原始数据体检完成 | 共 {len(profiles)} 张数据表 | 观看行为流水合计 {total_log_rows:,} 条")
    print("=" * 84)
    for p in profiles:
        print(f"  - {p['file']:<34s} {p['rows']:>10,d} 行 x {p['cols']:>3d} 列 ({p['size_mb']:>6.2f} MB)")
        if p.get("log_metrics"):  # 如果是流水表，追加展示点击与长播等基准比例
            lm = p["log_metrics"]
            print(
                f"      用户={lm['unique_users']:,} | 视频={lm['unique_videos']:,} | "
                f"日期=[{lm.get('date_min')}..{lm.get('date_max')}] | "
                f"点击率={lm.get('is_click_rate_pct')}% | 长播率={lm.get('long_view_rate_pct')}% | "
                f"点赞率={lm.get('is_like_rate_pct')}% | 不喜欢率={lm.get('is_hate_rate_pct')}%"
            )
    print(f"体检报告已保存至：{PROFILE_JSON_PATH}")
    print("=" * 84)


if __name__ == "__main__":
    main()
