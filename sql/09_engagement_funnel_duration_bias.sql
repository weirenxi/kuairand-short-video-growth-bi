/* 一、切换到本项目数据库并统一中文编码 */
use kuairand_short_video;
set names utf8mb4;


/* 二、构建主推荐页（tab = 1）八阶段短视频互动漏斗视图 */
create or replace view vw_bi_engagement_funnel as
select
    stream_code,
    count(*)                                             as exposures,
    sum(case when play_time_ms >= 2000 then 1 else 0 end) as valid_2s_cnt,
    sum(is_click)                                        as clicks,
    sum(long_view)                                       as long_views,
    sum(case when duration_ms > 0 and play_time_ms >= duration_ms then 1 else 0 end) as full_complete_cnt,
    sum(is_strong_engage)                                as strong_engage_cnt,
    sum(is_profile_enter = 1 or is_follow = 1)                                as profile_or_follow_cnt,
    sum(is_follow)                                       as follow_cnt,
    round(avg(is_click) * 100.0, 2)                      as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                     as long_view_rate_pct,-- 长播转化率（%）
    round(avg(is_strong_engage) * 100.0, 2)              as engage_rate_pct,
    round(avg(is_follow) * 100.0, 4)                     as follow_rate_pct
from vw_exp_tab1_aligned  -- 读取第 3 步统一口径后的同入口视图
group by stream_code;


/* 三、检验纯随机无偏测试下的时长偏差悖论（平均秒数上升 vs 完播比下降） */
create or replace view vw_bi_duration_bias_paradox as  -- 创建时长偏差核验视图
select
    case
        when duration_ms <= 0 then '0_图文或未知'
        when duration_ms <= 10000 then '1_10秒内'
        when duration_ms <= 20000 then '2_10-20秒'
        when duration_ms <= 35000 then '3_20-35秒'
        when duration_ms <= 60000 then '4_35-60秒'
        when duration_ms <= 120000 then '5_60-120秒'
        else '6_120秒以上'
    end                                                  as duration_bucket,
    count(*)                                             as rand_exposures,  -- 纯随机曝光样本条数
    round(avg(long_view) * 100.0, 2)                     as long_view_rate_pct,-- 长播完播率（%）
    round(avg(effective_play_s), 2)                    as avg_play_s,
    coalesce(round(avg(case when duration_ms > 0 then least(3.0, effective_play_s * 1000 / nullif(duration_ms, 0)) end) * 100.0, 2), 0) as avg_watch_ratio_pct,
    coalesce(round(avg(case when duration_ms > 0 then (play_time_ms >= duration_ms) end) * 100.0, 2), 0) as full_complete_pct,
    coalesce(round(avg(case when duration_ms > 0 then (play_time_ms >= 1.2 * duration_ms) end) * 100.0, 2), 0) as repeat_watch_pct
from vw_exp_tab1_aligned
where is_rand = 1
group by 1
order by 1;


/* 四、统计不同画面横竖屏规格在纯随机流中的真实表现 */
create or replace view vw_bi_video_orientation_diag as
select
    case
        when v.server_width is null or v.server_height is null or v.server_width <= 0 or v.server_height <= 0 then '方屏或未知'
        when v.server_height > v.server_width then '竖屏(9:16)'
        when v.server_width > v.server_height then '横屏(16:9)'
        else '方屏或未知'
    end                                                  as orientation_cn,
    count(*)                                             as rand_exposures,
    count(distinct a.video_id)                           as video_cnt,
    round(avg(a.is_click) * 100.0, 2)                    as rand_click_pct,
    round(avg(a.long_view) * 100.0, 2)                   as rand_long_view_pct,-- 无偏长播率（%）
    round(avg(a.is_hate) * 10000.0, 2)                   as rand_hate_per_10k
from vw_exp_tab1_aligned a
inner join dim_video_basic v
    on a.video_id = v.video_id  -- 按视频唯一编号匹配
where a.is_rand = 1
group by 1
order by rand_exposures desc;
