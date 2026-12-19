/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、查询 1：三段时期全站核心生态指标总览 */
select
    log_period,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as active_users,  -- 去重活跃用户数
    count(distinct video_id)                                  as exposed_videos,
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_quality_view) * 100.0, 2)                    as quality_view_rate_pct,
    round(avg(is_strong_engage) * 100.0, 2)                   as strong_engage_rate_pct,
    round(avg(is_like) * 100.0, 2)                            as like_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s,
    round(sum(effective_play_s) / nullif(count(distinct user_id), 0) / 60.0, 2) as play_mins_per_user
from vw_interactions_unified
group by log_period
order by log_period;


/* 三、查询 2：30 天逐日内容消费走势（2022-04-09 至 2022-05-08，分常规与随机流） */
select
    event_date,
    case when is_rand = 0 then '标准推荐流' else '随机无偏流' end as stream_type,
    count(*)                                                  as exposures,
    count(distinct user_id)                                   as dau,
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_hate) * 100.0, 4)                            as hate_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_interactions_unified
group by event_date, case when is_rand = 0 then '标准推荐流' else '随机无偏流' end
order by event_date, stream_type;


/* 四、查询 3：24 小时刷视频节律规律（统计全周期常规推荐流，观察早晚波峰与夜间黏性） */
select
    event_hour,
    count(*)                                                  as exposures,
    round(count(*) * 100.0 / nullif(sum(count(*)) over (), 0), 2) as exposure_share_pct,
    round(avg(is_click) * 100.0, 2)                           as click_rate_pct,
    round(avg(long_view) * 100.0, 2)                          as long_view_rate_pct,
    round(avg(is_strong_engage) * 100.0, 2)                   as strong_engage_rate_pct,
    round(avg(effective_play_s), 2)                           as avg_effective_play_s
from vw_interactions_unified
where is_rand = 0
group by event_hour
order by event_hour;


/* 五、查询 4：15 个页面入口（tab 0~14）流量结构与效率对比（查清混算偏差来源） */
select
    tab,
    sum(case when is_rand = 0 then 1 else 0 end)              as std_exposures,
    sum(case when is_rand = 1 then 1 else 0 end)              as rand_exposures,
    round(avg(case when is_rand = 0 then is_click end) * 100.0, 2) as std_click_pct,
    round(avg(case when is_rand = 0 then long_view end) * 100.0, 2) as std_long_view_pct,-- 常规推荐在该入口的长播率(%)
    round(avg(case when is_rand = 0 then is_hate end) * 100.0, 4)   as std_hate_pct,
    round(avg(case when is_rand = 0 then effective_play_s end), 2)  as std_avg_play_s
from vw_interactions_unified
group by tab
order by std_exposures desc;
