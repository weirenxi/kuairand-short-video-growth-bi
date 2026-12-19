/* 一、创建数据库与字符集配置 */
create database if not exists kuairand_short_video
    default character set utf8mb4
    collate utf8mb4_unicode_ci;

use kuairand_short_video;
set names utf8mb4;


/* 二、按“先基础档案表、后观看行为记录表”的顺序创建 7 张基础表 + 1 张评分回写表 */

/* 表 1：用户基础档案表（27,285 位独立用户，31 个原始字段） */
create table if not exists dim_user_features (
    user_id               bigint       not null comment '用户唯一编号（主键）',  -- 用户唯一标识，必填
    user_active_degree    varchar(32)  null     comment '用户日常活跃程度标签',  -- 如全勤高活跃/高活跃等，允许为空
    is_lowactive_period   tinyint      null     comment '当前是否处于低活跃时期(0或1)',-- 1 表示最近偏不活跃，允许为空
    is_live_streamer      tinyint      null     comment '是否开过直播(0或1)',  -- 1 表示主播，允许为空
    is_video_author       tinyint      null     comment '是否发布过短视频(0或1)',  -- 1 表示创作者，允许为空
    follow_user_num       int          null     comment '当前关注的人数',  -- 用户主动关注他人数量，允许为空
    follow_user_num_range varchar(32)  null     comment '关注人数所在区间档位',  -- 按档位归类后的文本区间
    fans_user_num         int          null     comment '当前拥有粉丝数',  -- 被多少人关注，允许为空
    fans_user_num_range   varchar(32)  null     comment '粉丝数所在区间档位',  -- 按档位归类后的文本区间
    friend_user_num       int          null     comment '互相关注的好友数',  -- 双向关注人数，允许为空
    friend_user_num_range varchar(32)  null     comment '好友数所在区间档位',  -- 按档位归类后的文本区间
    register_days         int          null     comment '账号累计注册天数',  -- 从注册到统计日的天数
    register_days_range   varchar(32)  null     comment '注册天数所在区间档位',  -- 按注册时长分成的档位
    onehot_feat0          double       null     comment '平台脱敏后的用户数字特征 0',
    onehot_feat1          double       null     comment '平台脱敏后的用户数字特征 1',
    onehot_feat2          double       null     comment '平台脱敏后的用户数字特征 2',
    onehot_feat3          double       null     comment '平台脱敏后的用户数字特征 3',
    onehot_feat4          double       null     comment '平台脱敏后的用户数字特征 4',  -- 此列约有 3.20% 为空值
    onehot_feat5          double       null     comment '平台脱敏后的用户数字特征 5',
    onehot_feat6          double       null     comment '平台脱敏后的用户数字特征 6',
    onehot_feat7          double       null     comment '平台脱敏后的用户数字特征 7',
    onehot_feat8          double       null     comment '平台脱敏后的用户数字特征 8',
    onehot_feat9          double       null     comment '平台脱敏后的用户数字特征 9',
    onehot_feat10         double       null     comment '平台脱敏后的用户数字特征 10',
    onehot_feat11         double       null     comment '平台脱敏后的用户数字特征 11',
    onehot_feat12         double       null     comment '平台脱敏后的用户数字特征 12',
    onehot_feat13         double       null     comment '平台脱敏后的用户数字特征 13',
    onehot_feat14         double       null     comment '平台脱敏后的用户数字特征 14',
    onehot_feat15         double       null     comment '平台脱敏后的用户数字特征 15',
    onehot_feat16         double       null     comment '平台脱敏后的用户数字特征 16',
    onehot_feat17         double       null     comment '平台脱敏后的用户数字特征 17',
    primary key (user_id),
    index idx_user_active (user_active_degree),
    index idx_user_author (is_video_author, is_live_streamer)
) engine=innodb  -- 使用支持事务与索引的 InnoDB 存储引擎
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='快手用户基础档案表';

