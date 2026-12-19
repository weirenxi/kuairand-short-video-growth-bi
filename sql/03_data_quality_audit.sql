/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、全库 8 项数据质量体检与口径防误算排查 */
select
    '1. 视频时长记录小于等于0的日志条数' as check_item,
    count(*)                             as issue_rows,  -- 统计命中异常的记录数
    '多为图文卡片或缺失时长，计算观看比例时必须跳过0值避免报错' as business_rule
from (
    select duration_ms from fact_log_standard_pre where duration_ms <= 0
    union all
    select duration_ms from fact_log_standard_exp where duration_ms <= 0
    union all  -- 合并随机对照流
    select duration_ms from fact_log_random_exp where duration_ms <= 0
) as t_zero_dur
union all
select
    '2. 单次播放超过5分钟(300,000毫秒)的挂机记录数',
    count(*),  -- 统计异常条数
    '防止个别挂机或熄屏忘记关闭拉高全站平均时长，统一把封顶值设在300秒'
from (
    select play_time_ms from fact_log_standard_pre where play_time_ms > 300000
    union all
    select play_time_ms from fact_log_standard_exp where play_time_ms > 300000
    union all
    select play_time_ms from fact_log_random_exp where play_time_ms > 300000
) as t_long_play
union all
select
    '3. 播放时长出现负数的时钟异常记录数',
    count(*),  -- 统计异常条数
    '凡是小于0的播放时长全部按0秒兜底处理'
from (
    select play_time_ms from fact_log_standard_pre where play_time_ms < 0
    union all
    select play_time_ms from fact_log_standard_exp where play_time_ms < 0
    union all
    select play_time_ms from fact_log_random_exp where play_time_ms < 0
) as t_neg_play
union all
select
    '4. 视频基础表中未记录视频时长的视频数',
    count(*),
    '约占全库3.15%，分时长做统计时统一归为“图文或未知时长”一档'
from dim_video_basic
where video_duration is null or video_duration <= 0
union all
select
    '5. 同时带有多个逗号分隔标签的视频数',
    count(*),
    '直接拿多标签表关联观看日志会让浏览量重复翻倍，主汇总必须只取第1个主标签'
from dim_video_basic
where tag like '%,%'
union all
select
    '6. 随机展示测试落在主推荐页(tab=1)以外的记录数',  -- 检查不同页面入口混算的误差风险
    count(*),
    '随机对照流99.3%发生在主推荐页tab=1，因此对比常规与随机流必须统一限定在tab=1'
from fact_log_random_exp
where tab <> 1
union all
select
    '7. 日志里找不到对应用户或视频档案的孤立记录数',
    count(*),  -- 预期核对结果应为 0
    '核对观看明细与用户档案、视频档案的编号匹配完整度（预期为0）'
from fact_log_standard_exp f
left join dim_user_features u on f.user_id = u.user_id
left join dim_video_basic v on f.video_id = v.video_id
where u.user_id is null or v.video_id is null
union all
select
    '8. 商业广告视频(video_type=AD)的数量',
    count(*),
    '提前区分普通内容与商业广告，后续单独核算广告对用户反感率的影响'
from dim_video_basic
where video_type = 'AD';


/* 三、创建 5 张统一清晰分析口径的标准视图（屏蔽脏数据与重复计算陷阱） */

/* 视图 1：用户档案清洗视图（补齐空值并把英文活跃度翻译为中文分层，固定 27,285 行） */
create or replace view vw_user_dim_cleaned as
select
    user_id,  -- 用户唯一编号
    coalesce(nullif(trim(user_active_degree), ''), 'UNKNOWN') as user_active_degree,  -- 英文原始活跃度，空值补为 UNKNOWN
    case
        when user_active_degree = 'full_active'       then '1_全勤高粘性用户'
        when user_active_degree = 'high_active'       then '2_高活跃核心用户'
        when user_active_degree = 'middle_active'     then '3_中活跃成长用户'
        when user_active_degree in ('low_active', 'single_low_active') then '4_低活跃流失预警用户'
        when user_active_degree in ('2_14_day_new', 'day_new', '30day_retention') then '5_新客与回流用户'
        else '6_未知活跃度'
    end                                                       as active_tier_cn,
    coalesce(is_lowactive_period, 0)                          as is_lowactive_period,-- 低活期标记（空值按 0 处理）
    coalesce(is_live_streamer, 0)                             as is_live_streamer,  -- 是否主播（空值按 0 处理）
    coalesce(is_video_author, 0)                              as is_video_author,  -- 是否创作者（空值按 0 处理）
    coalesce(follow_user_num, 0)                              as follow_user_num,  -- 关注数（空值按 0 处理）
    coalesce(fans_user_num, 0)                                as fans_user_num,  -- 粉丝数（空值按 0 处理）
    coalesce(friend_user_num, 0)                              as friend_user_num,  -- 好友数（空值按 0 处理）
    coalesce(register_days, 0)                                as register_days,  -- 注册天数（空值按 0 处理）
    coalesce(register_days_range, 'UNKNOWN')                  as register_days_range
