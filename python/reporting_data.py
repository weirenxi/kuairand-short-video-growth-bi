# -*- coding: utf-8 -*-
"""补充分析工作簿中的中文展示列，并在校验后替换文件。"""

import csv
import re
from pathlib import Path

import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
_STRIP_NUM_PREFIX = "__STRIP_NUM__"

_STRIP_NUM_SEC = "__STRIP_NUM_SEC__"

DISP_COL_SPECS: dict[tuple[str, str], dict[str, str] | str] = {
    ("bi_multitask_corr_profile", "section_type"): _STRIP_NUM_PREFIX,
    ("bi_comment_stay_depth", "stay_tier"): {
        "未看评论区(0秒)": "未看评论区(0秒)",
        "浅扫评论区(1-5秒)": "简略浏览评论区(1至5秒)",
        "细读评论区(5-20秒)": "仔细阅读评论区(5至20秒)",
        "深逛评论区(>=20秒)": "深度浏览评论区(20秒及以上)",
    },
    ("bi_long_view_drivers", "factor_cn"): {
        "账号注册时长 (对数尺度)": "账号注册时长",
    },
    ("bi_filter_bubble_diversity", "section"): {
        "1_信息茧房熵值": "用户浏览题材多样性",
        "2_破圈新标签表现": "新兴趣标签表现",
        "3_多样性留存回报": "多样性留存回报",
    },
    ("bi_filter_bubble_diversity", "stream_or_tier"): {
        "人均标签种类/香农熵": "人均浏览题材种类与分散度",
        "熟悉主标签(前期曾看)": "熟悉主标签(前期曾看)",
        "破圈新标签(前期未见)": "前期未看过的新标签",
        "1_窄兴趣(低多样性)": "窄兴趣(低多样性)",
        "2_均衡兴趣(中多样性)": "均衡兴趣(中多样性)",
        "3_宽兴趣(高多样性)": "宽兴趣(高多样性)",
    },
    ("bi_filter_bubble_diversity", "group_label"): {
        "常规推荐流(tab=1)": "主推荐页常规流",
        "纯随机对照流(tab=1)": "主推荐页随机流",
    },
    ("exp_tab1_by_user_tier", "active_tier_cn"): _STRIP_NUM_PREFIX,
    ("bi_user_retention", "group_name"): _STRIP_NUM_PREFIX,
    ("bi_kpi_summary", "log_period"): _STRIP_NUM_PREFIX,
    ("bi_engagement_funnel", "stage_name"): _STRIP_NUM_PREFIX,
    ("bi_model_benchmark", "eval_set"): _STRIP_NUM_PREFIX,
    ("bi_impact_sizing", "scenario"): _STRIP_NUM_PREFIX,
    ("bi_impact_sizing", "lever_name"): _STRIP_NUM_PREFIX,
    ("bi_rerank_tradeoff", "policy_name"): _STRIP_NUM_PREFIX,
    ("bi_creator_supply_tiers", "author_tier"): {
        "1_Top 50 头部作者": "头部前50作者",
        "2_Top 51-200 腰部作者": "腰部51至200作者",
        "3_Top 201-1000 成长作者": "成长201至1000作者",
        "4_1000名以后长尾作者": "低曝光1000名以后作者",
    },
    ("bi_video_gems", "upload_type"): {
        "Kmovie": "快影剪辑",
        "Web": "网页上传",
        "ShortImport": "短视频导入",
        "LongImport": "长视频导入",
        "ShareFromOtherApp": "外部应用分享",
        "LongPicture": "长图视频",
        "UNKNOWN": "未知来源",
    },
    ("bi_upload_type_clickbait", "upload_type"): {
        "Kmovie": "快影剪辑",
        "Web": "网页上传",
        "ShortImport": "短视频导入",
        "LongImport": "长视频导入",
        "ShareFromOtherApp": "外部应用分享",
        "LongPicture": "长图视频",
        "UNKNOWN": "未知来源",
    },
    ("bi_video_gems", "duration_bucket"): {
        "1_极短视频(<=10s)": "极短视频(10秒内)",
        "2_短视频(10-20s)": "短视频(10至20秒)",
        "3_中短视频(20-35s)": "中短视频(20至35秒)",
        "4_黄金叙事(35-60s)": "中长叙事(35至60秒)",
        "5_中长视频(60-120s)": "中长视频(60至120秒)",
        "6_长视频(>120s)": "长视频(120秒以上)",
        "0_图文或未知时长": "图文或未知时长",
    },
    ("bi_duration_buckets", "duration_bucket"): {
        "1_极短视频(<=10s)": "极短视频(10秒内)",
        "2_短视频(10-20s)": "短视频(10至20秒)",
        "3_中短视频(20-35s)": "中短视频(20至35秒)",
        "4_黄金叙事(35-60s)": "中长叙事(35至60秒)",
        "5_中长视频(60-120s)": "中长视频(60至120秒)",
        "6_长视频(>120s)": "长视频(120秒以上)",
        "0_图文或未知时长": "图文或未知时长",
    },
    ("bi_video_gems", "primary_tag"): {"unknown": "未分类标签"},
    ("exp_tab1_normal_vs_ad", "video_type"): {
        "AD": "商业广告",
        "NORMAL": "普通内容",
        "UNKNOWN": "未标注类型",
    },
    ("exp_tab1_normal_vs_ad", "policy_arm"): {
        "Standard_推荐流(tab=1)": "主推荐页常规流",
        "Random_随机流(tab=1)": "主推荐页随机流",
    },
    ("bi_ope_debias_benchmark", "eval_stage"): {
        "1_纯随机无偏基准(真实内容底盘)": "纯随机无偏基准",
        "2_SNIPS逆倾向纠偏(剔除热门集中偏差)": "剔除热门偏差真实均值",
        "3_常规推荐表观均值(含热门倾斜)": "常规推荐直接统计均值",
    },
}


