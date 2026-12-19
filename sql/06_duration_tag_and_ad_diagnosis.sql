/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、查询 1：按视频自身时长分档，对比常规推荐与随机展示的点击、长播与观看秒数规律 */
select
    v.duration_bucket,
    count(distinct v.video_id)                                as video_supply_cnt,
    sum(case when u.is_rand = 0 then 1 else 0 end)            as std_exposures,
    round(avg(case when u.is_rand = 0 then u.is_click end) * 100.0, 2)  as std_click_pct,
    round(avg(case when u.is_rand = 0 then u.long_view end) * 100.0, 2) as std_long_view_pct,
    round(avg(case when u.is_rand = 0 then u.effective_play_s end), 2)  as std_avg_play_s,
    sum(case when u.is_rand = 1 then 1 else 0 end)            as rand_exposures,
    round(avg(case when u.is_rand = 1 then u.is_click end) * 100.0, 2)  as rand_click_pct,
    round(avg(case when u.is_rand = 1 then u.long_view end) * 100.0, 2) as rand_long_view_pct,-- 随机流真实长播率(%)
    round(avg(case when u.is_rand = 1 then u.is_hate end) * 100.0, 4)   as rand_hate_pct,
    round(avg(case when u.is_rand = 1 then u.effective_play_s end), 2)  as rand_avg_play_s
from vw_video_dim_cleaned v
inner join vw_interactions_unified u
    on v.video_id = u.video_id
group by v.duration_bucket
order by v.duration_bucket;


/* 三、查询 2：按视频上传生产方式分组，评估不同来源内容的真实完播和互动质量 */
select
    v.upload_type,
    count(distinct v.video_id)                                as video_cnt,
    sum(case when u.is_rand = 0 then 1 else 0 end)            as std_exposures,
    sum(case when u.is_rand = 1 then 1 else 0 end)            as rand_exposures,  -- 随机流展示次数，供样本量筛选使用
    round(avg(case when u.is_rand = 0 then u.long_view end) * 100.0, 2) as std_long_view_pct,
    round(avg(case when u.is_rand = 1 then u.long_view end) * 100.0, 2) as rand_long_view_pct,-- 随机流真实长播率(%)
    round(avg(case when u.is_rand = 1 then u.is_strong_engage end) * 100.0, 2) as rand_engage_pct,
    round(avg(case when u.is_rand = 1 then u.is_hate end) * 100.0, 4)   as rand_hate_pct
from vw_video_dim_cleaned v
inner join vw_interactions_unified u
    on v.video_id = u.video_id
group by v.upload_type
having std_exposures >= 500 or rand_exposures >= 5000  -- 过滤样本量过小的极罕见来源
order by rand_long_view_pct desc;


/* 四、查询 3：按第 1 主标签统计各内容题材表现（只用主标签避免多标签连表重复计算） */
select
    v.primary_tag,
    count(distinct v.video_id)                                as video_cnt,
    sum(v.std_exp_cnt)                                        as std_exposures,
    sum(v.rand_exp_cnt)                                       as rand_exposures,
    round(sum(v.std_long_view_cnt) * 100.0 / nullif(sum(v.std_exp_cnt), 0), 2)   as std_lv_pct,
    round(sum(v.rand_long_view_cnt) * 100.0 / nullif(sum(v.rand_exp_cnt), 0), 2) as rand_lv_pct,
    round(sum(v.rand_engage_cnt) * 100.0 / nullif(sum(v.rand_exp_cnt), 0), 2)    as rand_engage_pct,
    round(sum(v.rand_hate_cnt) * 100.0 / nullif(sum(v.rand_exp_cnt), 0), 4)      as rand_hate_pct
from vw_video_dual_exposure_agg v  -- 读取单视频双流对照视图（已防重复）
where v.primary_tag <> 'unknown'  -- 排除未打标签的视频
group by v.primary_tag  -- 按唯一主标签分组汇总
having video_cnt >= 30  -- 只保留至少有 30 条视频的主流题材
order by rand_lv_pct desc
limit 20;