from dim_user_features;

/* 视图 2：视频维度清洗视图（一个视频占一行，只取第1主标签避免统计翻倍） */
create or replace view vw_video_dim_cleaned as
select
    b.video_id,  -- 视频唯一编号
    b.author_id,
    coalesce(nullif(trim(b.video_type), ''), 'UNKNOWN')       as video_type,
    b.upload_dt,
    coalesce(nullif(trim(b.upload_type), ''), 'UNKNOWN')      as upload_type,
    round(coalesce(b.video_duration, 0) / 1000.0, 2)          as video_duration_s,  -- 视频总时长换算为秒（保留2位小数）
    case
        when b.video_duration is null or b.video_duration <= 0 then '0_图文或未知时长'
        when b.video_duration <= 10000                         then '1_极短视频(<=10s)'
        when b.video_duration <= 20000                         then '2_短视频(10-20s)'
        when b.video_duration <= 35000                         then '3_中短视频(20-35s)'
        when b.video_duration <= 60000                         then '4_黄金叙事(35-60s)'
        when b.video_duration <= 120000                        then '5_中长视频(60-120s)'
        else '6_长视频(>120s)'
    end                                                       as duration_bucket,
    case
        when b.tag is null or trim(b.tag) = '' then 'unknown'
        else trim(substring_index(b.tag, ',', 1))
    end                                                       as primary_tag,  -- 唯一主标签（防连表翻倍）
    case
        when b.tag is null or trim(b.tag) = '' then 0  -- 空值算 0 个标签
        else 1 + (length(b.tag) - length(replace(b.tag, ',', '')))
    end                                                       as tag_cnt,
    coalesce(s.show_cnt, 0)                                   as hist_show_cnt,
    coalesce(s.play_cnt, 0)                                   as hist_play_cnt,
    coalesce(s.complete_play_cnt, 0)                          as hist_complete_play_cnt,
    coalesce(s.like_cnt, 0)                                   as hist_like_cnt,
    coalesce(s.report_cnt, 0)                                 as hist_report_cnt,
    coalesce(s.reduce_similar_cnt, 0)                         as hist_reduce_similar_cnt
from dim_video_basic b
left join dim_video_statistic s
    on b.video_id = s.video_id;

