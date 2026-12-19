/* 一、切换数据库与会话字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、视图 1：Tab=1 主推荐页播放时长生存阶梯与视频上架新鲜度半衰期对照 */
create or replace view vw_bi_watch_survival_freshness as
with thresholds as (
    select 1 as seq, 1 as sec union all select 2, 2
    union all select 3, 3 union all select 4, 5
    union all select 5, 10 union all select 6, 15
    union all select 7, 30 union all select 8, 60
), play_bins as (  -- 先聚合至整秒，避免直接放大曝光明细八倍
    select is_rand, floor(effective_play_s) as played,
           count(*) as n, sum(least(play_time_ms, 300000) >= duration_ms) as completed
    from vw_exp_tab1_aligned  -- 同期同入口，仅保留有效时长
    where duration_ms > 0
    group by is_rand, floor(effective_play_s)
), age_events as (  -- 新鲜度覆盖全期常规流、实验期随机流
    select u.is_rand, u.long_view,
           datediff(u.event_date, str_to_date(v.upload_dt, '%Y-%m-%d')) as age_days
    from vw_interactions_unified u  -- 此处不排除零时长图文
    join dim_video_basic v on u.video_id = v.video_id
    where u.tab = 1
), age_groups as (  -- 按发布时间分组，缺失日期不进入分母
    select case when age_days <= 0 then 1 when age_days <= 3 then 2
                when age_days <= 7 then 3 when age_days <= 14 then 4
                when age_days <= 21 then 5 else 6 end as seq,
           sum(is_rand = 0) as sn, sum(is_rand = 1) as rn,
           avg(if(is_rand = 0, long_view, null)) as slv,
           avg(if(is_rand = 1, long_view, null)) as rlv
    from age_events
    where age_days > -999 and age_days <= 99999
    group by 1
)
select '1_观看留存生存曲线' as section_type, t.seq as group_order,
       concat('>=', t.sec, '秒留存') as group_label,
       round(100 * sum(if(is_rand = 0 and played >= t.sec, n, 0)) / nullif(sum(if(is_rand = 0, n, 0)), 0), 2) as std_rate_pct,
       round(100 * sum(if(is_rand = 1 and played >= t.sec, n, 0)) / nullif(sum(if(is_rand = 1, n, 0)), 0), 2) as rand_rate_pct,
       round(100 * sum(if(is_rand = 0, completed, 0)) / nullif(sum(if(is_rand = 0, n, 0)), 0), 2) as std_share_pct,
       round(100 * sum(if(is_rand = 1, completed, 0)) / nullif(sum(if(is_rand = 1, n, 0)), 0), 2) as rand_share_pct,
       sum(n) as sample_cnt
from thresholds t cross join play_bins  -- 每档的留存率与完整播放占比
group by t.seq, t.sec
union all
select '2_视频内容半衰期', seq,
       elt(seq, '<=0天', '1-3天', '4-7天', '8-14天', '15-21天', '22天+'),
       round(slv * 100, 2), coalesce(round(rlv * 100, 2), 0),
       round(100 * sn / nullif(sum(sn) over (), 0), 2),
       round(100 * rn / nullif(sum(rn) over (), 0), 2),
       sn + rn
from age_groups;  -- 两组曝光占比各自使用全期分母


/* 三、视图 2：单次刷屏会话位置疲劳与用户注册账龄生命周期 */
create or replace view vw_bi_session_fatigue_tenure as
with exp_ordered as (
    select
        u.user_id,
        u.stream_code,
        u.time_ms,
        u.is_click,
        u.long_view,
        u.is_hate,
        u.is_follow,
        lag(u.time_ms) over (
            partition by u.user_id
            order by u.time_ms
        ) as prev_ms
    from vw_interactions_unified u
    where u.stream_code in ('standard_exp', 'random_exp')
),
session_tagged as (
    select
        user_id,
        stream_code,
        time_ms,
        is_click,
        long_view,
        is_hate,
        is_follow,
        sum(case when prev_ms is null or (time_ms - prev_ms) > 1800000 then 1 else 0 end)
            over (partition by user_id order by time_ms rows unbounded preceding) as session_seq
    from exp_ordered
),
pos_numbered as (
    select
        user_id,
        stream_code,
        is_click,
        long_view,
        is_hate,
        is_follow,
        row_number() over (
            partition by user_id, session_seq
            order by time_ms
        ) as pos_in_session
    from session_tagged
)
select
    '1_单次刷屏位置疲劳' as section_type,
    case
        when pos_in_session = 1 then '1_第1条首屏'
        when pos_in_session = 2 then '2_第2条承接'
        when pos_in_session between 3 and 4 then '3_第3至4条'
        when pos_in_session between 5 and 8 then '4_第5至8条'
        when pos_in_session between 9 and 15 then '5_第9至15条'
        else '6_第16条及以上'
    end as group_label,
    count(*) as exposures,
    round(avg(is_click) * 100.0, 2) as ctr_pct,
    round(avg(long_view) * 100.0, 2) as long_view_pct,
    round(avg(is_hate) * 10000.0, 2) as secondary_metric
from pos_numbered
where stream_code = 'standard_exp'
group by 2
union all
select
    '2_用户账龄生命周期' as section_type,
    du.register_days_range as group_label,
    count(*) as exposures,  -- 主推荐页常规流样本数
    round(avg(u.is_click) * 100.0, 2) as ctr_pct,
    round(avg(u.long_view) * 100.0, 2) as long_view_pct,
    round(avg(u.is_follow) * 100.0, 3) as secondary_metric
from vw_interactions_unified u
inner join dim_user_features du
    on u.user_id = du.user_id
where u.tab = 1
  and u.stream_code = 'standard_exp'
group by du.register_days_range;


/* 四、视图 3：作者主页转换漏斗与音频类型无偏对照 */
create or replace view vw_bi_multitask_corr_profile as
select
    '1_进主页关注漏斗' as section_type,
    u.stream_code as row_label,
    case when u.is_profile_enter = 1 then '进入作者主页' else '未进作者主页' end as col_label,
    round(avg(u.is_follow) * 100.0, 3) as metric_primary,
    round(avg(u.long_view) * 100.0, 2) as metric_secondary,
    count(*) as sample_cnt
from vw_interactions_unified u
where u.tab = 1
  and u.stream_code in ('standard_exp', 'random_exp')
group by u.stream_code, u.is_profile_enter
union all
select
    '2_音频与主播分层' as section_type,
    concat('音频_', coalesce(cast(vb.music_type as char), '未知')) as row_label,  -- 背景音轨分类
    'random_tab1' as col_label,
    round(avg(u.long_view) * 100.0, 2) as metric_primary,
    round(avg(u.is_like) * 100.0, 3) as metric_secondary,
    count(*) as sample_cnt  -- 音轨样本量
from vw_interactions_unified u
inner join dim_video_basic vb
    on u.video_id = vb.video_id
where u.tab = 1  -- 锁定主推荐页
  and u.stream_code = 'random_exp'
group by vb.music_type;
