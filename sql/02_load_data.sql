/* 一、数据库与字符集 */
use kuairand_short_video;
set names utf8mb4;


/* 二、先清空旧数据（保证脚本每次重新运行结果都完全一致） */
set foreign_key_checks = 0;  -- 暂时关闭外键限制以便安全清空表
truncate table kuairand_video_ips_scores;  -- 清空 Python 打分回写表
truncate table fact_log_random_exp;  -- 清空实验期随机对照明细表
truncate table fact_log_standard_exp;  -- 清空实验期常规推荐明细表
truncate table fact_log_standard_pre;  -- 清空实验前常规推荐明细表
truncate table dim_video_tag_bridge;  -- 清空视频标签拆分中间表
truncate table dim_video_statistic;  -- 清空视频历史累计表现表
truncate table dim_video_basic;  -- 清空视频基础档案表
truncate table dim_user_features;  -- 清空用户基础档案表
set foreign_key_checks = 1;


/* 三、依次导入 6 张原始 CSV 数据文件（官方文件均使用 Unix LF 换行） */

/* 1. 导入用户基础档案表（核对标准行数：27,285 行） */
load data infile
    '/path/to/kuairand-short-video-growth-bi/data/raw/user_features_pure.csv'
into table dim_user_features
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    user_id, user_active_degree, is_lowactive_period, is_live_streamer, is_video_author,
    follow_user_num, follow_user_num_range, fans_user_num, fans_user_num_range,
    friend_user_num, friend_user_num_range, register_days, register_days_range,
    @f0, @f1, @f2, @f3, @f4, @f5, @f6, @f7, @f8,
    @f9, @f10, @f11, @f12, @f13, @f14, @f15, @f16, @f17  -- 方便下面把空字符串转成标准的 NULL 空值
)
set  -- 对临时变量逐列做空值清洗后赋值
    onehot_feat0  = nullif(trim(@f0), ''),
    onehot_feat1  = nullif(trim(@f1), ''),
    onehot_feat2  = nullif(trim(@f2), ''),
    onehot_feat3  = nullif(trim(@f3), ''),
    onehot_feat4  = nullif(trim(@f4), ''),  -- 同上，处理特征 4 中的约 3.2% 缺失值
    onehot_feat5  = nullif(trim(@f5), ''),
    onehot_feat6  = nullif(trim(@f6), ''),
    onehot_feat7  = nullif(trim(@f7), ''),
    onehot_feat8  = nullif(trim(@f8), ''),
    onehot_feat9  = nullif(trim(@f9), ''),
    onehot_feat10 = nullif(trim(@f10), ''),
    onehot_feat11 = nullif(trim(@f11), ''),
    onehot_feat12 = nullif(trim(@f12), ''),
    onehot_feat13 = nullif(trim(@f13), ''),
    onehot_feat14 = nullif(trim(@f14), ''),
    onehot_feat15 = nullif(trim(@f15), ''),
    onehot_feat16 = nullif(trim(@f16), ''),
    onehot_feat17 = nullif(trim(@f17), '');

/* 2. 导入视频基础档案表（核对标准行数：7,583 行） */
load data infile
    '/path/to/kuairand-short-video-growth-bi/data/raw/video_features_basic_pure.csv'
into table dim_video_basic
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    video_id, author_id, video_type, upload_dt, upload_type,
    @v_vis, @v_dur, @v_w, @v_h, @v_mid, @v_mtype, @v_tag  -- 把存在空值的列先放进临时变量
)
set
    visible_status = nullif(trim(@v_vis), ''),
    video_duration = nullif(trim(@v_dur), ''),  -- 视频时长空文本转为 NULL（避免报错）
    server_width   = nullif(trim(@v_w), ''),
    server_height  = nullif(trim(@v_h), ''),
    music_id       = nullif(trim(@v_mid), ''),
    music_type     = nullif(trim(@v_mtype), ''),
    tag            = nullif(replace(trim(@v_tag), '\r', ''), '');

/* 3. 导入视频历史累计表现表（核对标准行数：7,583 行） */
load data infile
    '/path/to/kuairand-short-video-growth-bi/data/raw/video_features_statistic_pure.csv'
