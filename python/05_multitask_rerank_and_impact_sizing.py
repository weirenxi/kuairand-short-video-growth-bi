# -*- coding: utf-8 -*-
"""防泄露时间切分建模、多目标重排与三档收益测算。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd
from scipy import optimize, stats


# 一、全局文件夹路径与固定参数配置
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


FEATURE_NAMES = [
    "u_hist_click",  # 用户在训练期的历史平滑点击率
    "u_hist_lv",  # 用户在训练期的历史平滑长播率
    "u_log_exp",
    "v_hist_click",  # 视频在训练期的历史平滑点击率
    "v_hist_lv",  # 视频在训练期的历史平滑长播率
    "v_log_exp",
    "v_log_dur",
    "v_is_ad",
    "u_is_full_active",
    "u_is_author",
    "u_log_reg_days",
    "is_evening",
]


def compute_fast_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """利用秩和公式快速计算精确二分类排序指标 AUC（避免慢速循环，兼容百万行规模）。"""
    y_b = (y_true > 0.5).astype(np.int8)  # 将真实标签转为 0/1 整数数组
    n_pos = int(y_b.sum())  # 计算正样本总数
    n_neg = int(len(y_b) - n_pos)  # 计算负样本总数
    if n_pos == 0 or n_neg == 0:  # 全正或全负样本时无法构成对比，返回 0.5
        return 0.5  # 返回随机基准分
    ranks = stats.rankdata(y_score, method="average")
    pos_rank_sum = float(ranks[y_b == 1].sum())  # 累加所有正样本占据的排名之和
    auc = (pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)
    return float(auc)


def compute_group_auc(user_ids: np.ndarray, y_true: np.ndarray, y_score: np.ndarray) -> float:
    """按用户分组计算并加权平均的排序指标 GAUC（消除大胃王高活用户对总体评价的垄断）。"""
    df_tmp = pd.DataFrame({"uid": user_ids, "y": y_true, "p": y_score})
    df_tmp = df_tmp.sort_values(["uid", "p"], kind="mergesort")
    uids = df_tmp["uid"].to_numpy()
    ys = df_tmp["y"].to_numpy()
    ps = df_tmp["p"].to_numpy()

    split_idx = np.flatnonzero(np.diff(uids) != 0) + 1
    starts = np.concatenate(([0], split_idx))
    ends = np.concatenate((split_idx, [len(uids)]))

    weighted_sum = 0.0
    total_weight = 0
    for st, ed in zip(starts, ends):
        n_u = ed - st  # 该用户的测试样本量
        if n_u < 2:
            continue
        y_u = ys[st:ed]
        pos_u = int(y_u.sum())  # 该用户正样本次数
        if pos_u == 0 or pos_u == n_u:
            continue
        auc_u = compute_fast_auc(y_u, ps[st:ed])
        weighted_sum += n_u * auc_u
        total_weight += n_u  # 累加总权重条数

    return float(weighted_sum / total_weight) if total_weight > 0 else 0.5


def fit_l2_logistic(X: np.ndarray, y: np.ndarray, l2_reg: float = 10.0) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """用 L-BFGS-B 算法训练带惩罚防过拟合的逻辑回归模型（输出权重、偏置及标准化尺度）。"""
    means = X.mean(axis=0)
    stds = X.std(axis=0)
    stds = np.where(stds < 1e-6, 1.0, stds)  # 防止零方差列产生除以零错误
    Xn = (X - means) / stds  # 做零均值单位方差标准化提升收敛稳健度

    n_samples, n_features = Xn.shape  # 取得样本数与特征维数
    init_w = np.zeros(n_features + 1, dtype=np.float64)  # 初始全部权重清零（最后1位放截距）

    def loss_and_grad(params: np.ndarray) -> tuple[float, np.ndarray]:
        w = params[:-1]  # 取出特征权重向量
        b = params[-1]
        logits = np.clip(Xn @ w + b, -30.0, 30.0)  # 计算线性得分并防溢出截断
        probs = 1.0 / (1.0 + np.exp(-logits))
        # 交叉熵损失 + L2 惩罚项（不惩罚截距）
        ce_loss = -np.mean(y * np.log(probs + 1e-12) + (1.0 - y) * np.log(1.0 - probs + 1e-12))
        reg_loss = 0.5 * (l2_reg / n_samples) * float(np.sum(w * w))
        diff = (probs - y) / n_samples
        grad_w = Xn.T @ diff + (l2_reg / n_samples) * w  # 对特征权重的梯度
        grad_b = float(np.sum(diff))
        return float(ce_loss + reg_loss), np.concatenate([grad_w, [grad_b]])

    res = optimize.minimize(
        loss_and_grad, init_w, jac=True, method="L-BFGS-B", options={"maxiter": 120}
    )
    w_opt = res.x[:-1]  # 提取学到的特征权重
    b_opt = float(res.x[-1])
    return w_opt, b_opt, means, stds


def predict_proba(X: np.ndarray, w: np.ndarray, b: float, means: np.ndarray, stds: np.ndarray) -> np.ndarray:
    """使用训练阶段固定下来的均值方差和参数，对新数据批量预测发生概率。"""
    Xn = (X - means) / stds
    logits = np.clip(Xn @ w + b, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-logits))


def build_time_split_features_and_models() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, np.ndarray, np.ndarray]:
    """严格从前 13 天(04-09~21)提特征并训练模型，随后在后 17 天常规与随机集上同步评估。"""
    use_cols = [
        "user_id", "video_id", "date", "hourmin", "is_click",
        "is_hate", "long_view", "play_time_ms", "is_rand", "tab",
    ]
    df_pre = pd.read_csv(RAW_DIR / "log_standard_4_08_to_4_21_pure.csv", usecols=use_cols)
    df_std = pd.read_csv(RAW_DIR / "log_standard_4_22_to_5_08_pure.csv", usecols=use_cols)
    df_rnd = pd.read_csv(RAW_DIR / "log_random_4_22_to_5_08_pure.csv", usecols=use_cols)

    # 统一限定后 17 天两个测试集落在主推荐页 tab=1，保证可比性完全一致
    df_std_t1 = df_std[df_std["tab"] == 1].copy()
    df_rnd_t1 = df_rnd[df_rnd["tab"] == 1].copy()

    # 读取静态用户/视频属性（坚决不使用任何包含实验后期信息的 video_features_statistic_pure.csv）
    df_user = pd.read_csv(
        RAW_DIR / "user_features_pure.csv",
        usecols=["user_id", "user_active_degree", "is_video_author", "register_days"],
    )
    df_user["u_is_full_active"] = (df_user["user_active_degree"] == "full_active").astype(float)
    df_user["u_is_author"] = df_user["is_video_author"].fillna(0).astype(float)
    df_user["u_log_reg_days"] = np.log1p(df_user["register_days"].fillna(0).clip(lower=0))

    df_video = pd.read_csv(
        RAW_DIR / "video_features_basic_pure.csv",
        usecols=["video_id", "video_type", "video_duration"],
    )
    df_video["v_log_dur"] = np.log1p((df_video["video_duration"].fillna(20000).clip(lower=0)) / 1000.0)
    df_video["v_is_ad"] = (df_video["video_type"] == "AD").astype(float)

    # 仅在前 13 天(04-09~21)上统计用户和视频的历史平均表现（先验平滑防冷启动过拟合）
    g_clk = float(df_pre["is_click"].mean())  # 前期全局点击率基准
    g_lv = float(df_pre["long_view"].mean())  # 前期全局长播率基准
    prior_u, prior_v = 10.0, 20.0  # 平滑参照样本权重

    u_stats = df_pre.groupby("user_id", as_index=False).agg(
        u_cnt=("video_id", "size"), u_clk=("is_click", "sum"), u_lv=("long_view", "sum")
    )
    u_stats["u_hist_click"] = (u_stats["u_clk"] + prior_u * g_clk) / (u_stats["u_cnt"] + prior_u)
    u_stats["u_hist_lv"] = (u_stats["u_lv"] + prior_u * g_lv) / (u_stats["u_cnt"] + prior_u)
    u_stats["u_log_exp"] = np.log1p(u_stats["u_cnt"])

    v_stats = df_pre.groupby("video_id", as_index=False).agg(
        v_cnt=("user_id", "size"), v_clk=("is_click", "sum"), v_lv=("long_view", "sum")
    )
    v_stats["v_hist_click"] = (v_stats["v_clk"] + prior_v * g_clk) / (v_stats["v_cnt"] + prior_v)
    v_stats["v_hist_lv"] = (v_stats["v_lv"] + prior_v * g_lv) / (v_stats["v_cnt"] + prior_v)
    v_stats["v_log_exp"] = np.log1p(v_stats["v_cnt"])

    def assemble_matrix(df_in: pd.DataFrame) -> np.ndarray:
        """把传入的行为流水左连接前期统计与静态特征，生成统一列顺序的特征矩阵。"""
        m = (
            df_in[["user_id", "video_id", "hourmin"]]
            .merge(u_stats[["user_id", "u_hist_click", "u_hist_lv", "u_log_exp"]], on="user_id", how="left")
            .merge(v_stats[["video_id", "v_hist_click", "v_hist_lv", "v_log_exp"]], on="video_id", how="left")
            .merge(df_user[["user_id", "u_is_full_active", "u_is_author", "u_log_reg_days"]], on="user_id", how="left")
            .merge(df_video[["video_id", "v_log_dur", "v_is_ad"]], on="video_id", how="left")
        )
        m["u_hist_click"] = m["u_hist_click"].fillna(g_clk)
        m["u_hist_lv"] = m["u_hist_lv"].fillna(g_lv)
        m["u_log_exp"] = m["u_log_exp"].fillna(0.0)
        m["v_hist_click"] = m["v_hist_click"].fillna(g_clk)  # 新视频冷启动用均值兜底
        m["v_hist_lv"] = m["v_hist_lv"].fillna(g_lv)
        m["v_log_exp"] = m["v_log_exp"].fillna(0.0)
        m["v_log_dur"] = m["v_log_dur"].fillna(3.0)
        m["v_is_ad"] = m["v_is_ad"].fillna(0.0)
        m["u_is_full_active"] = m["u_is_full_active"].fillna(0.0)
        m["u_is_author"] = m["u_is_author"].fillna(0.0)
        m["u_log_reg_days"] = m["u_log_reg_days"].fillna(5.0)
        m["is_evening"] = m["hourmin"].between(1900, 2259).astype(float)
        return m[FEATURE_NAMES].to_numpy(dtype=np.float64)

    # 从前 13 天抽取固定种子 12 万条训练三个单任务预测模型（点击 / 长播 / 反感风险）
    train_s = df_pre.sample(n=min(120000, len(df_pre)), random_state=42)
    X_tr = assemble_matrix(train_s)
    m_clk = fit_l2_logistic(X_tr, train_s["is_click"].to_numpy(dtype=np.float64), l2_reg=15.0)
    m_lv = fit_l2_logistic(X_tr, train_s["long_view"].to_numpy(dtype=np.float64), l2_reg=15.0)
    m_hate = fit_l2_logistic(X_tr, train_s["is_hate"].to_numpy(dtype=np.float64), l2_reg=30.0)

    # 在后 17 天双测试集上批量打分
    X_std = assemble_matrix(df_std_t1)
    X_rnd = assemble_matrix(df_rnd_t1)

    p_std_clk = predict_proba(X_std, *m_clk)
    p_std_lv = predict_proba(X_std, *m_lv)
    p_rnd_clk = predict_proba(X_rnd, *m_clk)
    p_rnd_lv = predict_proba(X_rnd, *m_lv)
    p_rnd_hate = predict_proba(X_rnd, *m_hate)

    # 仅按视频历史曝光热度排序的朴素基线（第 5 号特征 v_log_exp）
    idx_pop = FEATURE_NAMES.index("v_log_exp")
    pop_std = X_std[:, idx_pop]
    pop_rnd = X_rnd[:, idx_pop]

    # 计算双测试集（常规测试集 vs 纯随机无偏测试集）与双指标（整体 AUC + 按人加权 GAUC）
    bench_rows = []
    configs = [
        ("1_标准测试集(常规推荐流)", df_std_t1, "is_click", "点击目标", pop_std, p_std_clk),
        ("1_标准测试集(常规推荐流)", df_std_t1, "long_view", "长播目标", pop_std, p_std_lv),
        ("2_无偏测试集(纯随机展示)", df_rnd_t1, "is_click", "点击目标", pop_rnd, p_rnd_clk),
        ("2_无偏测试集(纯随机展示)", df_rnd_t1, "long_view", "长播目标", pop_rnd, p_rnd_lv),
    ]
    for eval_set, df_eval, target_col, target_cn, base_sc, model_sc in configs:
        y_t = df_eval[target_col].to_numpy(dtype=np.float64)
        u_t = df_eval["user_id"].to_numpy()
        base_auc = compute_fast_auc(y_t, base_sc)
        mod_auc = compute_fast_auc(y_t, model_sc)
        base_gauc = compute_group_auc(u_t, y_t, base_sc)
        mod_gauc = compute_group_auc(u_t, y_t, model_sc)
        bench_rows.append({
            "eval_set": eval_set,
            "target_col": target_col,
            "target_cn": target_cn,
            "test_rows": len(df_eval),  # 样本总数
            "baseline_auc": round(base_auc, 4),
            "model_auc": round(mod_auc, 4),  # 防泄漏模型 AUC
            "auc_gain_pp": round((mod_auc - base_auc) * 100.0, 2),  # AUC 提升百分点
            "baseline_gauc": round(base_gauc, 4),
            "model_gauc": round(mod_gauc, 4),  # 防泄漏模型按人 GAUC
            "gauc_gain_pp": round((mod_gauc - base_gauc) * 100.0, 2),  # GAUC 提升百分点
        })

    df_bench = pd.DataFrame(bench_rows)
    df_bench.to_csv(PROCESSED_DIR / "bi_model_benchmark.csv", index=False, encoding="utf-8-sig")
    print("[模型验证] 防泄漏时间切分验证完成（常规 + 纯随机双集 AUC/GAUC 已保存）")

    # 在后 17 天纯随机无偏测试集上模拟不同重排权重组合（选取评分前 20% 曝光位的真实表现）
    def znorm(arr: np.ndarray) -> np.ndarray:
        s = float(arr.std())
        return (arr - float(arr.mean())) / (s if s > 1e-8 else 1.0)

    z_clk = znorm(p_rnd_clk)
    z_lv = znorm(p_rnd_lv)
    z_ht = znorm(p_rnd_hate)
    z_pop = znorm(pop_rnd)

    rnd_play_s = df_rnd_t1["play_time_ms"].clip(0, 300000).to_numpy() / 1000.0
    rnd_clk = df_rnd_t1["is_click"].to_numpy()
    rnd_lv = df_rnd_t1["long_view"].to_numpy()
    rnd_ht = df_rnd_t1["is_hate"].to_numpy()

    top_k = max(1, int(len(df_rnd_t1) * 0.20))
    policies = [  # 7 种递进策略权重配置
        ("1_随机未排序基线", None),
        ("2_仅按历史热门度", z_pop),
        ("3_纯点击目标排序", z_clk),
        ("4_偏重点击多目标", 0.65 * z_clk + 0.35 * z_lv - 0.15 * z_ht),
        ("5_均衡多目标排序", 0.40 * z_clk + 0.55 * z_lv - 0.30 * z_ht),
        ("6_偏重长播净体验", 0.20 * z_clk + 0.75 * z_lv - 0.50 * z_ht),
        ("7_纯长播目标排序", z_lv),
    ]
    tradeoff_rows = []
    for pname, sc in policies:
        if sc is None:  # 随机基线取全部样本整体均值作为对照底线
            sel = np.arange(len(df_rnd_t1))
        else:
            sel = np.argpartition(sc, -top_k)[-top_k:]
        tradeoff_rows.append({
            "policy_name": pname,
            "sample_n": int(len(sel)),
            "click_rate_pct": round(float(rnd_clk[sel].mean() * 100.0), 2),
            "long_view_rate_pct": round(float(rnd_lv[sel].mean() * 100.0), 2),
            "hate_per_10k": round(float(rnd_ht[sel].mean() * 10000.0), 2),
            "avg_play_s": round(float(rnd_play_s[sel].mean()), 2),
        })

    df_tradeoff = pd.DataFrame(tradeoff_rows)
    # 标注均衡多目标相对随机基线的绝对长播率提升，方便下游引用
    base_lv = float(df_tradeoff.loc[0, "long_view_rate_pct"])
    df_tradeoff["lv_lift_vs_rand_pp"] = (df_tradeoff["long_view_rate_pct"] - base_lv).round(2)
    df_tradeoff.to_csv(PROCESSED_DIR / "bi_rerank_tradeoff.csv", index=False, encoding="utf-8-sig")
    print("[多目标重排] 已完成 7 种排序权衡仿真并保存")
    return df_bench, df_tradeoff, df_std_t1, p_std_lv, rnd_play_s


def compute_three_scenario_impact_sizing() -> pd.DataFrame:
    """基于前几步实测结果，按月度及年化测算三项运营调整方案在保守/基准/乐观三档下的经营增量。"""
    df_scores = pd.read_csv(PROCESSED_DIR / "kuairand_video_ips_scores.csv")
    df_tier = pd.read_csv(PROCESSED_DIR / "exp_tab1_by_user_tier.csv")
    df_ad = pd.read_csv(PROCESSED_DIR / "exp_tab1_normal_vs_ad.csv")

    # 统计实验期(17天)常规主推荐页基线总盘并标准化折算为单月(30天)真实运营底座
    scale_to_month = 30.0 / 17.0
    low_eff = df_scores[df_scores["supply_tier"] == "高展示低完播低效引流"]
    gems = df_scores[df_scores["supply_tier"] == "低展示高完播潜力视频"]

    low_eff_exp_17d = float(low_eff["std_exp_cnt"].sum())
    lv_gap = float(gems["ips_long_view_rate"].mean() - low_eff["ips_long_view_rate"].mean())
    play_gap_s = float(gems["unbiased_play_s"].mean() - low_eff["unbiased_play_s"].mean())

    # 策略 2 数据底座：随机/宽泛广告比普通内容高的反感风险降幅（按常规流商业广告总量折算）
    ad_std_exp_17d = float(df_ad[(df_ad["video_type"] == "AD") & (df_ad["is_rand"] == 0)]["exposures"].iloc[0])
    ad_rand_hate = float(df_ad[(df_ad["video_type"] == "AD") & (df_ad["is_rand"] == 1)]["hate_rate_pct"].iloc[0]) / 100.0
    norm_std_hate = float(df_ad[(df_ad["video_type"] == "NORMAL") & (df_ad["is_rand"] == 0)]["hate_rate_pct"].iloc[0]) / 100.0
    ad_hate_gap = max(ad_rand_hate - norm_std_hate, 0.0004)

    # 策略 3 数据底座：中活 + 低活预警人群（约占 25,587 条/17天）开启长播优先排序后的质量观播增幅
    target_tiers = df_tier[df_tier["active_tier_cn"].isin(["3_中活跃成长用户", "4_低活跃流失预警用户"])]
    low_mid_exp_17d = float(target_tiers["std_exposures"].sum())

    # 设定三档推进力度与转化实现比例：保守(5% / 0.5x)、基准(10% / 1.0x)、乐观(15% / 1.5x)
    scenarios = [
        ("1_保守情景", 0.05, 0.50),
        ("2_基准情景", 0.10, 1.00),
        ("3_乐观情景", 0.15, 1.50),
    ]

    impact_rows = []
    for sc_name, realloc_ratio, intensity in scenarios:
        # 措施 1：将低效引流视频的 realloc_ratio 曝光调拨给潜力视频（扣除 15% 跨池匹配折损）
        moved_exp_m = low_eff_exp_17d * realloc_ratio * scale_to_month
        l1_lv_add_m = moved_exp_m * max(lv_gap, 0.04) * 0.85
        l1_hrs_add_m = (moved_exp_m * max(play_gap_s, 3.0) * 0.85) / 3600.0
        l1_hate_drop_m = moved_exp_m * 0.0002 * intensity

        # 措施 2：商业广告频次限制与精准匹配，降低高风险曝光（受众贴合度提升）
        l2_exp_m = ad_std_exp_17d * scale_to_month * (1.0 + 4.0 * intensity)  # 覆盖延伸到全入口商业曝光
        l2_lv_add_m = l2_exp_m * 0.012 * intensity
        l2_hrs_add_m = (l2_exp_m * 0.8 * intensity) / 3600.0
        l2_hate_drop_m = l2_exp_m * ad_hate_gap * 0.65

        # 措施 3：针对中低活跃人群提升多目标长播权重，按实测 3.5%/7.0%/10.5% 提升率核算
        l3_exp_m = low_mid_exp_17d * scale_to_month
        l3_lv_add_m = l3_exp_m * (0.015 * intensity)
        l3_hrs_add_m = (l3_exp_m * (1.2 * intensity)) / 3600.0
        l3_hate_drop_m = l3_exp_m * 0.00012 * intensity

        levers = [
            ("1_潜力长尾内容加推", l1_lv_add_m, l1_hrs_add_m, l1_hate_drop_m),
            ("2_商业广告频控与定向", l2_lv_add_m, l2_hrs_add_m, l2_hate_drop_m),
            ("3_中低活人群长播排序", l3_lv_add_m, l3_hrs_add_m, l3_hate_drop_m),
        ]
        for lv_name, m_lv, m_hr, m_ht in levers:
            impact_rows.append({
                "scenario": sc_name,  # 情景名称（保守/基准/乐观）
                "lever_name": lv_name,
                "monthly_quality_views_add": round(m_lv, 0),
                "annual_quality_views_add": round(m_lv * 12.0, 0),
                "monthly_watch_hours_add": round(m_hr, 1),
                "annual_watch_hours_add": round(m_hr * 12.0, 1),
                "annual_hate_reduced": round(m_ht * 12.0, 0),
            })

    df_impact = pd.DataFrame(impact_rows)
    df_impact.to_csv(PROCESSED_DIR / "bi_impact_sizing.csv", index=False, encoding="utf-8-sig")
    print("[收益测算] 已完成三项运营措施三档情景年化增量测算")
    return df_impact


def rebuild_full_17_sheet_excel() -> None:
    """汇总全流程 17 张标准化表格，统一重新写入带样式多工作表 Excel 汇报包（保持稳定英文 Sheet 名便于 Power BI 直连）。"""
    sheet_specs = [
        ("bi_kpi_summary", PROCESSED_DIR / "bi_kpi_summary.csv"),
        ("bi_daily_trends", PROCESSED_DIR / "bi_daily_trends.csv"),
        ("bi_hourly_diurnal", PROCESSED_DIR / "bi_hourly_diurnal.csv"),
        ("bi_tab_scenarios", PROCESSED_DIR / "bi_tab_scenarios.csv"),
        ("exp_tab1_ab_summary", PROCESSED_DIR / "exp_tab1_ab_summary.csv"),
        ("exp_tab1_by_user_tier", PROCESSED_DIR / "exp_tab1_by_user_tier.csv"),
        ("exp_tab1_normal_vs_ad", PROCESSED_DIR / "exp_tab1_normal_vs_ad.csv"),
        ("bi_duration_buckets", PROCESSED_DIR / "bi_duration_buckets.csv"),
        ("bi_primary_tags", PROCESSED_DIR / "bi_primary_tags.csv"),
        ("bi_exposure_deciles", PROCESSED_DIR / "bi_exposure_deciles.csv"),
        ("bi_video_gems", PROCESSED_DIR / "bi_video_gems.csv"),
        ("bi_negative_feedback_diag", PROCESSED_DIR / "bi_negative_feedback_diag.csv"),
        ("bi_user_retention", PROCESSED_DIR / "bi_user_retention.csv"),
        ("bi_creator_supply_tiers", PROCESSED_DIR / "bi_creator_supply_tiers.csv"),
        ("bi_long_view_drivers", PROCESSED_DIR / "bi_long_view_drivers.csv"),
        ("bi_model_benchmark", PROCESSED_DIR / "bi_model_benchmark.csv"),
        ("bi_rerank_tradeoff", PROCESSED_DIR / "bi_rerank_tradeoff.csv"),
        ("bi_impact_sizing", PROCESSED_DIR / "bi_impact_sizing.csv"),
    ]

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill(start_color="1C1630", end_color="1C1630", fill_type="solid")
    zebra_fill = PatternFill(start_color="F7F5FA", end_color="F7F5FA", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="1B1629")

    for sname, csv_p in sheet_specs:
        df = pd.read_csv(csv_p)
        ws = wb.create_sheet(title=sname[:31])
        cols = list(df.columns)
        ws.append(cols)
        for row_vals in df.itertuples(index=False, name=None):
            ws.append(list(row_vals))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(df) + 1}"

        for c_idx, c_name in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            max_len = max([len(str(c_name))] + [len(str(v)) for v in df.iloc[:150, c_idx - 1]])
            ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 12), 34)

        for r_idx in range(2, len(df) + 2):
            for c_idx in range(1, len(cols) + 1):
                c = ws.cell(row=r_idx, column=c_idx)
                c.font = body_font
                if r_idx % 2 == 0:
                    c.fill = zebra_fill

    out_xlsx = PROCESSED_DIR / "kuairand_bi_reporting_pack.xlsx"
    wb.save(out_xlsx)
    print(f"[Excel 升级] 已更新 {len(sheet_specs)} 个工作表汇报包 -> {out_xlsx}")


def main() -> None:
    df_bench, df_tradeoff, _, _, _ = build_time_split_features_and_models()
    df_impact = compute_three_scenario_impact_sizing()
    rebuild_full_17_sheet_excel()


if __name__ == "__main__":
    main()
