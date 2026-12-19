/* 一、切换项目数据库并统一汉字字符集 */
use kuairand_short_video;
set names utf8mb4;

/* 二、信息茧房与破圈新标签探索对照视图（基于实验期 tab=1 对比前期已接触主标签） */
create or replace view vw_bi_filter_bubble_novelty as
with pre_user_tags as (
    select distinct
        f.user_id,
        substring_index(coalesce(nullif(v.tag, ''), '-1'), ',', 1) as primary_tag
    from fact_log_standard_pre as f
    left join dim_video_basic as v on f.video_id = v.video_id
),
exp_tab1 as (
    select
        '1_常规推荐流(tab=1)' as stream_name,
        f.user_id,
        substring_index(coalesce(nullif(v.tag, ''), '-1'), ',', 1) as primary_tag,
        f.is_click,
        f.long_view,
        f.is_hate
    from fact_log_standard_exp as f
    left join dim_video_basic as v on f.video_id = v.video_id
    where f.tab = 1
    union all
    select
        '2_纯随机对照流(tab=1)' as stream_name,  -- 区分纯随机对照测试流
        f.user_id,
        substring_index(coalesce(nullif(v.tag, ''), '-1'), ',', 1) as primary_tag,
        f.is_click,
        f.long_view,
        f.is_hate
    from fact_log_random_exp as f
    left join dim_video_basic as v on f.video_id = v.video_id
    where f.tab = 1
)
select
    e.stream_name,
    case
        when p.user_id is not null then '熟悉主标签(前期曾看)'
        else '破圈新标签(前期未见)'
    end as novelty_tier,
    count(*) as exposures,
    round(avg(e.is_click) * 100, 2) as click_rate_pct,
    round(avg(e.long_view) * 100, 2) as long_view_pct,
    round(avg(e.is_hate) * 10000, 2) as hate_per_10k
from exp_tab1 as e
left join pre_user_tags as p
    on e.user_id = p.user_id and e.primary_tag = p.primary_tag
group by 1, 2;

/* 三、评论区停留深度与高价值社交互动对比视图（检验 1-5 秒争议区与 20 秒深读区差异） */
create or replace view vw_bi_comment_stay_depth as
select
    case
        when comment_stay_time <= 0 then '1_未看评论区(0秒)'
        when comment_stay_time < 5000 then '2_浅扫评论区(1-5秒)'
        when comment_stay_time < 20000 then '3_细读评论区(5-20秒)'
        else '4_深逛评论区(>=20秒)'
    end as stay_tier,
    count(*) as exposures,
    round(avg(long_view) * 100, 2) as long_view_pct,
    round(avg(is_like) * 100, 2) as like_rate_pct,
    round(avg(is_follow) * 100, 3) as follow_rate_pct,
    round(avg(is_hate) * 10000, 2) as hate_per_10k
from fact_log_standard_exp
where tab = 1  -- 严格约束主推荐页口径
group by 1;

/* 四、不同视频上传类型在无偏随机流中的浅点流失诊断视图（识别高点低播图文与短精结构） */
create or replace view vw_bi_upload_type_clickbait as
select
    coalesce(nullif(v.upload_type, ''), 'UNKNOWN') as upload_type,
    count(*) as rand_exposures,
    round(avg(f.is_click) * 100, 2) as rand_ctr_pct,
    round(avg(f.long_view) * 100, 2) as rand_lvr_pct,
    round(
        sum(case when f.is_click = 1 and f.long_view = 0 then 1 else 0 end)
        / nullif(sum(f.is_click), 0) * 100,
        2
    ) as click_dropoff_pct  -- 点击后未能达成有效长播的折损占比(%)
from fact_log_random_exp as f
left join dim_video_basic as v on f.video_id = v.video_id
where f.tab = 1
group by 1
having count(*) >= 10000  -- 仅保留万次级以上主力投稿来源保证统计稳健
order by rand_exposures desc;
