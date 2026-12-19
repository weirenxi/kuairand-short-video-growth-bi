# -*- coding: utf-8 -*-
"""八阶段互动漏斗、时长偏差、逆倾向拆解与画幅诊断。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd


# 一、目录路径与全局样式激活
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROC_DIR = PROJECT_ROOT / "data" / "processed"

PROC_DIR.mkdir(parents=True, exist_ok=True)


def compute_all_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """基于主推荐页(tab=1)真实日志，一次性算出 4 份专题行为与纠偏拆解 BI 表。"""
    use_cols = [
        "user_id", "video_id", "tab", "is_rand", "is_click",
        "long_view", "is_like", "is_follow", "is_comment",
        "is_forward", "is_hate", "is_profile_enter",
        "play_time_ms", "duration_ms",
    ]
    df_std = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_std = df_std[df_std["tab"] == 1].copy()  # 仅保留实验期主推荐页常规流(223,513)
    df_rnd = df_rnd[df_rnd["tab"] == 1].copy()  # 仅保留实验期主推荐页纯随机流(1,178,025)

    # 1. 计算 7 阶段短视频互动深层漏斗（对比常规推荐相对于纯随机的逐级放大倍数）
    stages = [
        (1, "1_展示曝光", lambda d: np.ones(len(d), dtype=bool)),
        (2, "2_有效观看(>=2秒)", lambda d: d["play_time_ms"] >= 2000),
        (3, "3_点击播放", lambda d: d["is_click"] == 1),
        (4, "4_长播完播", lambda d: d["long_view"] == 1),
        (5, "5_完整播完一遍", lambda d: (d["duration_ms"] > 0) & (d["play_time_ms"] >= d["duration_ms"])),
        (6, "6_积极互动(赞评转关)", lambda d: (d["is_like"] == 1) | (d["is_comment"] == 1) | (d["is_forward"] == 1) | (d["is_follow"] == 1)),
        (7, "7_进主页或关注", lambda d: (d["is_profile_enter"] == 1) | (d["is_follow"] == 1)),
    ]
    n_std, n_rnd = len(df_std), len(df_rnd)
    funnel_rows = []
    for order_id, st_name, cond_fn in stages:
        c_std = int(cond_fn(df_std).sum())
        c_rnd = int(cond_fn(df_rnd).sum())
        r_std = c_std / n_std * 100.0
        r_rnd = c_rnd / n_rnd * 100.0
        lift_x = (r_std / r_rnd) if r_rnd > 0 else 0.0
        funnel_rows.append({
            "stage_order": order_id,
            "stage_name": st_name,
            "std_count": c_std,
            "rand_count": c_rnd,  # 纯随机对照命中次数
            "std_rate_pct": round(r_std, 3),
            "rand_rate_pct": round(r_rnd, 3),  # 纯随机对照相对曝光转化率(%)
            "lift_multiplier": round(lift_x, 2),
        })
    # 补充单独一行“关注作者”精准转化作为补充参考指标
    f_std = int((df_std["is_follow"] == 1).sum())
    f_rnd = int((df_rnd["is_follow"] == 1).sum())
    r_fs = f_std / n_std * 100.0
    r_fr = f_rnd / n_rnd * 100.0
    funnel_rows.append({
        "stage_order": 8,
        "stage_name": "8_新增关注作者",
        "std_count": f_std,
        "rand_count": f_rnd,
        "std_rate_pct": round(r_fs, 4),
        "rand_rate_pct": round(r_fr, 4),
        "lift_multiplier": round(r_fs / r_fr, 2),
    })
    df_funnel = pd.DataFrame(funnel_rows)
    df_funnel.to_csv(PROC_DIR / "bi_engagement_funnel.csv", index=False, encoding="utf-8-sig")

    # 2. 检验纯随机无偏测试下的“时长偏差”现象（秒数上升 vs 完成比骤降）
    df_rnd["dur_bucket"] = pd.cut(  # 沿用全项目统一 7 个时长分档口径
        df_rnd["duration_ms"],
        bins=[-999, 0, 10000, 20000, 35000, 60000, 120000, 99999999],
        labels=["0_图文或未知", "1_10秒内", "2_10-20秒", "3_20-35秒", "4_35-60秒", "5_60-120秒", "6_120秒以上"],
    )
    df_rnd["play_s"] = df_rnd["play_time_ms"].clip(0, 300000) / 1000.0
    df_rnd["watch_ratio"] = np.where(  # 观看完成比以 3.0 倍封顶防止异常循环刷量扭曲均值
        df_rnd["duration_ms"] > 0,
        (df_rnd["play_time_ms"].clip(0, 300000) / df_rnd["duration_ms"]).clip(0, 3.0),
        np.nan,
    )
    df_rnd["full_comp"] = np.where(df_rnd["duration_ms"] > 0, (df_rnd["play_time_ms"] >= df_rnd["duration_ms"]).astype(float), np.nan)
    df_rnd["repeat_120"] = np.where(df_rnd["duration_ms"] > 0, (df_rnd["play_time_ms"] >= 1.2 * df_rnd["duration_ms"]).astype(float), np.nan)

    dur_rows = []
    for b_name, grp in df_rnd.groupby("dur_bucket", observed=False):
        dur_rows.append({
            "duration_bucket": str(b_name),
            "short_label": str(b_name).split("_", 1)[1],
            "rand_exposures": int(len(grp)),
            "rand_lvr_pct": round(float(grp["long_view"].mean()) * 100.0, 2),
            "avg_play_s": round(float(grp["play_s"].mean()), 2),
            "avg_watch_ratio_pct": round(float(grp["watch_ratio"].mean()) * 100.0, 2) if grp["watch_ratio"].notna().any() else 0.0,
            "full_complete_pct": round(float(grp["full_comp"].mean()) * 100.0, 2) if grp["full_comp"].notna().any() else 0.0,
            "repeat_watch_120_pct": round(float(grp["repeat_120"].mean()) * 100.0, 2) if grp["repeat_120"].notna().any() else 0.0,
        })
    df_dur_bias = pd.DataFrame(dur_rows)
    df_dur_bias.to_csv(PROC_DIR / "bi_duration_bias_paradox.csv", index=False, encoding="utf-8-sig")

    # 3. 离线策略评估与偏差拆解（在双流均覆盖且随机 >= 20 次的视频池上执行 SNIPS 逆倾向纠偏）
    s_agg = df_std.groupby("video_id").agg(sn=("is_click", "size"), sctr=("is_click", "mean"), slvr=("long_view", "mean")).reset_index()
    r_agg = df_rnd.groupby("video_id").agg(rn=("is_click", "size"), rctr=("is_click", "mean"), rlvr=("long_view", "mean")).reset_index()
    both = s_agg.merge(r_agg, on="video_id", how="inner")
    both = both[both["rn"] >= 20].copy()  # 仅选取随机采样充足的视频保证真实基准稳健

    naive_ctr = float((both["sn"] * both["sctr"]).sum() / both["sn"].sum()) * 100.0
    naive_lvr = float((both["sn"] * both["slvr"]).sum() / both["sn"].sum()) * 100.0
    true_ctr = float((both["rn"] * both["rctr"]).sum() / both["rn"].sum()) * 100.0
    true_lvr = float((both["rn"] * both["rlvr"]).sum() / both["rn"].sum()) * 100.0

    # 视频级展示倾向得分 p(v) = 该视频常规展示占比；按 p5 截断防止极小倾向得分导致方差膨胀
    p_v = both["sn"] / both["sn"].sum()
    p_clipped = np.clip(p_v, np.percentile(p_v, 5), None)
    w_snips = (1.0 / p_clipped) * both["sn"]
    snips_ctr = float((w_snips * both["sctr"]).sum() / w_snips.sum()) * 100.0
    snips_lvr = float((w_snips * both["slvr"]).sum() / w_snips.sum()) * 100.0

    pop_bias_ctr = naive_ctr - snips_ctr
    pop_bias_lvr = naive_lvr - snips_lvr
    match_lift_ctr = snips_ctr - true_ctr
    match_lift_lvr = snips_lvr - true_lvr

    df_ope = pd.DataFrame([
        {
            "stage_order": 1,
            "eval_stage": "1_纯随机无偏基准(真实内容底盘)",
            "ctr_pct": round(true_ctr, 2),
            "long_view_pct": round(true_lvr, 2),
            "lvr_delta_pp": round(true_lvr, 2),
            "covered_videos": int(len(both)),
        },
        {
            "stage_order": 2,
            "eval_stage": "2_SNIPS逆倾向纠偏(剔除热门集中偏差)",
            "ctr_pct": round(snips_ctr, 2),
            "long_view_pct": round(snips_lvr, 2),
            "lvr_delta_pp": round(match_lift_lvr, 2),
            "covered_videos": int(len(both)),
        },
        {
            "stage_order": 3,
            "eval_stage": "3_常规推荐表观均值(含热门倾斜)",
            "ctr_pct": round(naive_ctr, 2),
            "long_view_pct": round(naive_lvr, 2),
            "lvr_delta_pp": round(pop_bias_lvr, 2),
            "covered_videos": int(len(both)),
        },
    ])
    df_ope.to_csv(PROC_DIR / "bi_ope_debias_benchmark.csv", index=False, encoding="utf-8-sig")

    # 4. 视频画幅规格（竖屏 9:16 vs 横屏 16:9 vs 方屏/未知）在纯随机测试中的无偏表现
    df_vbasic = pd.read_csv(RAW_DIR / "video_features_basic_pure.csv", usecols=["video_id", "server_width", "server_height"])
    df_or = df_rnd.merge(df_vbasic, on="video_id", how="left")
    w = df_or["server_width"].fillna(0)
    h = df_or["server_height"].fillna(0)
    df_or["orientation_cn"] = np.where(
        (w <= 0) | (h <= 0), "3_方屏或未知",
        np.where(h > w, "1_竖屏(9:16)", np.where(w > h, "2_横屏(16:9)", "3_方屏或未知"))
    )
    ori_rows = []
    for o_name, grp in df_or.groupby("orientation_cn"):
        ori_rows.append({
            "orientation_cn": str(o_name),
            "short_label": str(o_name).split("_", 1)[1],
            "rand_exposures": int(len(grp)),
            "video_cnt": int(grp["video_id"].nunique()),
            "share_pct": round(len(grp) / len(df_or) * 100.0, 2),
            "rand_click_pct": round(float(grp["is_click"].mean()) * 100.0, 2),
            "rand_lvr_pct": round(float(grp["long_view"].mean()) * 100.0, 2),
            "rand_hate_per_10k": round(float(grp["is_hate"].mean()) * 10000.0, 2),
        })
    df_orient = pd.DataFrame(ori_rows).sort_values("rand_exposures", ascending=False)
    df_orient.to_csv(PROC_DIR / "bi_video_orientation_diag.csv", index=False, encoding="utf-8-sig")

    print(
        f"[专题分析] 漏斗关注放大 {r_fs/r_fr:.2f}x | 时长偏差比 {df_dur_bias.loc[df_dur_bias['short_label']=='10秒内','avg_watch_ratio_pct'].iloc[0]:.1f}%->{df_dur_bias.loc[df_dur_bias['short_label']=='120秒以上','avg_watch_ratio_pct'].iloc[0]:.1f}% | "
        f"SNIPS纠偏 {naive_lvr:.2f}%->{snips_lvr:.2f}% (真匹配+{match_lift_lvr:.2f}pp, 热门偏见+{pop_bias_lvr:.2f}pp)"
    )
    return df_funnel, df_dur_bias, df_ope, df_orient


def append_sheets_to_excel(
    df_funnel: pd.DataFrame,
    df_dur_bias: pd.DataFrame,
    df_ope: pd.DataFrame,
    df_orient: pd.DataFrame,
) -> None:
    """将新增的 4 张专题汇总表写入总 Excel 汇报包（升级至 22 工作表）。"""
    xlsx_path = PROC_DIR / "kuairand_bi_reporting_pack.xlsx"
    wb = openpyxl.load_workbook(xlsx_path)
    header_fill = PatternFill(start_color="1C1630", end_color="1C1630", fill_type="solid")
    zebra_fill = PatternFill(start_color="F7F5FA", end_color="F7F5FA", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="1B1629")

    new_sheets = [
        ("bi_engagement_funnel", df_funnel),
        ("bi_duration_bias_paradox", df_dur_bias),
        ("bi_ope_debias_benchmark", df_ope),
        ("bi_video_orientation_diag", df_orient),
    ]
    for sname, df in new_sheets:
        if sname in wb.sheetnames:
            del wb[sname]
        ws = wb.create_sheet(title=sname[:31])
        cols = list(df.columns)
        ws.append(cols)
        for row_vals in df.itertuples(index=False, name=None):
            ws.append(list(row_vals))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(df) + 1}"
        for c_idx, c_name in enumerate(cols, start=1):
            c = ws.cell(row=1, column=c_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            max_len = max([len(str(c_name))] + [len(str(v)) for v in df.iloc[:150, c_idx - 1]])
            ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 12), 34)
        for r_idx in range(2, len(df) + 2):
            for c_idx in range(1, len(cols) + 1):
                c = ws.cell(row=r_idx, column=c_idx)
                c.font = body_font
                if r_idx % 2 == 0:
                    c.fill = zebra_fill

    wb.save(xlsx_path)
    print(f"[Excel 更新] 已追加 4 张专题表至 {len(wb.sheetnames)} 工作表 -> {xlsx_path}")


def main() -> None:
    df_funnel, df_dur_bias, df_ope, df_orient = compute_all_tables()
    append_sheets_to_excel(df_funnel, df_dur_bias, df_ope, df_orient)


if __name__ == "__main__":
    main()