def _resolve_disp_mapping(
    tname: str, src_col: str, spec: dict[str, str] | str
) -> dict[str, str]:
    csv_path = PROJECT_ROOT / "data" / "processed" / f"{tname}.csv"
    uniq: list[str] = []
    if csv_path.exists():
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                v = row.get(src_col, "")
                if v and v not in uniq:
                    uniq.append(v)
    if spec == _STRIP_NUM_PREFIX:
        mapping = {v: re.sub(r"^\d+_", "", v) for v in uniq}
    elif spec == _STRIP_NUM_SEC:
        mapping = {v: re.sub(r"^\d+_", "", v).replace("s)", "秒)") for v in uniq}
    else:
        mapping = dict(spec)
    if uniq:
        mapped_vals = [mapping.get(v, v) for v in uniq]
        assert len(mapped_vals) == len(set(mapped_vals)), (
            f"Non-bijective disp mapping: {tname}.{src_col}"
        )
    return mapping


def _sync_disp_columns_to_excel(
    wb: openpyxl.Workbook,
    sheet_name: str,
    tname: str,
    disp_entries: list[tuple[str, dict[str, str] | str]],
) -> None:
    """将展示列幂等写入对应 Excel 工作表，保障语义模型与工作簿表头一致。"""
    if not disp_entries or sheet_name not in wb.sheetnames:
        return
    ws = wb[sheet_name]
    hdrs = [
        str(ws.cell(1, c).value) if ws.cell(1, c).value is not None else ""
        for c in range(1, ws.max_column + 1)
    ]
    for src_col, spec in disp_entries:
        if src_col not in hdrs:
            continue
        disp_col = f"{src_col}_disp"
        mapping = _resolve_disp_mapping(tname, src_col, spec)
        src_idx = hdrs.index(src_col) + 1
        if disp_col in hdrs:
            disp_idx = hdrs.index(disp_col) + 1
        else:
            disp_idx = len(hdrs) + 1
            ws.cell(1, disp_idx, disp_col)
            hdrs.append(disp_col)
        for r in range(2, ws.max_row + 1):
            raw = ws.cell(r, src_idx).value
            if raw is None:
                ws.cell(r, disp_idx, "")
            else:
                s = str(raw)
                ws.cell(r, disp_idx, mapping.get(s, s))


def save_reporting_pack(workbook, target: Path) -> None:
    """在同一磁盘完成写入和校验后替换报表，避免中断损坏上次交付。"""
    import tempfile
    import zipfile

    # Windows 需要先关闭临时文件句柄，再让 openpyxl 写入。
    with tempfile.NamedTemporaryFile(
        dir=target.parent, suffix=".xlsx", delete=False
    ) as handle:
        pending = Path(handle.name)
    try:
        workbook.save(pending)
        with zipfile.ZipFile(pending) as archive:
            if archive.testzip() or "xl/workbook.xml" not in archive.namelist():
                raise ValueError("工作簿校验失败，保留旧版报表")
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


SHEETS = {}


def main() -> None:
    """检查各表是否齐全，补充展示字段后原子替换工作簿。"""
    target = PROCESSED_DIR / "kuairand_bi_reporting_pack.xlsx"
    workbook = openpyxl.load_workbook(target)
    try:
        for table in sorted({name for name, column in DISP_COL_SPECS}):
            sheet = SHEETS.get(table, table)
            if sheet not in workbook.sheetnames:
                raise ValueError(f"缺少工作表 {sheet}")
            entries = [
                (column, spec)
                for (name, column), spec in DISP_COL_SPECS.items()
                if name == table
            ]
            _sync_disp_columns_to_excel(workbook, sheet, table, entries)
        save_reporting_pack(workbook, target)
    finally:
        workbook.close()


if __name__ == "__main__":
    main()
