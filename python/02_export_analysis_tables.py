# -*- coding: utf-8 -*-
"""基础 BI 汇总表导出。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


# 二、时长档位排列顺序及图内短标签映射表
DURATION_ORDER = [
    "1_极短视频(<=10s)",
    "2_短视频(10-20s)",
    "3_中短视频(20-35s)",
    "4_黄金叙事(35-60s)",
    "5_中长视频(60-120s)",
    "6_长视频(>120s)",
    "0_图文或未知时长",
]

DURATION_SHORT_LABEL = {
    "1_极短视频(<=10s)": "10秒内",
    "2_短视频(10-20s)": "10-20秒",
    "3_中短视频(20-35s)": "20-35秒",
    "4_黄金叙事(35-60s)": "35-60秒",
    "5_中长视频(60-120s)": "60-120秒",
    "6_长视频(>120s)": "2分钟以上",
    "0_图文或未知时长": "图文/未知",
}


def load_all_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """加载三期全量观看行为记录、视频基础档案、用户档案以及第 1 步生成的视频纠偏打分表。"""
    use_cols = [
        "user_id", "video_id", "date", "hourmin", "is_click", "is_like",
        "is_follow", "is_comment", "is_forward", "is_hate",
        "long_view", "play_time_ms", "duration_ms", "is_rand", "tab",
    ]
    df_pre = pd.read_csv(RAW_DIR / "log_standard_4_08_to_4_21_pure.csv", usecols=use_cols)
    df_pre["log_period"] = "1_实验前标准流"
    df_pre["stream_code"] = "standard_pre"

    df_exp = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_exp["log_period"] = "2_实验期标准流"
    df_exp["stream_code"] = "standard_exp"

    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd["log_period"] = "3_实验期随机流"
    df_rnd["stream_code"] = "random_exp"

    df_logs = pd.concat([df_pre, df_exp, df_rnd], ignore_index=True)
    df_logs["event_date"] = pd.to_datetime(
        df_logs["date"].astype(str), format="%Y%m%d"
    )
    df_logs["event_hour"] = (df_logs["hourmin"] // 100).clip(0, 23)
    df_logs["effective_play_s"] = (  # 负数归零、超过 5 分钟(300秒)挂机异常统一封顶
        df_logs["play_time_ms"].clip(lower=0, upper=300000) / 1000.0
    ).round(3)
    df_logs["is_strong_engage"] = (
        (df_logs["is_like"] == 1)
        | (df_logs["is_follow"] == 1)
        | (df_logs["is_comment"] == 1)
        | (df_logs["is_forward"] == 1)
    ).astype(int)
    df_logs["is_quality_view"] = (
        (df_logs["long_view"] == 1) & (df_logs["is_hate"] == 0)
    ).astype(int)

    # 读取视频基础档案，按“一视频一行 + 提取主标签”原则清洗，防止后续计算出现重复翻倍
    df_video = pd.read_csv(
        RAW_DIR / "video_features_basic_pure.csv",
        usecols=["video_id", "author_id", "video_type", "upload_type", "video_duration", "tag"],
    )
    df_video["video_type"] = df_video["video_type"].fillna("UNKNOWN").astype(str).str.strip()  # 补齐类型空值
    df_video["upload_type"] = df_video["upload_type"].fillna("UNKNOWN").astype(str).str.strip()  # 补齐来源空值
    df_video["video_duration_s"] = (df_video["video_duration"].fillna(0) / 1000.0).round(2)  # 毫秒换算为秒

    dur = df_video["video_duration"].fillna(-1)  # 缺失物理时长的视频用 -1 区分
    dur_conds = [
        dur <= 0,
        dur <= 10000,
        dur <= 20000,
        dur <= 35000,
        dur <= 60000,
        dur <= 120000,
    ]
    dur_labels = [
        "0_图文或未知时长",
        "1_极短视频(<=10s)",
        "2_短视频(10-20s)",
        "3_中短视频(20-35s)",
        "4_黄金叙事(35-60s)",
        "5_中长视频(60-120s)",
    ]
    df_video["duration_bucket"] = np.select(dur_conds, dur_labels, default="6_长视频(>120s)")

    tag_clean = df_video["tag"].fillna("").astype(str).str.strip()
    df_video["primary_tag"] = np.where(
        tag_clean == "", "unknown", tag_clean.str.split(",").str[0].str.strip()
    )

    df_user = pd.read_csv(
        RAW_DIR / "user_features_pure.csv",
        usecols=["user_id", "user_active_degree", "is_video_author", "register_days"],
    )
    df_scores = pd.read_csv(PROCESSED_DIR / "kuairand_video_ips_scores.csv")
    print(f"[数据准备] 已载入全量流水 {len(df_logs):,} 条、视频 {len(df_video):,} 条、用户 {len(df_user):,} 位")
    return df_logs, df_video, df_user, df_scores


def export_eight_bi_tables(
    df_logs: pd.DataFrame, df_video: pd.DataFrame, df_scores: pd.DataFrame
) -> dict[str, pd.DataFrame]:
    """按统一口径聚合计算 8 张 BI 标准数据表并分别保存为 CSV 文件。"""
    # 1. bi_kpi_summary：三段时期全站核心生态指标卡片表
    bi_kpi = (
        df_logs.groupby(["log_period", "stream_code"], as_index=False)
        .agg(
            exposures=("user_id", "size"),
            unique_users=("user_id", "nunique"),  # 覆盖独立人数
            unique_videos=("video_id", "nunique"),  # 覆盖独立视频数
            click_rate_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            long_view_rate_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            quality_view_rate_pct=("is_quality_view", lambda s: round(s.mean() * 100.0, 2)),
            strong_engage_rate_pct=("is_strong_engage", lambda s: round(s.mean() * 100.0, 2)),
            like_rate_pct=("is_like", lambda s: round(s.mean() * 100.0, 2)),
            hate_rate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
            avg_effective_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
        .sort_values("log_period")
        .reset_index(drop=True)
    )
    bi_kpi.to_csv(PROCESSED_DIR / "bi_kpi_summary.csv", index=False, encoding="utf-8-sig")

    # 2. bi_daily_trends：30 天逐日流量、活跃人数与观看指标趋势表
    df_logs["stream_cn"] = np.where(df_logs["is_rand"] == 0, "常规推荐流", "纯随机展示流")
    bi_daily = (
        df_logs.groupby(["event_date", "stream_code", "stream_cn", "is_rand"], as_index=False)
        .agg(
            exposures=("user_id", "size"),
            dau=("user_id", "nunique"),  # 当日去重活跃人数
            click_rate_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            long_view_rate_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            hate_rate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
            avg_effective_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
        .sort_values(["event_date", "is_rand"])
        .reset_index(drop=True)
    )
    bi_daily["event_date_str"] = bi_daily["event_date"].dt.strftime("%Y-%m-%d")
    bi_daily.to_csv(PROCESSED_DIR / "bi_daily_trends.csv", index=False, encoding="utf-8-sig")

    # 3. bi_hourly_diurnal：全天 0~23 点用户每小时刷视频高峰与观看耐心变化表
    std_all = df_logs[df_logs["is_rand"] == 0]
    bi_hourly = (
        std_all.groupby("event_hour", as_index=False)
        .agg(
            exposures=("user_id", "size"),
            click_rate_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            long_view_rate_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            strong_engage_rate_pct=("is_strong_engage", lambda s: round(s.mean() * 100.0, 2)),
            avg_effective_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
        .sort_values("event_hour")
        .reset_index(drop=True)
    )
    bi_hourly["exposure_share_pct"] = (
        bi_hourly["exposures"] * 100.0 / bi_hourly["exposures"].sum()
    ).round(2)
    bi_hourly.to_csv(PROCESSED_DIR / "bi_hourly_diurnal.csv", index=False, encoding="utf-8-sig")

    # 4. bi_tab_scenarios：15 个页面入口(tab 0~14)分布差异与指标对比表
    exp_only = df_logs[df_logs["stream_code"].isin(["standard_exp", "random_exp"])]
    tab_std = (
        exp_only[exp_only["is_rand"] == 0]
        .groupby("tab", as_index=False)
        .agg(
            std_exposures=("user_id", "size"),
            std_click_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            std_lv_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            std_hate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
        )
    )
    tab_rnd = (  # 汇总随机对照流在各页面的分布与表现
        exp_only[exp_only["is_rand"] == 1]
        .groupby("tab", as_index=False)
        .agg(
            rand_exposures=("user_id", "size"),
            rand_click_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            rand_lv_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
        )
    )
    bi_tabs = tab_std.merge(tab_rnd, on="tab", how="outer").fillna(0)  # 保留全部 15 个入口编号并补 0
    bi_tabs["std_exposures"] = bi_tabs["std_exposures"].astype(int)
    bi_tabs["rand_exposures"] = bi_tabs["rand_exposures"].astype(int)
    bi_tabs["std_share_pct"] = (bi_tabs["std_exposures"] * 100.0 / bi_tabs["std_exposures"].sum()).round(2)
    bi_tabs["rand_share_pct"] = (bi_tabs["rand_exposures"] * 100.0 / bi_tabs["rand_exposures"].sum()).round(2)
    bi_tabs = bi_tabs.sort_values("std_exposures", ascending=False).reset_index(drop=True)
    bi_tabs.to_csv(PROCESSED_DIR / "bi_tab_scenarios.csv", index=False, encoding="utf-8-sig")

    # 5. bi_duration_buckets：按视频自身物理时长分档对比常规流与随机流表现
    df_log_v = df_logs.merge(
        df_video[["video_id", "duration_bucket", "primary_tag", "video_type"]],
        on="video_id",
        how="left",
    )
    dur_std = (
        df_log_v[df_log_v["is_rand"] == 0]
        .groupby("duration_bucket", as_index=False)
        .agg(
            std_exposures=("user_id", "size"),
            std_click_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            std_lv_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            std_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
    )
    dur_rnd = (  # 计算随机展示流在各时长档位的真实基准
        df_log_v[df_log_v["is_rand"] == 1]
        .groupby("duration_bucket", as_index=False)
        .agg(
            rand_exposures=("user_id", "size"),
            rand_click_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            rand_lv_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            rand_hate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
            rand_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
    )
    v_supply_cnt = (
        df_video.groupby("duration_bucket", as_index=False)
        .agg(video_supply_cnt=("video_id", "nunique"))
    )
    bi_dur = v_supply_cnt.merge(dur_std, on="duration_bucket", how="left").merge(
        dur_rnd, on="duration_bucket", how="left"
    )
    bi_dur["order_key"] = bi_dur["duration_bucket"].map({k: i for i, k in enumerate(DURATION_ORDER)})
    bi_dur["short_label"] = bi_dur["duration_bucket"].map(DURATION_SHORT_LABEL)
    bi_dur = bi_dur.sort_values("order_key").drop(columns=["order_key"]).reset_index(drop=True)
    bi_dur.to_csv(PROCESSED_DIR / "bi_duration_buckets.csv", index=False, encoding="utf-8-sig")

    # 6. bi_primary_tags：按唯一主标签汇总主流题材表现（避免多标签造成统计重复翻倍）
    v_full = df_video.merge(df_scores, on="video_id", how="inner")
    bi_tags = (
        v_full[v_full["primary_tag"] != "unknown"]
        .groupby("primary_tag", as_index=False)
        .agg(
            video_cnt=("video_id", "nunique"),
            std_exposures=("std_exp_cnt", "sum"),
            rand_exposures=("rand_exp_cnt", "sum"),
            avg_ips_lv_pct=("ips_long_view_rate", lambda s: round(s.mean() * 100.0, 2)),
            avg_unbiased_play_s=("unbiased_play_s", lambda s: round(s.mean(), 2)),
            avg_unbiased_hate_pct=("unbiased_hate_rate", lambda s: round(s.mean() * 100.0, 4)),
        )
    )
    bi_tags = bi_tags[bi_tags["video_cnt"] >= 30].copy()  # 仅统计至少 30 条视频的主力内容标签
    bi_tags["std_exp_per_video"] = (bi_tags["std_exposures"] / bi_tags["video_cnt"]).round(1)
    bi_tags = bi_tags.sort_values("video_cnt", ascending=False).reset_index(drop=True)
    bi_tags.to_csv(PROCESSED_DIR / "bi_primary_tags.csv", index=False, encoding="utf-8-sig")

    # 7. bi_exposure_deciles：按常规流展示量从少到多均分 10 档，验证头部高度集中但长尾依然耐看
    v_dec = v_full.sort_values(["std_exp_cnt", "video_id"], ascending=[True, True]).reset_index(drop=True)
    v_dec["exposure_decile"] = pd.qcut(v_dec.index + 1, q=10, labels=[f"第{i}档" for i in range(1, 11)])
    bi_deciles = (
        v_dec.groupby("exposure_decile", as_index=False, observed=True)
        .agg(
            video_cnt=("video_id", "count"),
            total_std_exp=("std_exp_cnt", "sum"),
            total_rand_exp=("rand_exp_cnt", "sum"),
            avg_ips_lv_pct=("ips_long_view_rate", lambda s: round(s.mean() * 100.0, 2)),
            avg_utility_score=("multi_obj_utility_score", lambda s: round(s.mean(), 2)),
        )
    )
    bi_deciles["std_exp_share_pct"] = (
        bi_deciles["total_std_exp"] * 100.0 / bi_deciles["total_std_exp"].sum()
    ).round(2)
    bi_deciles["cum_std_share_pct"] = bi_deciles["std_exp_share_pct"].cumsum().round(2)  # 累计占比便于看马太曲线
    bi_deciles.to_csv(PROCESSED_DIR / "bi_exposure_deciles.csv", index=False, encoding="utf-8-sig")

    # 8. bi_video_gems：挑出排名前 100 的“低展示高完播潜力视频”重点运营扶植清单
    gems = v_full[
        (v_full["supply_tier"] == "低展示高完播潜力视频")
        & (v_full["video_type"] == "NORMAL")  # 排除商业广告，只扶持自然优质创作
    ].sort_values(["multi_obj_utility_score", "ips_long_view_rate"], ascending=[False, False]).head(100)
    gems_out = gems[
        [
            "video_id", "author_id", "primary_tag", "upload_type",
            "duration_bucket", "video_duration_s", "std_exp_cnt", "rand_exp_cnt",
            "ips_long_view_rate", "unbiased_play_s", "unbiased_hate_rate",
            "multi_obj_utility_score", "supply_tier",
        ]
    ].reset_index(drop=True)
    gems_out.to_csv(PROCESSED_DIR / "bi_video_gems.csv", index=False, encoding="utf-8-sig")

    print("[导出完成] 已生成 8 张标准化 BI 汇总 CSV 至 data/processed/")
    return {
        "bi_kpi": bi_kpi,
        "bi_daily": bi_daily,
        "bi_hourly": bi_hourly,
        "bi_tabs": bi_tabs,
        "bi_dur": bi_dur,
        "bi_tags": bi_tags,
        "bi_deciles": bi_deciles,
        "bi_gems": gems_out,
    }


def export_excel_pack(tables: dict[str, pd.DataFrame]) -> None:
    """将 8 张 BI 汇总表和 3 张统计对比检验表写入带斑马纹与自动列宽的 Excel 汇报包。"""
    df_ab = pd.read_csv(PROCESSED_DIR / "exp_tab1_ab_summary.csv")
    df_tier = pd.read_csv(PROCESSED_DIR / "exp_tab1_by_user_tier.csv")
    df_ad = pd.read_csv(PROCESSED_DIR / "exp_tab1_normal_vs_ad.csv")

    sheets = [
        ("01_核心时期总览", tables["bi_kpi"]),
        ("02_主推荐页对照检验", df_ab),
        ("03_分人群效果对比", df_tier),
        ("04_普通与广告差异", df_ad),
        ("05_入口分布与误差", tables["bi_tabs"]),
        ("06_每日走势明细", tables["bi_daily"]),
        ("07_24小时节律", tables["bi_hourly"]),
        ("08_时长分档对比", tables["bi_dur"]),
        ("09_主流标签表现", tables["bi_tags"]),
        ("10_流量集中度十档", tables["bi_deciles"]),
        ("11_潜力视频TOP100", tables["bi_gems"]),
    ]

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill(start_color="1C1630", end_color="1C1630", fill_type="solid")
    zebra_fill = PatternFill(start_color="F7F5FA", end_color="F7F5FA", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="1B1629")

    for sheet_name, df in sheets:
        ws = wb.create_sheet(title=sheet_name)
        cols = list(df.columns)
        ws.append(cols)
        for row_vals in df.itertuples(index=False, name=None):
            ws.append(list(row_vals))

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(df) + 1}"

        for col_idx, col_name in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

            max_len = max(  # 估算前 150 行中最长文本宽度，防止数字变“###”
                [len(str(col_name))] + [len(str(v)) for v in df.iloc[:150, col_idx - 1]]
            )
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 34)

        for r_idx in range(2, len(df) + 2):
            for c_idx in range(1, len(cols) + 1):
                c = ws.cell(row=r_idx, column=c_idx)
                c.font = body_font
                if r_idx % 2 == 0:
                    c.fill = zebra_fill

    out_xlsx = PROCESSED_DIR / "kuairand_bi_reporting_pack.xlsx"
    wb.save(out_xlsx)
    print(f"[Excel 完成] 已生成 {len(sheets)} 个工作表汇报包 -> {out_xlsx}")


def main() -> None:
    """主入口：依次执行 8 张 BI 汇总表导出、Excel 打包以及 6 张高清中文分析图生成。"""
    df_logs, df_video, _, df_scores = load_all_tables()
    tables = export_eight_bi_tables(df_logs, df_video, df_scores)
    export_excel_pack(tables)

    df_ab = pd.read_csv(PROCESSED_DIR / "exp_tab1_ab_summary.csv")  # 读取同入口对照检验汇总
    df_tier = pd.read_csv(PROCESSED_DIR / "exp_tab1_by_user_tier.csv")
    df_ad = pd.read_csv(PROCESSED_DIR / "exp_tab1_normal_vs_ad.csv")


if __name__ == "__main__":
    main()
