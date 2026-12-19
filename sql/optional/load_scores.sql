-- 在同一个新连接中完整执行。先运行 python/run_all.py，再替换下方文件路径。
-- 仅用于配套公开样本。行数、主键覆盖、导入告警或总量异常时保留旧评分。
use kuairand_short_video;
set names utf8mb4;
drop temporary table if exists incoming_scores;
create temporary table incoming_scores like kuairand_video_ips_scores;
load data infile '/path/to/kuairand-short-video-growth-bi/data/processed/kuairand_video_ips_scores.csv'
into table incoming_scores
character set utf8mb4
fields terminated by ',' optionally enclosed by '"'
lines terminated by '\n'
ignore 1 lines
(video_id, std_exp_cnt, rand_exp_cnt, propensity_score, ips_long_view_rate, unbiased_play_s, unbiased_hate_rate, multi_obj_utility_score, @tier)
set supply_tier = trim(trailing '\r' from @tier);
get diagnostics @issues = number;

-- 维表主键和临时表主键均唯一，检查全部评分都能找到对应实体。
select @issues = 0 and count(*) = 7583 and count(d.video_id) = 7583
       and sum(s.std_exp_cnt) = 223513 and sum(s.rand_exp_cnt) = 1178025
       and min(char_length(trim(s.supply_tier))) > 0
into @ready
from incoming_scores s left join dim_video_basic d on d.video_id = s.video_id;

-- 只在校验通过时更新项目专用的派生表。请勿在业务生产表上运行。
start transaction;
delete from kuairand_video_ips_scores where @ready = 1 and video_id >= 0;
insert into kuairand_video_ips_scores select * from incoming_scores where @ready = 1;
commit;
select @ready as loaded, @issues as import_issues, count(*) as score_rows,
       sum(std_exp_cnt) as std_exp_cnt, sum(rand_exp_cnt) as rand_exp_cnt
from kuairand_video_ips_scores;
drop temporary table incoming_scores;
