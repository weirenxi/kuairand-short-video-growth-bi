# -*- coding: utf-8 -*-
"""主推荐页分流检验与曝光倾向加权评分。"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.proportion import (
    proportion_confint,
    proportions_ztest,
)


# 一、全局路径与目录准备
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


# 活跃度分层与 SQL 第 3 步一致。
ACTIVE_TIER_MAP = {
    "full_active": "1_全勤高粘性用户",
    "high_active": "2_高活跃核心用户",
    "middle_active": "3_中活跃成长用户",
    "low_active": "4_低活跃流失预警用户",
    "single_low_active": "4_低活跃流失预警用户",
    "2_14_day_new": "5_新客与回流用户",
    "day_new": "5_新客与回流用户",
    "30day_retention": "5_新客与回流用户",
}


def load_aligned_exp_and_dims() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """加载实验期主推荐页(tab=1)双流日志、用户档案表与视频基础档案表。"""
    mysql_pwd = os.getenv("MYSQL_PASSWORD", "")

    if mysql_pwd:  # 若用户设置了数据库密码，优先从 MySQL 视图读取
        from sqlalchemy import URL, create_engine

        mysql_user = os.getenv("MYSQL_USER", "root")
        mysql_host = os.getenv("MYSQL_HOST", "localhost")
        mysql_port = os.getenv("MYSQL_PORT", "3306")
        # 逐项传入连接参数，避免密码中的特殊字符被当作地址分隔符。
        conn_url = URL.create(
            "mysql+pymysql", username=mysql_user, password=mysql_pwd,
            host=mysql_host, port=int(mysql_port), database="kuairand_short_video",
            query={"charset": "utf8mb4"},
        )
        engine = create_engine(conn_url)
        df_exp = pd.read_sql("select * from vw_exp_tab1_aligned;", engine)
        df_user = pd.read_sql("select * from vw_user_dim_cleaned;", engine)
        df_video = pd.read_sql("select * from vw_video_dim_cleaned;", engine)
        print(f"[数据源] 已从 MySQL 读取同入口实验记录 {len(df_exp):,} 条")
        return df_exp, df_user, df_video

    # 未配置密码时，按与 SQL 完全相同的口径直接读取 data/raw/ 下的原始 CSV（零配置复现）
    use_cols = [
        "user_id", "video_id", "date", "is_click", "is_like",
        "is_follow", "is_comment", "is_forward", "is_hate",
        "long_view", "play_time_ms", "duration_ms", "is_rand", "tab",
    ]
    df_std = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rand = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)  # 实验期随机对照日志
    df_std = df_std[df_std["tab"] == 1].copy()  # 只保留主推荐页 tab=1 的常规记录
    df_rand = df_rand[df_rand["tab"] == 1].copy()  # 只保留主推荐页 tab=1 的随机记录

    df_exp = pd.concat([df_std, df_rand], ignore_index=True)
    df_exp["policy_arm"] = np.where(
        df_exp["is_rand"] == 0, "Standard_推荐流(tab=1)", "Random_随机流(tab=1)"
    )
    df_exp["effective_play_s"] = (
        df_exp["play_time_ms"].clip(lower=0, upper=300000) / 1000.0
    ).round(3)
    df_exp["is_strong_engage"] = (
        (df_exp["is_like"] == 1)
        | (df_exp["is_follow"] == 1)
        | (df_exp["is_comment"] == 1)
        | (df_exp["is_forward"] == 1)
    ).astype(int)
    df_exp["is_quality_view"] = (
        (df_exp["long_view"] == 1) & (df_exp["is_hate"] == 0)
    ).astype(int)

    # 读取并清洗用户档案表（保留唯一一行一用户）
    df_user = pd.read_csv(
        RAW_DIR / "user_features_pure.csv",
        usecols=["user_id", "user_active_degree", "is_video_author", "fans_user_num", "register_days"],
    )
    df_user["user_active_degree"] = df_user["user_active_degree"].fillna("UNKNOWN").astype(str).str.strip()
    df_user["active_tier_cn"] = df_user["user_active_degree"].map(ACTIVE_TIER_MAP).fillna("6_未知活跃度")

    # 读取并清洗视频基础档案表（一个视频占一行，提取唯一主标签避免连表翻倍）
    df_video = pd.read_csv(
        RAW_DIR / "video_features_basic_pure.csv",
        usecols=["video_id", "author_id", "video_type", "upload_type", "video_duration", "tag"],
    )
    df_video["video_type"] = df_video["video_type"].fillna("UNKNOWN").astype(str).str.strip()
    df_video["upload_type"] = df_video["upload_type"].fillna("UNKNOWN").astype(str).str.strip()
    df_video["video_duration_s"] = (df_video["video_duration"].fillna(0) / 1000.0).round(2)
    tag_clean = df_video["tag"].fillna("").astype(str).str.strip()
    df_video["primary_tag"] = np.where(
        tag_clean == "", "unknown", tag_clean.str.split(",").str[0].str.strip()
    )

    print(f"[数据源] 已从原始 CSV 载入同入口实验记录 {len(df_exp):,} 条（常规={len(df_std):,} | 随机={len(df_rand):,}）")
    return df_exp, df_user, df_video


def run_ab_comparison_tests(df_exp: pd.DataFrame) -> pd.DataFrame:
    """对常规推荐流与随机展示流的核心指标做双样本对比显著性检验并算出置信区间。"""
    std = df_exp[df_exp["is_rand"] == 0]
    rnd = df_exp[df_exp["is_rand"] == 1]

    binary_metrics = [
        ("is_click", "点击播放率(%)"),
        ("long_view", "长播完播率(%)"),
        ("is_quality_view", "高质量观看率(%)"),
        ("is_strong_engage", "积极互动率(%)"),
        ("is_like", "点赞率(%)"),
        ("is_hate", "点不喜欢比例(%)"),
    ]

    rows = []
    n_std, n_rnd = len(std), len(rnd)

    for col, label in binary_metrics:  # 逐项做双样本比例 Z 检验
        c_std = int(std[col].sum())
        c_rnd = int(rnd[col].sum())
        p_std = c_std / n_std
        p_rnd = c_rnd / n_rnd
        ci_std = proportion_confint(c_std, n_std, alpha=0.05, method="wilson")  # 计算常规流 95% 置信区间
        ci_rnd = proportion_confint(c_rnd, n_rnd, alpha=0.05, method="wilson")  # 计算随机流 95% 置信区间
        z_stat, p_val = proportions_ztest([c_std, c_rnd], [n_std, n_rnd])
        diff_pp = (p_std - p_rnd) * 100.0  # 两者相差几个百分点
        rel_lift = ((p_std - p_rnd) / max(p_rnd, 1e-9)) * 100.0
        rows.append({
            "metric_code": col,
            "metric_cn": label,
            "std_n": n_std,  # 常规流样本量
            "std_value": round(p_std * 100.0, 4),
            "std_ci_low": round(ci_std[0] * 100.0, 4),  # 常规流 95% 区间下限
            "std_ci_high": round(ci_std[1] * 100.0, 4),  # 常规流 95% 区间上限
            "rand_n": n_rnd,  # 随机流样本量
            "rand_value": round(p_rnd * 100.0, 4),  # 随机流基准数值
            "rand_ci_low": round(ci_rnd[0] * 100.0, 4),  # 随机流 95% 区间下限
            "rand_ci_high": round(ci_rnd[1] * 100.0, 4),  # 随机流 95% 区间上限
            "abs_diff": round(diff_pp, 4),
            "rel_lift_pct": round(rel_lift, 2),
            "test_stat": round(float(z_stat), 4),
            "p_value": float(p_val),
            "is_significant_99": bool(p_val < 0.01),  # 是否达到 99% 置信水平显著
        })

    # 对连续数值指标“平均有效观看秒数”做不等方差 Welch t 检验
    m_std = float(std["effective_play_s"].mean())
    m_rnd = float(rnd["effective_play_s"].mean())
    se_std = float(std["effective_play_s"].std(ddof=1)) / np.sqrt(n_std)
    se_rnd = float(rnd["effective_play_s"].std(ddof=1)) / np.sqrt(n_rnd)
    t_stat, p_val_t = stats.ttest_ind(
        std["effective_play_s"], rnd["effective_play_s"], equal_var=False
    )
    rows.append({
        "metric_code": "effective_play_s",
        "metric_cn": "平均有效观看时长(秒)",
        "std_n": n_std,  # 常规流样本量
        "std_value": round(m_std, 3),
        "std_ci_low": round(m_std - 1.96 * se_std, 3),  # 常规流 95% 区间下限
        "std_ci_high": round(m_std + 1.96 * se_std, 3),  # 常规流 95% 区间上限
        "rand_n": n_rnd,  # 随机流样本量
        "rand_value": round(m_rnd, 3),
        "rand_ci_low": round(m_rnd - 1.96 * se_rnd, 3),  # 随机流 95% 区间下限
        "rand_ci_high": round(m_rnd + 1.96 * se_rnd, 3),  # 随机流 95% 区间上限
        "abs_diff": round(m_std - m_rnd, 3),
        "rel_lift_pct": round((m_std - m_rnd) / m_rnd * 100.0, 2),
        "test_stat": round(float(t_stat), 4),
        "p_value": float(p_val_t),
        "is_significant_99": bool(p_val_t < 0.01),
    })

    df_out = pd.DataFrame(rows)
    df_out.to_csv(PROCESSED_DIR / "exp_tab1_ab_summary.csv", index=False, encoding="utf-8-sig")
    return df_out


def run_subgroup_comparisons(
    df_exp: pd.DataFrame, df_user: pd.DataFrame, df_video: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """按不同活跃用户人群，以及普通内容对比广告内容，分别拆解推荐流相对随机流的增益变化。"""
    # 一、关联用户活跃分层，拆解不同粘性人群对常规推荐的反应差异
    df_u = df_exp.merge(df_user[["user_id", "active_tier_cn"]], on="user_id", how="left")
    tier_agg = (
        df_u.groupby(["active_tier_cn", "is_rand"], as_index=False)
        .agg(
            exposures=("user_id", "size"),
            click_rate_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            long_view_rate_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            hate_rate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
            avg_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
    )
    std_tier = tier_agg[tier_agg["is_rand"] == 0].rename(
        columns={
            "exposures": "std_exposures",
            "click_rate_pct": "std_click_pct",
            "long_view_rate_pct": "std_lv_pct",
            "hate_rate_pct": "std_hate_pct",
            "avg_play_s": "std_play_s",
        }
    ).drop(columns=["is_rand"])
    rnd_tier = tier_agg[tier_agg["is_rand"] == 1].rename(  # 把随机流基准字段加上前缀
        columns={
            "exposures": "rand_exposures",
            "click_rate_pct": "rand_click_pct",
            "long_view_rate_pct": "rand_lv_pct",
            "hate_rate_pct": "rand_hate_pct",
            "avg_play_s": "rand_play_s",
        }
    ).drop(columns=["is_rand"])
    df_tier_wide = std_tier.merge(rnd_tier, on="active_tier_cn", how="inner")
    df_tier_wide["lv_gain_pp"] = (df_tier_wide["std_lv_pct"] - df_tier_wide["rand_lv_pct"]).round(2)
    df_tier_wide["lv_lift_ratio"] = (df_tier_wide["std_lv_pct"] / df_tier_wide["rand_lv_pct"].clip(lower=0.01)).round(2)
    df_tier_wide = df_tier_wide.sort_values("active_tier_cn").reset_index(drop=True)
    df_tier_wide.to_csv(PROCESSED_DIR / "exp_tab1_by_user_tier.csv", index=False, encoding="utf-8-sig")

    # 二、关联视频类型（NORMAL 普通内容 vs AD 商业广告），对比用户反感度与完播差距
    df_v = df_exp.merge(df_video[["video_id", "video_type"]], on="video_id", how="left")
    df_ad = (
        df_v.groupby(["video_type", "policy_arm", "is_rand"], as_index=False)
        .agg(
            exposures=("video_id", "size"),
            unique_videos=("video_id", "nunique"),  # 覆盖不同视频条数
            click_rate_pct=("is_click", lambda s: round(s.mean() * 100.0, 2)),
            long_view_rate_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
            hate_rate_pct=("is_hate", lambda s: round(s.mean() * 100.0, 4)),
            avg_play_s=("effective_play_s", lambda s: round(s.mean(), 2)),
        )
        .sort_values(["video_type", "is_rand"])
        .reset_index(drop=True)
    )
    df_ad.to_csv(PROCESSED_DIR / "exp_tab1_normal_vs_ad.csv", index=False, encoding="utf-8-sig")
    return df_tier_wide, df_ad


def compute_debiased_video_scores(df_exp: pd.DataFrame, df_video: pd.DataFrame) -> pd.DataFrame:
    """对全部 7,583 个视频计算展示机会纠偏得分与多目标综合排名，筛出低展示高完播潜力内容。"""
    std_exp = df_exp[df_exp["is_rand"] == 0]
    rnd_exp = df_exp[df_exp["is_rand"] == 1]  # 提取随机无偏对照日志

    # 计算随机测试下的全站平均水平，用于对展示次数较少视频做平滑修正，避免偶然偏高或偏低
    prior_weight = 10.0
    global_rand_click = float(rnd_exp["is_click"].mean())
    global_rand_lv = float(rnd_exp["long_view"].mean())
    global_rand_eng = float(rnd_exp["is_strong_engage"].mean())
    global_rand_hate = float(rnd_exp["is_hate"].mean())
    global_rand_play_s = float(rnd_exp["effective_play_s"].mean())

    # 汇总每个视频在常规流中获得的展示次数
    std_v = (
        std_exp.groupby("video_id", as_index=False)
        .agg(std_exp_cnt=("user_id", "size"))
    )

    # 汇总每个视频在纯随机流下的展示次数及真实反馈次数
    rnd_v = (
        rnd_exp.groupby("video_id", as_index=False)
        .agg(
            rand_exp_cnt=("user_id", "size"),
            rand_click_sum=("is_click", "sum"),
            rand_lv_sum=("long_view", "sum"),
            rand_eng_sum=("is_strong_engage", "sum"),
            rand_hate_sum=("is_hate", "sum"),
            rand_play_sum=("effective_play_s", "sum"),
        )
    )

    # 以全部 7,583 个候选池视频为主干左连接，确保一条不漏
    v_scores = df_video[["video_id"]].merge(std_v, on="video_id", how="left").merge(rnd_v, on="video_id", how="left")
    fill_zero_cols = [
        "std_exp_cnt", "rand_exp_cnt", "rand_click_sum",
        "rand_lv_sum", "rand_eng_sum", "rand_hate_sum", "rand_play_sum",
    ]
    v_scores[fill_zero_cols] = v_scores[fill_zero_cols].fillna(0)
    v_scores["std_exp_cnt"] = v_scores["std_exp_cnt"].astype(int)
    v_scores["rand_exp_cnt"] = v_scores["rand_exp_cnt"].astype(int)

    # 1. 计算常规推荐系统给予该视频的偏向权重（常规展示占比的平滑估计）
    v_scores["propensity_score"] = (
        (v_scores["std_exp_cnt"] + 1.0)
        / (v_scores["std_exp_cnt"] + v_scores["rand_exp_cnt"] + 2.0)
    ).clip(0.001, 0.999).round(6)

    # 2. 基于纯随机展示结果做平滑纠偏，算出去掉系统偏心后的真实点击、长播、互动、反感率及秒数
    denom = v_scores["rand_exp_cnt"] + prior_weight  # 平滑分母 = 真实随机次数 + 10 次参照
    rand_click_smooth = (v_scores["rand_click_sum"] + prior_weight * global_rand_click) / denom
    ips_lv_smooth = (v_scores["rand_lv_sum"] + prior_weight * global_rand_lv) / denom
    rand_eng_smooth = (v_scores["rand_eng_sum"] + prior_weight * global_rand_eng) / denom
    unbiased_hate_smooth = (v_scores["rand_hate_sum"] + prior_weight * global_rand_hate) / denom
    unbiased_play_smooth = (v_scores["rand_play_sum"] + prior_weight * global_rand_play_s) / denom

    v_scores["ips_long_view_rate"] = ips_lv_smooth.round(4)
    v_scores["unbiased_play_s"] = unbiased_play_smooth.round(2)
    v_scores["unbiased_hate_rate"] = unbiased_hate_smooth.round(4)

    # 3. 计算兼顾“点击意愿(25%) + 长播耐看(55%) + 社交转发点赞(20%) - 踩负反馈惩罚(3倍权重)”的多目标得分(0~100)
    utility_raw = 100.0 * (
        0.25 * rand_click_smooth
        + 0.55 * ips_lv_smooth
        + 0.20 * rand_eng_smooth
        - 3.00 * unbiased_hate_smooth
    )
    v_scores["multi_obj_utility_score"] = utility_raw.clip(lower=0.0).round(4)

    # 4. 按常规展示中位数与纠偏真实长播中位数做四象限分层，精准贴上运营扶植标签
    reliable_mask = v_scores["rand_exp_cnt"] >= 30  # 至少在随机测试中展示 30 次才参与可靠排名
    std_med = float(v_scores["std_exp_cnt"].median())
    lv_med = float(v_scores.loc[reliable_mask, "ips_long_view_rate"].median())  # 可靠样本真实长播中位数

    conditions = [
        ~reliable_mask,
        (v_scores["std_exp_cnt"] <= std_med)
        & (v_scores["ips_long_view_rate"] >= lv_med)
        & (v_scores["unbiased_hate_rate"] <= 0.005),
        (v_scores["std_exp_cnt"] > std_med)
        & (v_scores["ips_long_view_rate"] >= lv_med),
        (v_scores["std_exp_cnt"] > std_med)
        & (v_scores["ips_long_view_rate"] < lv_med),
    ]
    choices = [
        "样本不足待观察",
        "低展示高完播潜力视频",
        "高展示高完播核心优质",
        "高展示低完播低效引流",
    ]
    v_scores["supply_tier"] = np.select(conditions, choices, default="低展示低完播待优化")

    # 按 sql/01_ddl.sql 表 8 精确列名顺序排列并导出 CSV
    final_cols = [
        "video_id", "std_exp_cnt", "rand_exp_cnt", "propensity_score",
        "ips_long_view_rate", "unbiased_play_s", "unbiased_hate_rate",
        "multi_obj_utility_score", "supply_tier",
    ]
    df_final = v_scores[final_cols].sort_values(  # 按综合效用得分从高到低输出，方便运营优先查看
        ["multi_obj_utility_score", "ips_long_view_rate"], ascending=[False, False]
    ).reset_index(drop=True)
    df_final.to_csv(PROCESSED_DIR / "kuairand_video_ips_scores.csv", index=False, encoding="utf-8-sig")
    print(f"[打分完成] 已写入 {len(df_final):,} 条视频纠偏评分结果 -> kuairand_video_ips_scores.csv")
    return df_final


def main() -> None:
    """主入口：完成同入口对比检验、人群/广告拆解以及全量视频纠偏分层。"""
    df_exp, df_user, df_video = load_aligned_exp_and_dims()
    df_ab = run_ab_comparison_tests(df_exp)
    df_tier, df_ad = run_subgroup_comparisons(df_exp, df_user, df_video)
    df_scores = compute_debiased_video_scores(df_exp, df_video)

    print("\n" + "=" * 84)
    print("同入口(tab=1) 常规推荐流 vs 纯随机展示流 核心对比结果：")
    print(df_ab[["metric_cn", "std_value", "rand_value", "abs_diff", "rel_lift_pct", "p_value"]].to_string(index=False))
    print("\n用户活跃分层差异（长播率提升百分点）：")
    print(df_tier[["active_tier_cn", "std_exposures", "std_lv_pct", "rand_lv_pct", "lv_gain_pp"]].to_string(index=False))
    print("\n普通内容 vs 广告视频反感率与长播对比：")
    print(df_ad[["video_type", "policy_arm", "exposures", "long_view_rate_pct", "hate_rate_pct", "avg_play_s"]].to_string(index=False))
    print("\n全部 7,583 个视频扶植分层数量分布：")
    print(df_scores["supply_tier"].value_counts().to_string())
    print("=" * 84)


if __name__ == "__main__":
    main()
