# -*- coding: utf-8 -*-
"""题材多样性熵值留存、评论区停留深度与投稿折损。"""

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


def _calc_user_entropy(df_sub: pd.DataFrame) -> pd.DataFrame:
    """按用户计算主标签浏览香农信息熵（bit）及累计去重标签种类数。"""
    cnt = df_sub.groupby(["user_id", "primary_tag"]).size().reset_index(name="c")
    tot = cnt.groupby("user_id")["c"].transform("sum")
    prob = cnt["c"] / tot
    cnt["h"] = -prob * np.log2(prob)
    return cnt.groupby("user_id").agg(exp_n=("c", "sum"), n_tags=("primary_tag", "nunique"), entropy=("h", "sum"))


def compute_all_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """从原始 CSV 读取主推荐页双流与前期常规流，输出信息茧房、评论区深度及投稿流失三张 BI 表。"""
    use_cols = [
        "user_id", "video_id", "is_click", "long_view", "is_like",
        "is_follow", "is_hate", "play_time_ms", "comment_stay_time", "tab",
    ]
    df_pre = pd.read_csv(RAW_DIR / "log_standard_4_08_to_4_21_pure.csv", usecols=["user_id", "video_id", "play_time_ms", "long_view"])
    df_std = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)
    vbasic = pd.read_csv(RAW_DIR / "video_features_basic_pure.csv", usecols=["video_id", "tag", "upload_type"])
    vbasic["primary_tag"] = vbasic["tag"].fillna("-1").astype(str).str.split(",").str[0]  # 只取首个主标签防止一对多翻倍

    std1 = df_std[df_std["tab"] == 1].merge(vbasic[["video_id", "primary_tag", "upload_type"]], on="video_id", how="left")
    rnd1 = df_rnd[df_rnd["tab"] == 1].merge(vbasic[["video_id", "primary_tag", "upload_type"]], on="video_id", how="left")
    pre_m = df_pre.merge(vbasic[["video_id", "primary_tag"]], on="video_id", how="left")

    # 1. 计算同时在实验期常规流与随机流曝光>=10次的用户的标签熵值（量化信息茧房收窄程度）
    e_std = _calc_user_entropy(std1)
    e_rnd = _calc_user_entropy(rnd1)
    both_u = e_std[e_std["exp_n"] >= 10].merge(
        e_rnd[e_rnd["exp_n"] >= 10], left_index=True, right_index=True,
        suffixes=("_std", "_rnd"), how="inner"
    )

    rows_div: list[dict] = [
        {
            "section": "1_信息茧房熵值",
            "group_label": "常规推荐流(tab=1)",
            "stream_or_tier": "人均标签种类/香农熵",
            "sample_cnt": int(len(both_u)),
            "share_or_tags": round(float(both_u["n_tags_std"].mean()), 2),
            "metric_primary": round(float(both_u["entropy_std"].mean()), 3),
            "metric_secondary": round(float(std1["primary_tag"].value_counts(normalize=True).head(5).sum() * 100.0), 2),
            "hate_per_10k": round(float(std1["is_hate"].mean() * 10000.0), 2),
        },
        {
            "section": "1_信息茧房熵值",
            "group_label": "纯随机对照流(tab=1)",
            "stream_or_tier": "人均标签种类/香农熵",
            "sample_cnt": int(len(both_u)),
            "share_or_tags": round(float(both_u["n_tags_rnd"].mean()), 2),
            "metric_primary": round(float(both_u["entropy_rnd"].mean()), 3),
            "metric_secondary": round(float(rnd1["primary_tag"].value_counts(normalize=True).head(5).sum() * 100.0), 2),
            "hate_per_10k": round(float(rnd1["is_hate"].mean() * 10000.0), 2),
        },
    ]

    # 2. 破圈新标签表现：判定实验期刷到的主标签是否在前期（04-09至04-21）出现过
    pre_pairs = set(zip(pre_m["user_id"], pre_m["primary_tag"]))
    for sname, df_t in [("常规推荐流(tab=1)", std1), ("纯随机对照流(tab=1)", rnd1)]:
        seen_flag = [1 if pair in pre_pairs else 0 for pair in zip(df_t["user_id"], df_t["primary_tag"])]
        tmp = df_t.assign(is_seen=seen_flag)
        for flag, lbl in [(1, "熟悉主标签(前期曾看)"), (0, "破圈新标签(前期未见)")]:
            sub = tmp[tmp["is_seen"] == flag]
            rows_div.append(
                {
                    "section": "2_破圈新标签表现",
                    "group_label": sname,
                    "stream_or_tier": lbl,
                    "sample_cnt": int(len(sub)),
                    "share_or_tags": round(float(len(sub) / len(tmp) * 100.0), 2),
                    "metric_primary": round(float(sub["long_view"].mean() * 100.0), 2),
                    "metric_secondary": round(float(sub["is_click"].mean() * 100.0), 2),
                    "hate_per_10k": round(float(sub["is_hate"].mean() * 10000.0), 2),
                }
            )

    # 3. 多样性留存回报：前期标签覆盖宽度三分位 vs 后期常规推荐流人均观看总分钟数
    pre_u = pre_m.groupby("user_id").agg(pre_n=("video_id", "size"), pre_tags=("primary_tag", "nunique"))
    std1["eff_s"] = std1["play_time_ms"].clip(0, 300000) / 1000.0
    exp_u = std1.groupby("user_id").agg(exp_min=("eff_s", lambda x: x.sum() / 60.0), exp_lvr=("long_view", "mean"))
    merged_u = pre_u[pre_u["pre_n"] >= 10].join(exp_u, how="inner")
    merged_u["div_bin"] = pd.qcut(merged_u["pre_tags"], q=3, labels=["1_窄兴趣(低多样性)", "2_均衡兴趣(中多样性)", "3_宽兴趣(高多样性)"])
    for tier_name, grp in merged_u.groupby("div_bin", observed=False):
        rows_div.append(
            {
                "section": "3_多样性留存回报",
                "group_label": "前期覆盖标签三分位",
                "stream_or_tier": str(tier_name),
                "sample_cnt": int(len(grp)),
                "share_or_tags": round(float(grp["pre_tags"].mean()), 2),
                "metric_primary": round(float(grp["exp_min"].mean()), 2),
                "metric_secondary": round(float(grp["exp_lvr"].mean() * 100.0), 2),
                "hate_per_10k": 0.0,
            }
        )
    df_bubble = pd.DataFrame(rows_div)
    df_bubble.to_csv(PROC_DIR / "bi_filter_bubble_diversity.csv", index=False, encoding="utf-8-sig")

    # 4. 评论区停留深度四阶层与社交互动转化（主推荐页常规流）
    std1["cmt_tier"] = np.where(
        std1["comment_stay_time"] <= 0, "1_未看评论区(0秒)",
        np.where(std1["comment_stay_time"] < 5000, "2_浅扫评论区(1-5秒)",
        np.where(std1["comment_stay_time"] < 20000, "3_细读评论区(5-20秒)", "4_深逛评论区(>=20秒)")),
    )
    cmt_rows = []
    for t_ord, t_lbl in enumerate(
        ["1_未看评论区(0秒)", "2_浅扫评论区(1-5秒)", "3_细读评论区(5-20秒)", "4_深逛评论区(>=20秒)"], start=1
    ):
        g = std1[std1["cmt_tier"] == t_lbl]
        cmt_rows.append(
            {
                "tier_order": t_ord,
                "stay_tier": t_lbl.split("_", 1)[1],
                "exposures": int(len(g)),
                "share_pct": round(float(len(g) / len(std1) * 100.0), 3),
                "lvr_pct": round(float(g["long_view"].mean() * 100.0), 2),
                "like_pct": round(float(g["is_like"].mean() * 100.0), 2),
                "follow_pct": round(float(g["is_follow"].mean() * 100.0), 3),
                "hate_per_10k": round(float(g["is_hate"].mean() * 10000.0), 2),
            }
        )
    df_cmt = pd.DataFrame(cmt_rows)
    df_cmt.to_csv(PROC_DIR / "bi_comment_stay_depth.csv", index=False, encoding="utf-8-sig")

    # 5. 投稿类型无偏长播与浅点折损分析（主推荐页纯随机对照流 Top 6 万次规模来源）
    top_uts = rnd1["upload_type"].fillna("UNKNOWN").value_counts().head(6).index.tolist()
    ut_rows = []
    for r_ord, ut in enumerate(top_uts, start=1):
        g = rnd1[rnd1["upload_type"].fillna("UNKNOWN") == ut]
        clicks = int(g["is_click"].sum())
        cb_cnt = int(((g["is_click"] == 1) & (g["long_view"] == 0)).sum())
        ut_rows.append(
            {
                "rank_order": r_ord,
                "upload_type": str(ut),
                "rand_exposures": int(len(g)),
                "rand_ctr_pct": round(float(g["is_click"].mean() * 100.0), 2),
                "rand_lvr_pct": round(float(g["long_view"].mean() * 100.0), 2),
                "click_dropoff_pct": round(float(cb_cnt / max(clicks, 1) * 100.0), 2),
            }
        )
    df_upload = pd.DataFrame(ut_rows)
    df_upload.to_csv(PROC_DIR / "bi_upload_type_clickbait.csv", index=False, encoding="utf-8-sig")

    print(
        f"[终阶生态诊断] 熵值 常规={both_u['entropy_std'].mean():.3f}bit vs 随机={both_u['entropy_rnd'].mean():.3f}bit | "
        f"宽兴趣留存={df_bubble.iloc[-1]['metric_primary']:.2f}min vs 窄兴趣={df_bubble.iloc[-3]['metric_primary']:.2f}min | "
        f"深逛评论关注={df_cmt.iloc[-1]['follow_pct']:.3f}% (反感={df_cmt.iloc[-1]['hate_per_10k']:.2f})"
    )
    return df_bubble, df_cmt, df_upload


