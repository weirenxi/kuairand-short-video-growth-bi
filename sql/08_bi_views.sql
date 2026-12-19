/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、BI 视图 1：全站与分期核心指标汇总卡片视图 */
create or replace view vw_bi_kpi_summary as
select
    log_period,
    stream_code,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as unique_users,  -- 去重用户数
    count(distinct video_id)                                  as unique_videos,  -- 去重视频数
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_quality_view) * 100.0, 2)                    as quality_view_rate_pct,
    round(avg(is_strong_engage) * 100.0, 2)                   as strong_engage_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_interactions_unified
group by log_period, stream_code;


/* 三、BI 视图 2：30 天逐日内容消费趋势视图 */
create or replace view vw_bi_daily_trends as
select
    event_date,
    stream_code,
    is_rand,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as dau,
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_interactions_unified
group by event_date, stream_code, is_rand;


/* 四、BI 视图 3：15 个页面入口(tab 0~14)流量分布与效率视图 */
create or replace view vw_bi_tab_scenarios as
select
    tab,
    is_rand,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as unique_users,  -- 去重用户数
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_strong_engage) * 100.0, 2)                   as strong_engage_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_interactions_unified
group by tab, is_rand;


/* 五、BI 视图 4：主推荐页同入口对比视图（支持在看板里自由切换人群、视频类型与时长档位） */
create or replace view vw_bi_exposure_bias_aligned as
select
    a.policy_arm,
    a.is_rand,
    u.active_tier_cn,
    v.video_type,
    v.duration_bucket,
    count(*)                                                  as exposures,
    sum(a.is_click)                                           as clicks,
    sum(a.long_view)                                          as long_views,
    sum(a.is_strong_engage)                                   as strong_engages,
    sum(a.is_hate)                                            as hates,
    round(sum(a.effective_play_s), 2)                         as total_play_s
from vw_exp_tab1_aligned a
inner join vw_user_dim_cleaned u on a.user_id = u.user_id
inner join vw_video_dim_cleaned v on a.video_id = v.video_id
group by a.policy_arm, a.is_rand, u.active_tier_cn, v.video_type, v.duration_bucket;


/* 六、BI 视图 5：潜力内容扶植与展示机会纠偏得分视图（衔接 Python 打分结果表） */
create or replace view vw_bi_video_gems as
select
    v.video_id,
    v.author_id,
    v.video_type,
    v.upload_type,
    v.video_duration_s,
    v.duration_bucket,
    v.primary_tag,
    v.std_exp_cnt,
    v.rand_exp_cnt,
    round(v.rand_long_view_cnt * 100.0 / nullif(v.rand_exp_cnt, 0), 2) as rand_lv_pct,
    round(v.rand_hate_cnt * 100.0 / nullif(v.rand_exp_cnt, 0), 4)      as rand_hate_pct,
    v.rand_avg_play_s,
    i.propensity_score,
    i.ips_long_view_rate,
    i.multi_obj_utility_score,
    coalesce(i.supply_tier, '待评分回写')                     as supply_tier
from vw_video_dual_exposure_agg v  -- 读取单视频双流对照视图
left join kuairand_video_ips_scores i  -- 关联 Python 回写评分表
    on v.video_id = i.video_id;