/* 表 2：视频基础信息表（7,583 个候选池视频） */
create table if not exists dim_video_basic (
    video_id       bigint      not null comment '视频唯一编号（主键）',  -- 视频唯一标识，必填
    author_id      bigint      not null comment '上传该视频的创作者编号',  -- 创作者唯一标识，必填
    video_type     varchar(16) null     comment '视频内容类型（普通/广告/未知）',  -- 取值如 NORMAL 或 AD
    upload_dt      varchar(16) null     comment '视频上传日期（年-月-日）',  -- 格式如 YYYY-MM-DD
    upload_type    varchar(32) null     comment '视频上传来源方式',  -- 如长视频导入/网页端上传等
    visible_status double      null     comment '视频当前可见状态码',
    video_duration double      null     comment '视频总时长（毫秒）',  -- 原始数据约有 3.15% 缺失
    server_width   double      null     comment '画面宽度（像素）',
    server_height  double      null     comment '画面高度（像素）',
    music_id       bigint      null     comment '背景音乐编号',  -- 配乐唯一标识，允许为空
    music_type     double      null     comment '背景音乐类型编号',  -- 原始数据约有 2.68% 缺失
    tag            varchar(64) null     comment '逗号分隔的多个内容标签编号',  -- 如“20,43”，直接连表会使行数翻倍
    primary key (video_id),
    index idx_video_author (author_id),
    index idx_video_type (video_type, upload_type)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='视频基础属性档案表';

/* 表 3：视频历史累计表现表（7,583 个视频，记录近期累计曝光、完播与互动次数） */
create table if not exists dim_video_statistic (
    video_id                 bigint not null comment '视频唯一编号（主键）',  -- 对应视频基础表主键
    counts                   double null     comment '采样统计周期内记录次数',
    show_cnt                 double null     comment '历史累计展示次数',
    show_user_num            double null     comment '历史累计看到过该视频的人数',  -- 去重曝光人数
    play_cnt                 double null     comment '历史累计点击播放次数',
    play_user_num            double null     comment '历史累计播放人数',  -- 去重播放人数
    play_duration            double null     comment '历史累计播放总时长',
    complete_play_cnt        double null     comment '历史累计完整播完次数',
    complete_play_user_num   double null     comment '历史累计完播人数',  -- 去重完播人数
    valid_play_cnt           double null     comment '历史累计有效播放次数',
    valid_play_user_num      double null     comment '历史累计有效播放人数',  -- 去重有效播放人数
    long_time_play_cnt       double null     comment '历史累计长时播放次数',
    long_time_play_user_num  double null     comment '历史累计长时播放人数',  -- 去重长时观看人数
    short_time_play_cnt      double null     comment '历史累计短时划走次数',
    short_time_play_user_num double null     comment '历史累计短时划走人数',  -- 去重短时划走人数
    play_progress            double null     comment '历史平均播放进度百分比',
    comment_stay_duration    double null     comment '历史评论区累计停留时长',
    like_cnt                 double null     comment '历史累计点赞数',
    like_user_num            double null     comment '历史累计点赞人数',  -- 去重点赞人数
    click_like_cnt           double null     comment '历史单击点赞按钮次数',
    double_click_cnt         double null     comment '历史双击屏幕点赞次数',
    cancel_like_cnt          double null     comment '历史取消点赞次数',
    cancel_like_user_num     double null     comment '历史取消点赞人数',  -- 去重取消点赞人数
    comment_cnt              double null     comment '历史累计评论条数',
    comment_user_num         double null     comment '历史累计评论人数',  -- 去重评论人数
    direct_comment_cnt       double null     comment '历史直接评论条数',
    reply_comment_cnt        double null     comment '历史回复他人评论条数',
    delete_comment_cnt       double null     comment '历史删除评论条数',
    delete_comment_user_num  double null     comment '历史删除评论人数',  -- 去重删评人数
    comment_like_cnt         double null     comment '历史评论获赞次数',
    comment_like_user_num    double null     comment '历史评论获赞人数',
    follow_cnt               double null     comment '历史看完后关注作者次数',
    follow_user_num          double null     comment '历史看完后关注作者人数',  -- 去重关注人数
    cancel_follow_cnt        double null     comment '历史取消关注次数',
    cancel_follow_user_num   double null     comment '历史取消关注人数',  -- 去重取关人数
    share_cnt                double null     comment '历史分享次数',
    share_user_num           double null     comment '历史分享人数',  -- 去重分享人数
    download_cnt             double null     comment '历史保存到本地次数',
    download_user_num        double null     comment '历史下载人数',  -- 去重下载人数
    report_cnt               double null     comment '历史被举报次数',
    report_user_num          double null     comment '历史举报人数',  -- 去重举报人数
    reduce_similar_cnt       double null     comment '历史点击“减少类似推荐”次数',
    reduce_similar_user_num  double null     comment '历史点击“减少类似推荐”人数',  -- 去重负反馈人数
    collect_cnt              double null     comment '历史收藏次数',
    collect_user_num         double null     comment '历史收藏人数',  -- 去重收藏人数
    cancel_collect_cnt       double null     comment '历史取消收藏次数',
    cancel_collect_user_num  double null     comment '历史取消收藏人数',  -- 去重取消收藏人数
    direct_comment_user_num  double null     comment '历史直接评论人数',  -- 去重直接评论人数
    reply_comment_user_num   double null     comment '历史回复评论人数',  -- 去重回复评论人数
    share_all_cnt            double null     comment '历史站内外全渠道分享次数',
    share_all_user_num       double null     comment '历史全渠道分享人数',  -- 去重全渠道分享人数
    outsite_share_all_cnt    double null     comment '历史分享到站外微信QQ等次数',
    primary key (video_id)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='视频历史累计互动表现表';

/* 表 4：视频标签一对多拆分中间表（先拆开存放，避免直接连表导致观看数据翻倍） */
create table if not exists dim_video_tag_bridge (
    video_id bigint      not null comment '视频唯一编号',  -- 视频编号
    tag_id   varchar(16) not null comment '拆分出的单个内容标签编号',  -- 单个纯数字标签编号
    tag_pos  int         not null comment '标签排列顺序（第1个视为主标签）',  -- 1 代表最主要的内容分类
    primary key (video_id, tag_id),  -- 用“视频+标签”联合主键防止同一标签重复插入
    index idx_tag_bridge_tag (tag_id)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='视频标签规范化拆分中间表';

/* 表 5：实验前常规推荐流观看记录表（2022-04-09 至 2022-04-21，共 1,141,112 条） */
create table if not exists fact_log_standard_pre (
    log_id            bigint auto_increment not null comment '系统自增记录编号',  -- 每一行日志的唯一序号
    user_id           bigint  not null comment '观看视频的用户编号',  -- 关联用户档案表
    video_id          bigint  not null comment '被展示的视频编号',  -- 关联视频基础表
    date              int     not null comment '观看日期（8位整数 YYYYMMDD）',  -- 如 20220409
    hourmin           int     not null comment '观看时分（HHMM）',  -- 如 1430 代表 14 点 30 分
    time_ms           bigint  not null comment '精确到毫秒的交互时间戳',  -- 发生观看行为的具体毫秒时刻
    is_click          tinyint not null comment '是否点击播放（0=未点，1=点击）',  -- 用户是否点开观看
    is_like           tinyint not null comment '是否点赞（0/1）',  -- 是否点击喜欢
    is_follow         tinyint not null comment '是否关注作者（0/1）',  -- 是否点击关注
    is_comment        tinyint not null comment '是否发表评论（0/1）',  -- 是否参与评论
    is_forward        tinyint not null comment '是否转发分享（0/1）',  -- 是否转发给他人
    is_hate           tinyint not null comment '是否点击不喜欢（0/1）',  -- 用户负反馈信号
    long_view         tinyint not null comment '是否完整或长时观看（0/1）',  -- 平台认定的高质量长播标记
    play_time_ms      bigint  not null comment '实际停留观看时长（毫秒）',  -- 原始存在少量挂机超大值
    duration_ms       bigint  not null comment '当时记录的视频总时长（毫秒）',  -- 部分图文记录为 0
    profile_stay_time bigint  not null comment '在作者主页停留时长（毫秒）',  -- 点进主页看了多久
    comment_stay_time bigint  not null comment '在评论区停留时长（毫秒）',  -- 浏览评论花了多久
    is_profile_enter  tinyint not null comment '是否点击进入作者主页（0/1）',  -- 1 表示点进了个人主页
    is_rand           tinyint not null comment '是否随机展示（0=常规推荐，1=随机）',  -- 本表全为 0
    tab               int     not null comment '页面入口编号（0~14，1为主推荐页）',  -- 区分发现页、同城页、关注页等
    primary key (log_id),
    index idx_std_pre_date_tab (date, tab),  -- 按日期和入口建立联合索引，加速趋势查询
    index idx_std_pre_user (user_id),
    index idx_std_pre_video (video_id)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='实验前常规推荐流观看明细表';

/* 表 6：实验期常规推荐流观看记录表（2022-04-22 至 2022-05-08，共 295,497 条） */
create table if not exists fact_log_standard_exp (
    log_id            bigint auto_increment not null comment '系统自增记录编号',  -- 自增流水主键
    user_id           bigint  not null comment '观看视频的用户编号',  -- 关联用户档案表
    video_id          bigint  not null comment '被展示的视频编号',  -- 关联视频基础表
    date              int     not null comment '观看日期（8位整数 YYYYMMDD）',  -- 如 20220422
    hourmin           int     not null comment '观看时分（HHMM）',  -- 小时分钟编码
    time_ms           bigint  not null comment '精确到毫秒的交互时间戳',  -- 交互时间点
    is_click          tinyint not null comment '是否点击播放（0/1）',  -- 有效播放标记
    is_like           tinyint not null comment '是否点赞（0/1）',  -- 正向点赞反馈
    is_follow         tinyint not null comment '是否关注作者（0/1）',  -- 转化关注标记
    is_comment        tinyint not null comment '是否发表评论（0/1）',  -- 参与评论标记
    is_forward        tinyint not null comment '是否转发分享（0/1）',  -- 分享传播标记
    is_hate           tinyint not null comment '是否点击不喜欢（0/1）',  -- 负反馈标记
    long_view         tinyint not null comment '是否完整或长时观看（0/1）',  -- 长播达标标记
    play_time_ms      bigint  not null comment '实际停留观看时长（毫秒）',  -- 实际观看毫秒数
    duration_ms       bigint  not null comment '当时记录的视频总时长（毫秒）',  -- 视频自身时长毫秒数
    profile_stay_time bigint  not null comment '在作者主页停留时长（毫秒）',  -- 作者主页停留毫秒
    comment_stay_time bigint  not null comment '在评论区停留时长（毫秒）',  -- 评论区浏览毫秒
    is_profile_enter  tinyint not null comment '是否点击进入作者主页（0/1）',  -- 主页点击标记
    is_rand           tinyint not null comment '是否随机展示（0=常规推荐，1=随机）',  -- 本表全为 0
    tab               int     not null comment '页面入口编号（0~14，1为主推荐页）',  -- 分发入口编号
    primary key (log_id),
    index idx_std_exp_date_tab (date, tab),  -- 按日期和入口建索引
    index idx_std_exp_user (user_id),
    index idx_std_exp_video (video_id)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='实验期常规推荐流观看明细表';

/* 表 7：实验期纯随机展示对照日志表（2022-04-22 至 2022-05-08，共 1,186,059 条） */
create table if not exists fact_log_random_exp (  -- 若实验期随机对照表不存在则创建
    log_id            bigint auto_increment not null comment '系统自增记录编号',  -- 自增流水主键
    user_id           bigint  not null comment '观看视频的用户编号',  -- 关联用户档案表
    video_id          bigint  not null comment '被展示的视频编号',  -- 关联视频基础表
    date              int     not null comment '观看日期（8位整数 YYYYMMDD）',  -- 如 20220422
    hourmin           int     not null comment '观看时分（HHMM）',  -- 小时分钟编码
    time_ms           bigint  not null comment '精确到毫秒的交互时间戳',  -- 交互时间点
    is_click          tinyint not null comment '是否点击播放（0/1）',  -- 有效播放标记
    is_like           tinyint not null comment '是否点赞（0/1）',  -- 正向点赞反馈
    is_follow         tinyint not null comment '是否关注作者（0/1）',  -- 转化关注标记
    is_comment        tinyint not null comment '是否发表评论（0/1）',  -- 参与评论标记
    is_forward        tinyint not null comment '是否转发分享（0/1）',  -- 分享传播标记
    is_hate           tinyint not null comment '是否点击不喜欢（0/1）',  -- 负反馈标记
    long_view         tinyint not null comment '是否完整或长时观看（0/1）',  -- 长播达标标记
    play_time_ms      bigint  not null comment '实际停留观看时长（毫秒）',  -- 实际观看毫秒数
    duration_ms       bigint  not null comment '当时记录的视频总时长（毫秒）',  -- 视频自身时长毫秒数
    profile_stay_time bigint  not null comment '在作者主页停留时长（毫秒）',  -- 作者主页停留毫秒
    comment_stay_time bigint  not null comment '在评论区停留时长（毫秒）',  -- 评论区浏览毫秒
    is_profile_enter  tinyint not null comment '是否点击进入作者主页（0/1）',  -- 主页点击标记
    is_rand           tinyint not null comment '是否随机展示（1=不带偏见的随机展示）',-- 本表全为 1
    tab               int     not null comment '页面入口编号（约99.3%集中在主推荐页1）',-- 入口编号
    primary key (log_id),
    index idx_rand_exp_date_tab (date, tab),  -- 按日期和入口建索引
    index idx_rand_exp_user (user_id),
    index idx_rand_exp_video (video_id)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='实验期随机对照展示观看明细表';

/* 表 8：Python 展示机会纠偏评分与长尾潜力分层回写表 */
create table if not exists kuairand_video_ips_scores (  -- 若纠偏评分回写表不存在则创建
    video_id                 bigint        not null comment '视频唯一编号（主键）',  -- 唯一视频标识
    std_exp_cnt              int           not null comment '主推荐页常规推荐展示次数',  -- 实验期 Tab1 常规展示次数
    rand_exp_cnt             int           not null comment '主推荐页随机展示次数',  -- 实验期 Tab1 随机展示次数
    propensity_score         decimal(10,6) not null comment '系统常规推荐选中该视频的概率',  -- 常规展示占比的平滑估计值
    ips_long_view_rate       decimal(8,4)  not null comment '按展示机会纠偏后的真实长播率',  -- 去掉系统偏心后的真实完播水平
    unbiased_play_s          decimal(8,2)  not null comment '随机展示下平均有效播放秒数',  -- 无偏筛选下的平均观看秒数
    unbiased_hate_rate       decimal(8,4)  not null comment '随机展示下用户点不喜欢比例',  -- 无偏筛选下的反感比例
    multi_obj_utility_score  decimal(10,4) not null comment '兼顾点击、长播与低反感的综合分',-- 越高代表越值得优先分配流量
    supply_tier              varchar(32)   not null comment '内容扶植分层归类名称',  -- 如“低展示高完播潜力视频”
    primary key (video_id),
    index idx_ips_tier (supply_tier)
) engine=innodb
  default charset=utf8mb4
  collate=utf8mb4_unicode_ci
  comment='展示机会纠偏与长尾潜力视频评分结果表';
