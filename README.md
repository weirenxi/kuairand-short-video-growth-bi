# 快手短视频内容生态与推荐偏差分析

[一页简报](assets/executive_summary.pdf) · [分析报告](docs/business_report.md) · [数据说明](data/README.md) · [指标字典](data/metric_dictionary.md) · [Power BI 报表](powerbi/kuairand_shortvideo_bi.pbix)

## 一、核心经营结论

**建议保留现有排序，单独试验低曝光视频的探索位。**

同期 1 号入口常规流与随机流长播率分别为 35.16% 和 8.53%。两组曝光构成不同，26.63 个百分点的差距不能直接当作策略收益。

---

## 二、数据来源与分析范围

**数据范围**　KuaiRand-Pure 的 6 张原始表覆盖 2022 年 4 月 9 日至 5 月 8 日的 2,622,668 次曝光，涉及 27,285 名用户、7,583 条视频和 15 个页面入口。

**分析方法**　用 MySQL 将实验期两种流量限定在同一入口。用 Python 比较共同视频池中的长播率，调整曝光权重，再分别评价整体排序和同一用户内的排序。

**复核依据**　[SQL 明细口径](sql/05_exposure_bias_and_ab_aligned.sql) · [分析代码](python/05_multitask_rerank_and_impact_sizing.py) · 结果表 `data/processed/bi_model_benchmark.csv`

---

## 三、关键分析结果

**曝光偏差**　同一入口的两类流量面向不同的内容组合。评估探索位时，需保持用户分组和基础排序一致。

![曝光偏差](assets/fig04_tab1_exposure_bias_ab.png)

**模型验证**　随机曝光样本中，整体 AUC 从 0.5904 升至 0.6791，用户内 GAUC 从 0.5970 降至 0.5671。模型更难为同一用户排出合适的顺序。

![模型验证](assets/fig09_timesplit_model_validation.png)

**流量分配**　总曝光量固定时，新增探索位会挤占常规推荐。按活跃度比较长播率，同时核对每万次曝光的负反馈数。

![流量分配](assets/fig11_traffic_reallocation_impact.png)

---

## 四、业务决策与试点方案

**推荐探索位**　建议由推荐算法、内容运营共同评估。以下为拟议试点，尚未上线。

```mermaid
flowchart LR
    A["核对入口与曝光构成"] --> B["评估用户内排序"] --> C["试验低曝光内容分发"] --> D["评估探索位去留"]
```

**决策依据**　主推荐页需要为同一用户选出合适的视频。用户内排序表现下降时，先固定主排序，仅验证探索位的增量。

**验证与回退条件**　推荐团队固定排序模型，按用户随机分组。比较长播率、每万次曝光负反馈数和次日留存率。若长播率未改善或体验指标越过预设阈值，撤回探索位。

[查看方案对比](docs/business_report.md#探索位与主排序的选择) · [查看试点分组、指标与复盘规则](docs/business_report.md#试点复盘记录)

---

## 五、项目目录与分析流程

```text
├── assets/    分析图表与管理层简报
├── data/      数据说明、指标字典与复算规则
├── docs/      正式报告与交互看板
├── powerbi/   PBIX 报表与刷新说明
├── python/    数据处理、建模与工作簿导出
└── sql/       建表、清洗与业务查询
```

[查看数据流与核验节点](assets/analysis_flow.svg)

---

## 六、查看与复现

**查看结果**　下载仓库后，用浏览器打开 [交互看板](docs/index.html)，或在 Power BI Desktop 中打开 [PBIX 报表](powerbi/kuairand_shortvideo_bi.pbix)。查看已有结果无需安装 Python 或 MySQL。

**重新计算**　按[数据说明](data/README.md)准备 6 份 CSV，放入 `data/raw/`。在项目根目录运行以下命令。

```bash
python -m pip install -r requirements.txt
python python/run_all.py --check-only
python python/run_all.py
```

结果写入 `data/processed/`。按[报表说明](powerbi/README.md)刷新工作簿连接。图表、简报和网页保留发布时的分析结果。

**MySQL 8.4（可选）**　在独立数据库中执行，先核对导入路径和已有表。按编号执行 01 至 11。更新视频评分时，先运行 Python，再执行 `sql/optional/load_scores.sql`。

### 数据与许可

代码与文档采用 [MIT License](LICENSE)。分析使用 KuaiRand-Pure 公开数据，使用条件见[数据说明](data/README.md)。试点方案与情景测算均基于历史样本，实际效果需经线上验证。