def append_sheets_to_excel(
    df_bubble: pd.DataFrame,
    df_cmt: pd.DataFrame,
    df_upload: pd.DataFrame,
) -> None:
    """将新增的 3 张内容生态表写入总 Excel 汇报包（升级至 25 工作表）。"""
    xlsx_path = PROC_DIR / "kuairand_bi_reporting_pack.xlsx"
    wb = openpyxl.load_workbook(xlsx_path)
    header_fill = PatternFill(start_color="1C1630", end_color="1C1630", fill_type="solid")
    zebra_fill = PatternFill(start_color="F7F5FA", end_color="F7F5FA", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="1B1629")

    for sname, df in [
        ("bi_filter_bubble_diversity", df_bubble),
        ("bi_comment_stay_depth", df_cmt),
        ("bi_upload_type_clickbait", df_upload),
    ]:
        if sname in wb.sheetnames:  # 保障重复运行安全覆盖旧表
            del wb[sname]  # 清理旧同名分页避免后缀序号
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
            ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 12), 34)  # 锁定安全展示列宽
        for r_idx in range(2, len(df) + 2):
            for c_idx in range(1, len(cols) + 1):
                c = ws.cell(row=r_idx, column=c_idx)
                c.font = body_font
                if r_idx % 2 == 0:
                    c.fill = zebra_fill

    wb.save(xlsx_path)
    print(f"[Excel 更新] 已追加 3 张生态表至 {len(wb.sheetnames)} 工作表 -> {xlsx_path}")


def main() -> None:
    df_bubble, df_cmt, df_upload = compute_all_tables()
    append_sheets_to_excel(df_bubble, df_cmt, df_upload)


if __name__ == "__main__":
    main()
