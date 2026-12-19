/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、查询 1：同一入口下常规推荐对比随机展示核心指标（去掉不同入口混算造成的误差） */
select
    policy_arm,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as unique_users,  -- 去重用户数
    count(distinct video_id)                                  as unique_videos,  -- 覆盖不同视频数
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_quality_view) * 100.0, 2)                    as quality_view_rate_pct,
    round(avg(is_like) * 100.0, 2)                            as like_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_exp_tab1_aligned
group by policy_arm
order by policy_arm desc;


/* 三、查询 2：按不同活跃程度人群分组对比差异（看看推荐系统帮了谁、冷落了谁） */
select
    u.active_tier_cn,
    a.policy_arm,
    count(*)                                                  as exposures,
    round(avg(a.is_click) * 100.0, 2)                         as click_rate_pct,
    round(avg(a.long_view) * 100.0, 2)                        as long_view_rate_pct,
    round(avg(a.is_hate) * 100.0, 4)                          as hate_rate_pct,
    round(avg(a.effective_play_s), 2)                         as avg_effective_play_s
from vw_exp_tab1_aligned a
inner join vw_user_dim_cleaned u
    on a.user_id = u.user_id
group by u.active_tier_cn, a.policy_arm
order by u.active_tier_cn, a.policy_arm desc;


/* 四、查询 3：按常规推荐展示量十等分（检验流量过度集中现象与真实质量反差） */
with video_deciles as (
    select
        video_id,
        std_exp_cnt,
        rand_exp_cnt,
        round(rand_long_view_cnt * 100.0 / nullif(rand_exp_cnt, 0), 2) as rand_lv_pct,
        round(std_long_view_cnt * 100.0 / nullif(std_exp_cnt, 0), 2)   as std_lv_pct,
        ntile(10) over (order by std_exp_cnt asc) as std_exposure_decile
    from vw_video_dual_exposure_agg  -- 读取单视频双流对照视图
)
select
    std_exposure_decile,  -- 展示量档位(1=最少曝光，10=最多曝光)
    count(*)                                                  as video_cnt,
    sum(std_exp_cnt)                                          as total_std_exp,
    round(sum(std_exp_cnt) * 100.0 / nullif(sum(sum(std_exp_cnt)) over (), 0), 2) as std_exp_share_pct,
    sum(rand_exp_cnt)                                         as total_rand_exp,
    round(sum(rand_exp_cnt) * 100.0 / nullif(sum(sum(rand_exp_cnt)) over (), 0), 2) as rand_exp_share_pct,-- 占全部随机流量的比例(%)
    round(avg(rand_lv_pct), 2)                                as avg_unbiased_lv_pct,
    round(avg(std_lv_pct), 2)                                 as avg_biased_lv_pct
from video_deciles
group by std_exposure_decile
order by std_exposure_decile;


/* 五、查询 4：普通视频对比商业广告在两组展示下的观看与反感率差异 */
select
    v.video_type,
    a.policy_arm,
    count(*)                                                  as exposures,
    round(avg(a.is_click) * 100.0, 2)                         as click_rate_pct,
    round(avg(a.long_view) * 100.0, 2)                        as long_view_rate_pct,
    round(avg(a.is_hate) * 100.0, 4)                          as hate_rate_pct,
    round(avg(a.effective_play_s), 2)                         as avg_effective_play_s
from vw_exp_tab1_aligned a
inner join vw_video_dim_cleaned v
    on a.video_id = v.video_id
group by v.video_type, a.policy_arm
order by v.video_type, a.policy_arm desc;