into table dim_video_statistic
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    video_id, counts, show_cnt, show_user_num, play_cnt, play_user_num, play_duration,
    complete_play_cnt, complete_play_user_num, valid_play_cnt, valid_play_user_num,
    long_time_play_cnt, long_time_play_user_num, short_time_play_cnt, short_time_play_user_num,
    play_progress, comment_stay_duration, like_cnt, like_user_num, click_like_cnt,
    double_click_cnt, cancel_like_cnt, cancel_like_user_num, comment_cnt, comment_user_num,
    direct_comment_cnt, reply_comment_cnt, delete_comment_cnt, delete_comment_user_num,
    comment_like_cnt, comment_like_user_num, follow_cnt, follow_user_num,
    cancel_follow_cnt, cancel_follow_user_num, share_cnt, share_user_num,
    download_cnt, download_user_num, report_cnt, report_user_num,
    reduce_similar_cnt, reduce_similar_user_num, collect_cnt, collect_user_num,
    cancel_collect_cnt, cancel_collect_user_num, direct_comment_user_num, reply_comment_user_num,
    share_all_cnt, share_all_user_num, outsite_share_all_cnt
);

/* 4. 导入实验前常规推荐流明细（核对标准行数：1,141,112 行） */
load data infile
    '/path/to/kuairand-short-video-growth-bi/data/raw/log_standard_4_08_to_4_21_pure.csv'
into table fact_log_standard_pre
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    user_id, video_id, date, hourmin, time_ms,
    is_click, is_like, is_follow, is_comment, is_forward,
    is_hate, long_view, play_time_ms, duration_ms,
    profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
);

/* 5. 导入实验期常规推荐流明细（核对标准行数：295,497 行） */
load data infile
    '/path/to/kuairand-short-video-growth-bi/data/raw/log_standard_4_22_to_5_08_pure.csv'
into table fact_log_standard_exp
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    user_id, video_id, date, hourmin, time_ms,
    is_click, is_like, is_follow, is_comment, is_forward,
    is_hate, long_view, play_time_ms, duration_ms,
    profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
);

/* 6. 导入实验期纯随机展示对照明细（核对标准行数：1,186,059 行） */
load data infile  -- 批量导入 4月22日~5月8日 纯随机对照日志
    '/path/to/kuairand-short-video-growth-bi/data/raw/log_random_4_22_to_5_08_pure.csv'
into table fact_log_random_exp  -- 写入实验期随机对照明细表
character set utf8mb4
fields terminated by ','
optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines (
    user_id, video_id, date, hourmin, time_ms,
    is_click, is_like, is_follow, is_comment, is_forward,
    is_hate, long_view, play_time_ms, duration_ms,
    profile_stay_time, comment_stay_time, is_profile_enter, is_rand, tab
);


/* 四、把逗号相连的多标签拆成一行一个，写入标签中间表 */
insert into dim_video_tag_bridge (video_id, tag_id, tag_pos)
with recursive tag_split as (
    -- 第一步：先取出每个视频的第一个标签，以及剩下的逗号字符串
    select
        video_id,
        1                                    as tag_pos,
        trim(substring_index(tag, ',', 1))   as tag_id,
        case
            when instr(tag, ',') > 0
                then substring(tag, instr(tag, ',') + 1)
            else ''
        end                                  as rest_tags
    from dim_video_basic
    where tag is not null and trim(tag) <> ''
    union all
    -- 第二步：重复截取剩余字符串中的下一个标签，直到全部拆空
    select
        video_id,
        tag_pos + 1,
        trim(substring_index(rest_tags, ',', 1)),
        case
            when instr(rest_tags, ',') > 0
                then substring(rest_tags, instr(rest_tags, ',') + 1)  -- 继续保留更后面的部分
            else ''
        end
    from tag_split
    where rest_tags <> ''
)
select distinct  -- 去重输出每个视频对应的每个唯一标签
    video_id,
    tag_id,
    min(tag_pos) as tag_pos
from tag_split
where tag_id <> ''
group by video_id, tag_id;  -- 按“视频+标签”分组保证唯一


/* 五、导入完成后核对每张表实际行数是否与官方口径完全一致（三张流水表总计 2,622,668 条） */
select 'dim_user_features'      as table_name, count(*) as row_cnt, 27285   as expected_rows from dim_user_features
union all
select 'dim_video_basic',                      count(*),            7583    from dim_video_basic
union all
select 'dim_video_statistic',                  count(*),            7583    from dim_video_statistic
union all
select 'fact_log_standard_pre',                count(*),            1141112 from fact_log_standard_pre
union all
select 'fact_log_standard_exp',                count(*),            295497  from fact_log_standard_exp
union all
select 'fact_log_random_exp',                  count(*),            1186059 from fact_log_random_exp;
