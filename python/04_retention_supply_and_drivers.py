# -*- coding: utf-8 -*-
"""双维负反馈、跨期深度留存、创作者基尼与多因素回归。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm


# 一、全局路径与映射字典配置
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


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


DURATION_ORDER = [
    "1_极短视频(<=10s)",
    "2_短视频(10-20s)",
    "3_中短视频(20-35s)",
    "4_黄金叙事(35-60s)",
    "5_中长视频(60-120s)",
    "6_长视频(>120s)",
    "0_图文或未知时长",
]

DURATION_SHORT = {
    "1_极短视频(<=10s)": "10秒内",
    "2_短视频(10-20s)": "10-20秒",
    "3_中短视频(20-35s)": "20-35秒",
    "4_黄金叙事(35-60s)": "35-60秒",
    "5_中长视频(60-120s)": "60-120秒",
    "6_长视频(>120s)": "2分钟以上",
    "0_图文或未知时长": "图文/未知",
}


def calc_gini(values: np.ndarray) -> float:
    """按标准排序法计算基尼系数（0 表示完全平均，越接近 1 表示越高度集中在少数头部）。"""
    arr = np.sort(np.asarray(values, dtype=float))
    arr = arr[arr >= 0]
    n = len(arr)  # 获取总样本个体数
    if n == 0 or arr.sum() == 0:  # 若为空或总和为零直接返回 0
        return 0.0  # 避免除零错误
    index = np.arange(1, n + 1)
    return float((np.sum((2 * index - n - 1) * arr)) / (n * np.sum(arr)))


def load_source_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """加载三期观看记录及清洗后的用户、视频基础档案表。"""
    use_cols = [
        "user_id", "video_id", "date", "hourmin", "is_click",
        "is_hate", "long_view", "play_time_ms", "is_rand", "tab",
    ]
    df_pre = pd.read_csv(RAW_DIR / "log_standard_4_08_to_4_21_pure.csv", usecols=use_cols)
    df_exp = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)

    # 载入用户档案表并转换分层标签
    df_user = pd.read_csv(
        RAW_DIR / "user_features_pure.csv",
        usecols=[
            "user_id", "user_active_degree", "is_video_author",
            "follow_user_num", "fans_user_num", "register_days",
        ],
    )
    df_user["user_active_degree"] = df_user["user_active_degree"].fillna("UNKNOWN").astype(str).str.strip()
    df_user["active_tier_cn"] = df_user["user_active_degree"].map(ACTIVE_TIER_MAP).fillna("6_未知活跃度")

    # 载入视频基础档案并构建时长分桶（不得读取未来统计表，防止信息泄漏）
    df_video = pd.read_csv(
        RAW_DIR / "video_features_basic_pure.csv",
        usecols=["video_id", "author_id", "video_type", "upload_type", "video_duration", "tag"],
    )
    df_video["video_type"] = df_video["video_type"].fillna("UNKNOWN").astype(str).str.strip()
    df_video["video_duration_s"] = (df_video["video_duration"].fillna(0) / 1000.0).round(2)

    dur = df_video["video_duration"].fillna(-1)  # 用 -1 标识缺失时长的图文或异常条
    dur_conds = [dur <= 0, dur <= 10000, dur <= 20000, dur <= 35000, dur <= 60000, dur <= 120000]
    dur_labels = [
        "0_图文或未知时长", "1_极短视频(<=10s)", "2_短视频(10-20s)",
        "3_中短视频(20-35s)", "4_黄金叙事(35-60s)", "5_中长视频(60-120s)",
    ]
    df_video["duration_bucket"] = np.select(dur_conds, dur_labels, default="6_长视频(>120s)")

    return df_pre, df_exp, df_rnd, df_user, df_video


def analyze_negative_feedback(
    df_pre: pd.DataFrame, df_exp: pd.DataFrame, df_rnd: pd.DataFrame, df_video: pd.DataFrame
) -> pd.DataFrame:
    """拆解隐性 2 秒速划率与显性点不喜欢率（按时长档位与普通/广告分类对照）。"""
    df_all = pd.concat([df_pre, df_exp, df_rnd], ignore_index=True)
    df_all["is_fast_skip"] = (df_all["play_time_ms"] < 2000).astype(int)  # 不足 2 秒即划走视为隐性负反馈
    df_v = df_all.merge(df_video[["video_id", "duration_bucket", "video_type"]], on="video_id", how="left")
    df_v["stream_name"] = np.where(df_v["is_rand"] == 0, "常规推荐流", "纯随机展示流")

    # 按时长档位统计双维负反馈
    by_dur = (
        df_v.groupby(["duration_bucket", "stream_name", "is_rand"], as_index=False)
        .agg(
            exposures=("user_id", "size"),
            fast_skip_pct=("is_fast_skip", lambda s: round(s.mean() * 100.0, 2)),
            hate_per_10k=("is_hate", lambda s: round(s.mean() * 10000.0, 2)),
            long_view_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
        )
    )
    by_dur["dim_group"] = "时长档位"
    by_dur["dim_value"] = by_dur["duration_bucket"].map(DURATION_SHORT)
    by_dur["sort_key"] = by_dur["duration_bucket"].map({k: i for i, k in enumerate(DURATION_ORDER)})

    # 按普通内容对比商业广告统计双维负反馈
    by_type = (
        df_v[df_v["video_type"].isin(["NORMAL", "AD"])]
        .groupby(["video_type", "stream_name", "is_rand"], as_index=False)
        .agg(
            exposures=("user_id", "size"),
            fast_skip_pct=("is_fast_skip", lambda s: round(s.mean() * 100.0, 2)),
            hate_per_10k=("is_hate", lambda s: round(s.mean() * 10000.0, 2)),
            long_view_pct=("long_view", lambda s: round(s.mean() * 100.0, 2)),
        )
    )
    by_type["dim_group"] = "内容类型"
    by_type["dim_value"] = np.where(by_type["video_type"] == "NORMAL", "普通内容", "商业广告")
    by_type["sort_key"] = np.where(by_type["video_type"] == "NORMAL", 10, 11)

    keep_cols = [
        "dim_group", "dim_value", "stream_name", "is_rand",
        "exposures", "fast_skip_pct", "hate_per_10k", "long_view_pct", "sort_key",
    ]
    df_out = pd.concat([by_dur[keep_cols], by_type[keep_cols]], ignore_index=True)
    df_out = df_out.sort_values(["sort_key", "is_rand"]).drop(columns=["sort_key"]).reset_index(drop=True)
    df_out.to_csv(PROCESSED_DIR / "bi_negative_feedback_diag.csv", index=False, encoding="utf-8-sig")
    print(f"[负反馈诊断] 已导出 {len(df_out)} 条双维负反馈拆解记录")
    return df_out


def analyze_user_retention(
    df_pre: pd.DataFrame, df_exp: pd.DataFrame, df_rnd: pd.DataFrame, df_user: pd.DataFrame
) -> pd.DataFrame:
    """核算前期(04-09~21)向实验期常规推荐(04-22~05-08)的跨期自然回访率与后期观看时长粘性。"""
    # 统计实验期常规流(log_standard_exp)的自然回访活跃天次与观看分钟数（剥离强制全覆盖的随机样本）
    exp_std_agg = (
        df_exp.groupby("user_id", as_index=False)
        .agg(
            exp_std_exposures=("video_id", "size"),
            exp_std_days=("date", "nunique"),
            exp_std_mins=("play_time_ms", lambda s: s.clip(0, 300000).sum() / 60000.0),
            exp_std_lv_rate=("long_view", "mean"),
        )
    )
    exp_std_agg["is_std_retained"] = 1

    pre_user_agg = (
        df_pre.groupby("user_id", as_index=False)
        .agg(
            pre_exposures=("video_id", "size"),
            pre_lv_rate=("long_view", "mean"),
            pre_play_mins=("play_time_ms", lambda s: s.clip(0, 300000).sum() / 60000.0),
        )
    )
    pre_m = (
        pre_user_agg.merge(df_user[["user_id", "active_tier_cn"]], on="user_id", how="left")
        .merge(exp_std_agg, on="user_id", how="left")
    )
    pre_m["is_std_retained"] = pre_m["is_std_retained"].fillna(0).astype(int)
    pre_m["exp_std_mins"] = pre_m["exp_std_mins"].fillna(0.0)
    pre_m["exp_std_exposures"] = pre_m["exp_std_exposures"].fillna(0.0)
    pre_m["exp_std_days"] = pre_m["exp_std_days"].fillna(0.0)
    pre_m["depth_tier"] = np.select(
        [pre_m["pre_lv_rate"] < 0.25, pre_m["pre_lv_rate"] < 0.40],
        ["3_低长播浅度(<25%)", "2_中等长播(25%-40%)"],
        default="1_高长播深度(>=40%)",
    )

    # 一、按活跃等级汇总后期自然常规流留存与观看粘性
    ret_active = (
        pre_m.groupby("active_tier_cn", as_index=False)
        .agg(
            pre_users=("user_id", "count"),
            retained_users=("is_std_retained", "sum"),
            retention_pct=("is_std_retained", lambda s: round(s.mean() * 100.0, 2)),
            avg_exp_std_days=("exp_std_days", lambda s: round(s.mean(), 2)),
            avg_exp_std_mins=("exp_std_mins", lambda s: round(s.mean(), 2)),
            avg_pre_lv_pct=("pre_lv_rate", lambda s: round(s.mean() * 100.0, 2)),
            avg_pre_mins=("pre_play_mins", lambda s: round(s.mean(), 2)),
        )
    )
    ret_active["group_type"] = "用户活跃度分层"
    ret_active = ret_active.rename(columns={"active_tier_cn": "group_name"})

    # 二、按首期观看长播深度汇总后期自然常规流留存与观看分钟数
    ret_depth = (
        pre_m.groupby("depth_tier", as_index=False)
        .agg(
            pre_users=("user_id", "count"),
            retained_users=("is_std_retained", "sum"),
            retention_pct=("is_std_retained", lambda s: round(s.mean() * 100.0, 2)),
            avg_exp_std_days=("exp_std_days", lambda s: round(s.mean(), 2)),
            avg_exp_std_mins=("exp_std_mins", lambda s: round(s.mean(), 2)),
            avg_pre_lv_pct=("pre_lv_rate", lambda s: round(s.mean() * 100.0, 2)),
            avg_pre_mins=("pre_play_mins", lambda s: round(s.mean(), 2)),
        )
    )
    ret_depth["group_type"] = "首期长播深度分层"
    ret_depth = ret_depth.rename(columns={"depth_tier": "group_name"})

    df_ret = pd.concat([ret_active, ret_depth], ignore_index=True)
    df_ret.to_csv(PROCESSED_DIR / "bi_user_retention.csv", index=False, encoding="utf-8-sig")
    print("[跨期留存] 已完成不同活跃人群与长播深度用户的自然回访与后续观看时长核算")
    return df_ret


def analyze_creator_supply(
    df_exp: pd.DataFrame, df_rnd: pd.DataFrame, df_video: pd.DataFrame
) -> tuple[pd.DataFrame, float, float]:
    """按作者聚合流量集中度，对比常规推荐与随机展示下的基尼系数及四层创作者结构。"""
    exp_t1 = df_exp[df_exp["tab"] == 1]
    rnd_t1 = df_rnd[df_rnd["tab"] == 1]  # 随机对照流也限定在主推荐页(tab=1)

    v_std = exp_t1.groupby("video_id", as_index=False).agg(std_exp=("user_id", "size"))
    v_rnd = rnd_t1.groupby("video_id", as_index=False).agg(
        rand_exp=("user_id", "size"),
        rand_lv_sum=("long_view", "sum"),
        rand_hate_sum=("is_hate", "sum"),
    )
    v_full = df_video[["video_id", "author_id"]].merge(v_std, on="video_id", how="left").merge(
        v_rnd, on="video_id", how="left"
    ).fillna(0)

    # 按创作者汇总视频数量、常规曝光和随机表现
    author_df = (
        v_full.groupby("author_id", as_index=False)
        .agg(
            video_cnt=("video_id", "nunique"),
            std_exposures=("std_exp", "sum"),
            rand_exposures=("rand_exp", "sum"),
            rand_lv_sum=("rand_lv_sum", "sum"),
            rand_hate_sum=("rand_hate_sum", "sum"),
        )
        .sort_values(["std_exposures", "author_id"], ascending=[False, True])
        .reset_index(drop=True)
    )
    std_gini = calc_gini(author_df["std_exposures"].values)
    rand_gini = calc_gini(author_df["rand_exposures"].values)

    author_df["author_rank"] = np.arange(1, len(author_df) + 1)
    author_df["author_tier"] = np.select(
        [
            author_df["author_rank"] <= 50,
            author_df["author_rank"] <= 200,
            author_df["author_rank"] <= 1000,
        ],
        ["1_Top 50 头部作者", "2_Top 51-200 腰部作者", "3_Top 201-1000 成长作者"],
        default="4_1000名以后长尾作者",
    )

    tier_summary = (
        author_df.groupby("author_tier", as_index=False)
        .agg(
            author_cnt=("author_id", "nunique"),
            video_cnt=("video_cnt", "sum"),
            std_exposures=("std_exposures", "sum"),
            rand_exposures=("rand_exposures", "sum"),
            rand_lv_sum=("rand_lv_sum", "sum"),
            rand_hate_sum=("rand_hate_sum", "sum"),
        )
        .sort_values("author_tier")
        .reset_index(drop=True)
    )
    tier_summary["std_share_pct"] = (tier_summary["std_exposures"] * 100.0 / tier_summary["std_exposures"].sum()).round(2)  # 计算各梯队在常规流占比(%)
    tier_summary["rand_share_pct"] = (tier_summary["rand_exposures"] * 100.0 / tier_summary["rand_exposures"].sum()).round(2)  # 计算各梯队在随机流占比(%)
    tier_summary["unbiased_lv_pct"] = (tier_summary["rand_lv_sum"] * 100.0 / tier_summary["rand_exposures"].clip(lower=1)).round(2)
    tier_summary["unbiased_hate_per_10k"] = (tier_summary["rand_hate_sum"] * 10000.0 / tier_summary["rand_exposures"].clip(lower=1)).round(2)  # 换算每万次反感次数
    tier_summary["std_gini"] = round(std_gini, 4)
    tier_summary["rand_gini"] = round(rand_gini, 4)  # 记录随机对照作者基尼系数
    tier_summary.to_csv(PROCESSED_DIR / "bi_creator_supply_tiers.csv", index=False, encoding="utf-8-sig")
    print(f"[创作者生态] 常规流作者流量基尼系数 = {std_gini:.4f}（对比随机流 {rand_gini:.4f}）")
    return tier_summary, std_gini, rand_gini


def analyze_long_view_drivers(
    df_rnd: pd.DataFrame, df_user: pd.DataFrame, df_video: pd.DataFrame
) -> pd.DataFrame:
    """在主推荐页纯随机无偏曝光下，拟合多因素逻辑回归拆解长播完播率的独立影响因子。"""
    rnd_t1 = df_rnd[df_rnd["tab"] == 1].copy()
    sample_n = min(120000, len(rnd_t1))  # 固定随机种子抽取 12 万条实现稳定快速回归
    df_s = rnd_t1.sample(n=sample_n, random_state=42).copy()

    df_s = df_s.merge(
        df_user[["user_id", "user_active_degree", "is_video_author", "register_days", "follow_user_num"]],
        on="user_id",
        how="left",
    ).merge(  # 拼接视频静态属性（不含未来统计指标）
        df_video[["video_id", "duration_bucket", "video_type"]],
        on="video_id",
        how="left",
    )

    # 构造清晰的二元及连续自变量（以“20-35秒常规短视频”作为基准参照组）
    X = pd.DataFrame(index=df_s.index)
    X["dur_le10s"] = (df_s["duration_bucket"] == "1_极短视频(<=10s)").astype(float)
    X["dur_10_20s"] = (df_s["duration_bucket"] == "2_短视频(10-20s)").astype(float)
    X["dur_35_60s"] = (df_s["duration_bucket"] == "4_黄金叙事(35-60s)").astype(float)
    X["dur_60_120s"] = (df_s["duration_bucket"] == "5_中长视频(60-120s)").astype(float)
    X["dur_gt120s"] = (df_s["duration_bucket"] == "6_长视频(>120s)").astype(float)
    X["dur_unknown"] = (df_s["duration_bucket"] == "0_图文或未知时长").astype(float)
    X["is_ad"] = (df_s["video_type"] == "AD").astype(float)
    X["is_evening_peak"] = df_s["hourmin"].between(1900, 2259).astype(float)
    X["is_full_active"] = (df_s["user_active_degree"] == "full_active").astype(float)
    X["is_author"] = df_s["is_video_author"].fillna(0).astype(float)
    X["log_reg_days"] = np.log1p(df_s["register_days"].fillna(0).clip(lower=0))

    X_const = sm.add_constant(X, has_constant="add")
    y = df_s["long_view"].astype(float)
    model = sm.Logit(y, X_const).fit(disp=False)

    label_cn = {
        "dur_le10s": "极短视频 (10秒内 对比 20-35秒)",
        "dur_10_20s": "较短视频 (10-20秒 对比 20-35秒)",
        "dur_35_60s": "叙事短视频 (35-60秒 对比 20-35秒)",
        "dur_60_120s": "中长视频 (60-120秒 对比 20-35秒)",
        "dur_gt120s": "超长视频 (2分钟以上 对比 20-35秒)",
        "dur_unknown": "图文或无时长内容 (对比 20-35秒)",
        "is_ad": "商业广告视频 (对比 普通内容)",
        "is_evening_peak": "晚间 19-22 点高峰时段观看",
        "is_full_active": "全勤高粘性用户 (对比 其他用户)",
        "is_author": "用户本人也是创作者",
        "log_reg_days": "账号注册时长 (对数尺度)",
    }

    conf = model.conf_int()  # 提取系数 95% 置信区间上下限
    rows = []
    for col in X.columns:
        coef = float(model.params[col])
        or_val = float(np.exp(coef))  # 换算为优势比（大于 1 表示促进长播，小于 1 抑制）
        ci_low = float(np.exp(conf.loc[col, 0]))  # 优势比 95% 区间下限
        ci_high = float(np.exp(conf.loc[col, 1]))  # 优势比 95% 区间上限
        p_val = float(model.pvalues[col])
        direction = "正向促进" if (or_val > 1.0 and p_val < 0.05) else ("负向抑制" if (or_val < 1.0 and p_val < 0.05) else "影响不显著")
        rows.append({
            "factor_code": col,
            "factor_cn": label_cn[col],
            "coef": round(coef, 4),
            "odds_ratio": round(or_val, 3),
            "or_ci_low": round(ci_low, 3),  # 置信区间下限
            "or_ci_high": round(ci_high, 3),  # 置信区间上限
            "p_value": float(p_val),
            "direction": direction,
        })

    df_drivers = pd.DataFrame(rows).sort_values("odds_ratio", ascending=True).reset_index(drop=True)
    df_drivers.to_csv(PROCESSED_DIR / "bi_long_view_drivers.csv", index=False, encoding="utf-8-sig")
    print(f"[回归归因] 已完成多因素逻辑回归（抽样 {sample_n:,} 条，伪决定系数={model.prsquared:.4f}）")
    return df_drivers


def main() -> None:
    df_pre, df_exp, df_rnd, df_user, df_video = load_source_tables()
    df_neg = analyze_negative_feedback(df_pre, df_exp, df_rnd, df_video)
    df_ret = analyze_user_retention(df_pre, df_exp, df_rnd, df_user)
    df_creator, std_gini, rand_gini = analyze_creator_supply(df_exp, df_rnd, df_video)
    df_drivers = analyze_long_view_drivers(df_rnd, df_user, df_video)


if __name__ == "__main__":
    main()
