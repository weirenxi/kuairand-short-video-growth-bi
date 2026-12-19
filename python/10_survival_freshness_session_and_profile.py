# -*- coding: utf-8 -*-
"""播放留存、新鲜度衰减、连续观看疲劳、八信号矩阵与 28 表 Excel 封包。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = BASE_DIR / "data" / "raw"
PROC_DIR = BASE_DIR / "data" / "processed"


def compute_all_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, np.ndarray, pd.DataFrame]:
    """读取真实流水日志与用户/视频特征表，生成生存半衰期、刷屏疲劳与多信号关注漏斗三张核心表。"""
    use_cols = [
        "user_id", "video_id", "date", "time_ms",
        "is_click", "long_view", "is_like", "is_comment",
        "is_forward", "is_follow", "is_profile_enter",
        "is_hate", "play_time_ms", "duration_ms", "tab",
    ]
    df_pre = pd.read_csv(RAW_DIR / "log_standard_4_08_to_4_21_pure.csv", usecols=use_cols)
    df_std = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)
    vb = pd.read_csv(RAW_DIR / "video_features_basic_pure.csv", usecols=["video_id", "upload_dt", "music_type"])
    uf = pd.read_csv(RAW_DIR / "user_features_pure.csv", usecols=["user_id", "register_days_range", "is_live_streamer"])

    vb["up_dt"] = pd.to_datetime(vb["upload_dt"], errors="coerce")
    std_all = pd.concat([df_pre, df_std], ignore_index=True)

    # 1. 播放时长生存留存曲线（Tab=1 且 duration_ms > 0）与视频内容新鲜度半衰期
    std1_v = df_std[(df_std["tab"] == 1) & (df_std["duration_ms"] > 0)].copy()
    rnd1_v = df_rnd[(df_rnd["tab"] == 1) & (df_rnd["duration_ms"] > 0)].copy()
    std_sec = np.clip(std1_v["play_time_ms"].to_numpy(), 0, 300_000) / 1000.0
    rnd_sec = np.clip(rnd1_v["play_time_ms"].to_numpy(), 0, 300_000) / 1000.0
    std_rat = np.clip(std1_v["play_time_ms"].to_numpy(), 0, 300_000) / std1_v["duration_ms"].to_numpy()
    rnd_rat = np.clip(rnd1_v["play_time_ms"].to_numpy(), 0, 300_000) / rnd1_v["duration_ms"].to_numpy()

    rows_surv: list[dict] = []
    sec_thresholds = [
        (1, ">=1秒留存", 1.0),
        (2, ">=2秒留存", 2.0),  # 越过 2 秒快速滑走阈值
        (3, ">=3秒留存", 3.0),
        (4, ">=5秒留存", 5.0),
        (5, ">=10秒留存", 10.0),
        (6, ">=15秒留存", 15.0),
        (7, ">=30秒留存", 30.0),
        (8, ">=60秒留存", 60.0),
    ]
    for ord_i, lbl, cut_s in sec_thresholds:
        rows_surv.append(
            {
                "section_type": "1_观看留存生存曲线",
                "group_order": ord_i,
                "group_label": lbl,
                "std_rate_pct": round(float((std_sec >= cut_s).mean() * 100.0), 2),  # 常规流到达该秒数占比
                "rand_rate_pct": round(float((rnd_sec >= cut_s).mean() * 100.0), 2),  # 随机流到达该秒数占比
                "std_share_pct": round(float((std_rat >= 1.0).mean() * 100.0), 2),
                "rand_share_pct": round(float((rnd_rat >= 1.0).mean() * 100.0), 2),
                "sample_cnt": int(len(std1_v) + len(rnd1_v)),  # 合计有效验证样本条数
            }
        )

    # 内容新鲜度半衰期（全周期常规 Tab=1 与实验期纯随机 Tab=1 按发布后间隔天数分层）
    age_bins = [-999, 0, 3, 7, 14, 21, 99999]
    age_labels = ["01_<=0天", "02_1-3天", "03_4-7天", "04_8-14天", "05_15-21天", "06_22天+"]
    s_age = std_all[std_all["tab"] == 1][["video_id", "date", "long_view", "is_click"]].merge(vb[["video_id", "up_dt"]], on="video_id", how="left")
    s_age["age_d"] = (pd.to_datetime(s_age["date"].astype(str), format="%Y%m%d") - s_age["up_dt"]).dt.days
    s_age["age_bin"] = pd.cut(s_age["age_d"], bins=age_bins, labels=age_labels)
    r_age = df_rnd[df_rnd["tab"] == 1][["video_id", "date", "long_view", "is_click"]].merge(vb[["video_id", "up_dt"]], on="video_id", how="left")
    r_age["age_d"] = (pd.to_datetime(r_age["date"].astype(str), format="%Y%m%d") - r_age["up_dt"]).dt.days
    r_age["age_bin"] = pd.cut(r_age["age_d"], bins=age_bins, labels=age_labels)

    s_ag = s_age.groupby("age_bin", observed=False).agg(n=("long_view", "size"), lv=("long_view", lambda s: s.mean() * 100.0))
    s_ag["share"] = s_ag["n"] / max(s_ag["n"].sum(), 1) * 100.0
    r_ag = r_age.groupby("age_bin", observed=False).agg(n=("long_view", "size"), lv=("long_view", lambda s: s.mean() * 100.0))
    r_ag["share"] = r_ag["n"] / max(r_ag["n"].sum(), 1) * 100.0
    for idx_a, albl in enumerate(age_labels, start=1):
        sr = s_ag.loc[albl]
        rr = r_ag.loc[albl]
        rows_surv.append(
            {
                "section_type": "2_视频内容半衰期",
                "group_order": idx_a,
                "group_label": albl.split("_", 1)[1],
                "std_rate_pct": round(float(sr["lv"]) if pd.notna(sr["lv"]) else 0.0, 2),
                "rand_rate_pct": round(float(rr["lv"]) if pd.notna(rr["lv"]) else 0.0, 2),
                "std_share_pct": round(float(sr["share"]), 2),  # 常规流对该龄段倾注曝光占比
                "rand_share_pct": round(float(rr["share"]), 2),  # 随机流作为参考的分布占比
                "sample_cnt": int(sr["n"] + rr["n"]),
            }
        )
    df_surv = pd.DataFrame(rows_surv)
    df_surv.to_csv(PROC_DIR / "bi_watch_survival_freshness.csv", index=False, encoding="utf-8-sig")

    # 2. 单次刷屏位置疲劳（按 30 分钟无操作切分独立会话）+ 用户账龄生命周期演化
    comb = pd.concat([df_std.assign(is_rand=0), df_rnd.assign(is_rand=1)], ignore_index=True)
    comb = comb.sort_values(["user_id", "time_ms"]).reset_index(drop=True)
    dt_prev = comb.groupby("user_id")["time_ms"].diff()
    comb["new_sess"] = (dt_prev.isna() | (dt_prev > 1800_000)).astype(int)
    comb["sess_id"] = comb.groupby("user_id")["new_sess"].cumsum()
    comb["pos"] = comb.groupby(["user_id", "sess_id"]).cumcount() + 1
    comb["pos_bin"] = pd.cut(comb["pos"], bins=[0, 1, 2, 4, 8, 15, 99999], labels=["第1条", "第2条", "第3-4条", "第5-8条", "第9-15条", "第16+条"])

    rows_fat: list[dict] = []
    pos_df = comb[comb["is_rand"] == 0].groupby("pos_bin", observed=False).agg(
        exposures=("is_click", "size"),  # 位置样本量
        ctr_pct=("is_click", lambda s: s.mean() * 100.0),
        long_view_pct=("long_view", lambda s: s.mean() * 100.0),
        secondary_metric=("is_hate", lambda s: s.mean() * 10000.0),
    ).reset_index()
    for p_idx, r in pos_df.iterrows():
        rows_fat.append(
            {
                "section_type": "1_单次刷屏位置疲劳",
                "group_order": int(p_idx) + 1,
                "group_label": str(r["pos_bin"]),
                "exposures": int(r["exposures"]),
                "ctr_pct": round(float(r["ctr_pct"]), 2),
                "long_view_pct": round(float(r["long_view_pct"]), 2),
                "secondary_metric": round(float(r["secondary_metric"]), 2),
            }
        )

    tenure_order = ["8-14", "15-30", "31-60", "61-90", "91-180", "181-365", "366-730", "730+"]
    t_m = df_std[df_std["tab"] == 1].merge(uf[["user_id", "register_days_range"]], on="user_id", how="left")
    t_agg = t_m.groupby("register_days_range", as_index=False).agg(
        exposures=("is_click", "size"),
        ctr_pct=("is_click", lambda s: s.mean() * 100.0),
        long_view_pct=("long_view", lambda s: s.mean() * 100.0),
        secondary_metric=("is_follow", lambda s: s.mean() * 100.0),
    )
    t_agg["_ord"] = t_agg["register_days_range"].map({k: i for i, k in enumerate(tenure_order, start=1)}).fillna(99)
    t_agg = t_agg.sort_values("_ord").reset_index(drop=True)
    for _, r in t_agg.iterrows():
        if int(r["exposures"]) < 100:  # 过滤极小样本波动分箱（8-14天仅11条）避免失真
            continue
        rows_fat.append(
            {
                "section_type": "2_用户账龄生命周期",
                "group_order": len([x for x in rows_fat if x["section_type"] == "2_用户账龄生命周期"]) + 1,
                "group_label": f"{r['register_days_range']}天",
                "exposures": int(r["exposures"]),
                "ctr_pct": round(float(r["ctr_pct"]), 2),
                "long_view_pct": round(float(r["long_view_pct"]), 2),
                "secondary_metric": round(float(r["secondary_metric"]), 3),
            }
        )
    df_fat = pd.DataFrame(rows_fat)
    df_fat.to_csv(PROC_DIR / "bi_session_fatigue_tenure.csv", index=False, encoding="utf-8-sig")

    # 3. 八信号相关系数矩阵 + 进主页关注转换倍数与主播属性差异
    sig_cols = ["is_click", "long_view", "is_like", "is_comment", "is_forward", "is_follow", "is_profile_enter", "is_hate"]
    sig_cn = ["点击播放", "长播完播", "点赞视频", "发表评论", "转发分享", "关注作者", "进入主页", "点不喜欢"]
    corr_mat = std_all[sig_cols].corr().to_numpy(dtype=np.float64)

    rows_mt: list[dict] = []
    seq_i = 1
    for i, r_cn in enumerate(sig_cn):
        for j, c_cn in enumerate(sig_cn):
            if j <= i:  # 仅保留上三角非冗余两两组合
                continue
            rows_mt.append(
                {
                    "section_type": "1_八信号相关性矩阵",
                    "item_order": seq_i,
                    "row_label": r_cn,
                    "col_label": c_cn,
                    "metric_primary": round(float(corr_mat[i, j]), 4),
                    "metric_secondary": round(abs(float(corr_mat[i, j])), 4),
                    "sample_cnt": int(len(std_all)),  # 计算样本总规模
                }
            )
            seq_i += 1

    # 进作者主页对新增关注的放大效应（双流独立检验）
    prof_rows: list[dict] = []
    p_seq = 1
    for st_name, sub in [("1_常规流全部", std_all), ("2_纯随机流", df_rnd)]:
        for pe_flag, pe_cn in [(0, "未进作者主页"), (1, "进入作者主页")]:
            part = sub[sub["is_profile_enter"] == pe_flag]
            row_dict = {
                "section_type": "2_进主页关注漏斗与音频",
                "item_order": p_seq,
                "row_label": st_name.split("_", 1)[1],
                "col_label": pe_cn,
                "metric_primary": round(float(part["is_follow"].mean() * 100.0), 4),
                "metric_secondary": round(float(part["long_view"].mean() * 100.0), 2),
                "sample_cnt": int(len(part)),  # 分组样本数
            }
            rows_mt.append(row_dict)
            prof_rows.append(row_dict)
            p_seq += 1

    # 补充主播属性差异对比
    live_df = df_std[df_std["tab"] == 1].merge(uf[["user_id", "is_live_streamer"]], on="user_id", how="left")
    for lv_val, lv_cn in [(1, "平台开播主播"), (-124, "普通纯观众")]:
        part = live_df[live_df["is_live_streamer"] == lv_val]
        rows_mt.append(  # 写入主播属性对照条目
            {
                "section_type": "2_进主页关注漏斗与音频",
                "item_order": p_seq,
                "row_label": "主播受众属性",
                "col_label": lv_cn,
                "metric_primary": round(float(part["is_click"].mean() * 100.0), 2),
                "metric_secondary": round(float(part["long_view"].mean() * 100.0), 2),
                "sample_cnt": int(len(part)),  # 分组样本数
            }
        )
        p_seq += 1

    df_mt = pd.DataFrame(rows_mt)
    df_mt.to_csv(PROC_DIR / "bi_multitask_corr_profile.csv", index=False, encoding="utf-8-sig")

    return df_surv, df_fat, df_mt, corr_mat, pd.DataFrame(prof_rows)


def append_sheets_to_excel(df_surv: pd.DataFrame, df_fat: pd.DataFrame, df_mt: pd.DataFrame) -> None:
    """将第 10 步产出的 3 张生态扩展表写入 Excel 汇总包（累计 28 个工作表）。"""
    xlsx_path = PROC_DIR / "kuairand_bi_reporting_pack.xlsx"
    wb = openpyxl.load_workbook(xlsx_path)
    header_fill = PatternFill(start_color="4A3B7C", end_color="4A3B7C", fill_type="solid")
    zebra_fill = PatternFill(start_color="F7F5FA", end_color="F7F5FA", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="1B1629")

    for sname, df in [
        ("bi_watch_survival_freshness", df_surv),
        ("bi_session_fatigue_tenure", df_fat),
        ("bi_multitask_corr_profile", df_mt),
    ]:
        if sname in wb.sheetnames:  # 幂等清理旧同名工作表避免重名后缀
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
    print(f"[Excel 更新] 已追加 3 张生态扩展表至 {len(wb.sheetnames)} 工作表 -> {xlsx_path}")


def main() -> None:
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    df_surv, df_fat, df_mt, corr_mat, prof_df = compute_all_tables()
    append_sheets_to_excel(df_surv, df_fat, df_mt)


if __name__ == "__main__":
    main()
