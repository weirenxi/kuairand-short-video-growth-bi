/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、查询 1：前后两期跨期用户留存对比（4月9日~21日看过的用户，在4月22日~5月8日有多少继续回来） */
with pre_users as (
    select
        user_id,
        count(*)                                              as pre_exposures,
        round(avg(long_view) * 100.0, 2)                      as pre_lv_pct,
        round(sum(effective_play_s) / 60.0, 2)                as pre_play_mins
    from vw_interactions_unified
    where stream_code = 'standard_pre'
    group by user_id
),
exp_users as (
    select distinct user_id  -- 去重用户编号
    from vw_interactions_unified
    where stream_code in ('standard_exp', 'random_exp')
)
select
    u.active_tier_cn,
    count(p.user_id)                                          as pre_active_users,
    count(e.user_id)                                          as retained_users,
    round(count(e.user_id) * 100.0 / nullif(count(p.user_id), 0), 2) as period_retention_pct,
    round(avg(p.pre_exposures), 1)                            as avg_pre_exposures,
    round(avg(p.pre_lv_pct), 2)                               as avg_pre_lv_pct,
    round(avg(p.pre_play_mins), 2)                            as avg_pre_play_mins
from pre_users p
inner join vw_user_dim_cleaned u
    on p.user_id = u.user_id
left join exp_users e
    on p.user_id = e.user_id
group by u.active_tier_cn
order by pre_active_users desc;


/* 三、查询 2：统计创作者获流集中度（看看排名前 50 的大作者拿走了多少展示机会） */
with author_rank as (
    select
        author_id,
        count(distinct video_id)                              as video_cnt,
        sum(std_exp_cnt)                                      as total_std_exp,
        sum(rand_exp_cnt)                                     as total_rand_exp,
        round(sum(rand_long_view_cnt) * 100.0 / nullif(sum(rand_exp_cnt), 0), 2) as rand_lv_pct,
        row_number() over (order by sum(std_exp_cnt) desc)    as author_rn
    from vw_video_dual_exposure_agg  -- 从单视频对照视图读取
    group by author_id
)
select
    case
        when author_rn <= 50   then '1_Top 50 头部作者'
        when author_rn <= 200  then '2_Top 51-200 腰部作者'
        when author_rn <= 1000 then '3_Top 201-1000 成长作者'
        else '4_1000名以后长尾作者'
    end                                                       as author_tier,
    count(*)                                                  as author_cnt,
    sum(video_cnt)                                            as video_cnt,
    sum(total_std_exp)                                        as std_exposures,
    round(sum(total_std_exp) * 100.0 / nullif(sum(sum(total_std_exp)) over (), 0), 2) as std_exp_share_pct,
    round(avg(rand_lv_pct), 2)                                as avg_unbiased_lv_pct
from author_rank
group by
    case
        when author_rn <= 50   then '1_Top 50 头部作者'
        when author_rn <= 200  then '2_Top 51-200 腰部作者'
        when author_rn <= 1000 then '3_Top 201-1000 成长作者'
        else '4_1000名以后长尾作者'
    end
order by author_tier;


/* 四、查询 3：筛出“随机测试很受喜欢但平常几乎没给展示机会”的优质潜力视频（前 30 名） */
select
    video_id,
    author_id,
    video_type,
    duration_bucket,
    primary_tag,
    std_exp_cnt,
    rand_exp_cnt,
    round(rand_click_cnt * 100.0 / nullif(rand_exp_cnt, 0), 2)     as rand_click_pct,
    round(rand_long_view_cnt * 100.0 / nullif(rand_exp_cnt, 0), 2) as rand_lv_pct,
    round(rand_hate_cnt * 100.0 / nullif(rand_exp_cnt, 0), 4)      as rand_hate_pct,
    rand_avg_play_s
from vw_video_dual_exposure_agg  -- 从单视频对照视图读取
where rand_exp_cnt >= 50  -- 至少在随机池测试过 50 次（保证不是巧合）
  and std_exp_cnt <= 20
  and video_type = 'NORMAL'  -- 仅限普通内容视频（不含广告）
  and (rand_long_view_cnt * 1.0 / nullif(rand_exp_cnt, 0)) >= 0.15
  and (rand_hate_cnt * 1.0 / nullif(rand_exp_cnt, 0)) <= 0.002
order by rand_lv_pct desc, rand_avg_play_s desc  -- 优先按真实长播率、再按播放秒数降序
limit 30;