/* 视图 3：全周期观看记录统一视图（合并三个时段 + 5分钟挂机封顶 + 综合互动计算） */
create or replace view vw_interactions_unified as
with raw_union as (
    select '1_实验前标准流' as log_period, 'standard_pre' as stream_code,
           user_id, video_id, date, hourmin, time_ms,
           is_click, is_like, is_follow, is_comment, is_forward, is_hate, long_view,
           play_time_ms, duration_ms, profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
    from fact_log_standard_pre
    union all  -- 不去重直接纵向合并
    select '2_实验期标准流' as log_period, 'standard_exp' as stream_code,
           user_id, video_id, date, hourmin, time_ms,
           is_click, is_like, is_follow, is_comment, is_forward, is_hate, long_view,
           play_time_ms, duration_ms, profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
    from fact_log_standard_exp
    union all  -- 不去重直接纵向合并
    select '3_实验期随机流' as log_period, 'random_exp' as stream_code,
           user_id, video_id, date, hourmin, time_ms,
           is_click, is_like, is_follow, is_comment, is_forward, is_hate, long_view,
           play_time_ms, duration_ms, profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
    from fact_log_random_exp  -- 第 3 段：实验期随机对照
)
select
    log_period,
    stream_code,
    user_id,
    video_id,
    str_to_date(cast(date as char), '%Y%m%d')                 as event_date,  -- 把整数日期转成标准日期格式
    date                                                      as raw_date_int,  -- 保留原始 8 位数字日期
    floor(hourmin / 100)                                      as event_hour,
    time_ms,
    tab,
    is_rand,
    is_click,
    long_view,
    is_like,
    is_follow,
    is_comment,
    is_forward,
    is_hate,
    is_profile_enter,
    play_time_ms,
    duration_ms,
    round(least(greatest(play_time_ms, 0), 300000) / 1000.0, 3) as effective_play_s,
    case  -- 安全计算单次观看完播比例（避免视频时长为0时报错）
        when duration_ms > 0  -- 只有当记录的视频时长大于 0 才做除法
            then round(least(greatest(play_time_ms, 0) * 1.0 / duration_ms, 2.0), 4)  -- 最多按2倍封顶，避免循环看异常放大
        else null  -- 图文或缺失时长的记录置为空
    end                                                       as watch_ratio,
    case
        when is_like = 1 or is_follow = 1 or is_comment = 1 or is_forward = 1
            then 1 else 0
    end                                                       as is_strong_engage,
    case
        when long_view = 1 and is_hate = 0
            then 1 else 0
    end                                                       as is_quality_view
from raw_union;

/* 视图 4：实验期同入口公平对比视图（统一限定在 4月22日~5月8日 且仅看主推荐页 tab=1） */
create or replace view vw_exp_tab1_aligned as
select
    case when is_rand = 0 then 'Standard_推荐流(tab=1)' else 'Random_随机流(tab=1)' end as policy_arm,
    stream_code,  -- 保留原始分流编号，供互动漏斗分组
    is_profile_enter,
    play_time_ms,
    duration_ms,
    is_rand,
    user_id,
    video_id,
    event_date,
    event_hour,
    is_click,
    long_view,
    is_like,
    is_follow,
    is_comment,
    is_forward,
    is_hate,
    is_strong_engage,
    is_quality_view,
    effective_play_s,
    watch_ratio
from vw_interactions_unified
where stream_code in ('standard_exp', 'random_exp')
  and tab = 1;

/* 视图 5：单个视频双口径表现对照表（一行一条视频，对比常规展示量与随机真实质量） */
create or replace view vw_video_dual_exposure_agg as
select
    v.video_id,
    v.author_id,
    v.video_type,
    v.upload_type,
    v.video_duration_s,
    v.duration_bucket,
    v.primary_tag,
    sum(case when a.is_rand = 0 then 1 else 0 end)            as std_exp_cnt,
    sum(case when a.is_rand = 0 then a.is_click else 0 end)   as std_click_cnt,
    sum(case when a.is_rand = 0 then a.long_view else 0 end)  as std_long_view_cnt,
    sum(case when a.is_rand = 0 then a.is_hate else 0 end)    as std_hate_cnt,
    round(avg(case when a.is_rand = 0 then a.effective_play_s end), 2) as std_avg_play_s,
    sum(case when a.is_rand = 1 then 1 else 0 end)            as rand_exp_cnt,
    sum(case when a.is_rand = 1 then a.is_click else 0 end)   as rand_click_cnt,
    sum(case when a.is_rand = 1 then a.long_view else 0 end)  as rand_long_view_cnt,-- 随机展示长播次数
    sum(case when a.is_rand = 1 then a.is_strong_engage else 0 end) as rand_engage_cnt,
    sum(case when a.is_rand = 1 then a.is_hate else 0 end)    as rand_hate_cnt,
    round(avg(case when a.is_rand = 1 then a.effective_play_s end), 2) as rand_avg_play_s
from vw_video_dim_cleaned v
left join vw_exp_tab1_aligned a  -- 关联同入口实验期日志（保留零曝光视频）
    on v.video_id = a.video_id
group by
    v.video_id, v.author_id, v.video_type, v.upload_type,
    v.video_duration_s, v.duration_bucket, v.primary_tag;
