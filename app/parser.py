import io
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pdfplumber
import pymupdf

from app.normalizer import (
    clean_keep_spaces,
    clean_text,
    compute_maturity_status,
    estimate_end_date,
    make_fingerprint,
    normalize_fund_source,
    normalize_institution,
    normalize_product_type,
    normalize_risk_level,
    parse_amount_wan,
    parse_date_range,
    parse_explicit_risk_level,
    parse_income_wan,
    parse_single_date,
    parse_yield_rate,
)


# 表格列语义映射词典（顺序即匹配优先级）
COLUMN_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("seq", ("序号", "编号")),
    ("entrusting_party", ("委托方", "认购方", "购买方", "实施主体", "投资主体", "委托人", "购买主体", "子公司名称", "公司名称")),
    ("institution", ("受托方", "受托人", "受托机构", "签约方", "签约对象", "签约机构", "签约银行", "发行主体", "发行机构", "发行方", "发行人", "合作机构", "合作方", "理财机构", "理财银行", "金融机构", "银行名称", "存款银行", "存放银行", "存放机构", "开户银行", "开户行", "存款机构", "销售机构", "代销机构", "机构名称", "资产管理人", "托管人", "管理人", "交易对手")),
    ("product_name", ("产品名称", "理财产品名称", "投资产品名称", "存款产品", "产品简称", "理财品种", "现金管理产品", "名称")),
    ("risk_level", ("产品风险等级", "产品风险评级", "内部风险评级", "风险等级", "风险评级", "风险评定", "风险水平", "风险级别")),
    ("product_type", ("产品类型", "收益类型", "产品品种", "投资类型", "理财类型", "保本类型", "产品类别", "类型")),
    ("actual_income", ("实际收益", "实际损益", "获得收益", "已获收益", "实现收益", "投资收益", "理财收益", "到期收益", "收益金额", "实际获得收益", "利息收入", "实际利息")),
    ("unredeemed", ("逾期未收回", "未到期金额", "尚未收回", "未收回本金", "未收回金额", "期末余额")),
    ("redeem_amount", ("到期赎回情况本金", "赎回本金金额", "收回本金金额", "赎回金额", "收回本金", "赎回本金", "到期收回金额", "已收回本金", "收回金额")),
    ("amount", ("认购金额", "购买金额", "投资金额", "委托金额", "理财金额", "产品金额", "本金", "存款金额", "现金管理金额", "交易金额", "发生额", "金额", "规模")),
    ("actual_yield", ("实际年化", "实际收益率", "实际利率")),
    ("yield_rate", ("年化收益率", "预计年收益率", "预期年化", "预计年化", "预期收益", "预计收益", "收益率", "年收益率", "年化利率", "利率", "业绩比较基准", "基准收益")),
    ("start_date", ("起息日", "起算日", "起始日", "开始日", "起始时间", "开始时间", "委托认购日", "认购（起息）", "认购(起息)", "购买日", "认购日", "成立日", "存入日", "交易日", "买入日", "投资日期", "委托理财起始", "理财起始", "生效日", "协议生效", "计息日", "投资起始", "起息时间", "购买时间")),
    ("end_date", ("到期日", "到息日", "终止日", "结束日", "终止时间", "到期时间", "赎回日", "赎回时间", "收回日", "到账日", "委托理财终止", "投资到期")),
    ("date_range", ("起止日", "起止时间", "投资期限", "理财期限", "产品期限", "存续期", "存款期限", "收益计算天数", "计息天数", "投资天数", "实际理财天数", "理财天数", "期限")),
    ("fund_source", ("资金来源", "资金类型", "资金性质")),
    ("is_redeemed", ("是否赎回", "赎回情况", "本金收回情况", "本金及收益收回", "是否到期", "到期状态", "进展情况", "履约情况", "当前状态", "是否收回")),
    ("relation", ("关联关系", "关联交易")),
    ("remark", ("备注",)),
]

# 明确非理财产品表的列特征（募投项目表、专户信息表、审议表）
REJECT_TABLE_HEADERS = (
    "项目投资总额",
    "承诺投资总额",
    "拟投入募集资金",
    "募集资金承诺投资",
    "拟使用募集资金金额",
    "项目名称",
    "银行账号",
    "银行帐号",
    "专户账号",
    "专户帐号",
    "账户状态",
    "募集资金专户",
    "专户存储",
    "专户余额",
    "募投项目",
    "发行名称",
    "募集资金到账时间",
    "股东名称",
    "持股比例",
    "现金管理类型",  # 上交所12个月按类型聚合表（不含受托银行/产品明细）
)

# 精准的12个月/历史滚动汇总表章节正则（排除“使用期限不超过12个月”之类的授权语句）
SUMMARY_12M_REGEXES = (
    r"(?:最近|前|过去|近)(?:十二|12)个月",
    r"(?:十二|12)个月内.*(?:使用|进行|购买|现金管理|委托理财)",
    r"截至本公告.*(?:尚未到期|未到期|已到期|累计|前十二个月|最近十二个月|委托理财情况|现金管理情况)",
    r"尚未到期.*(?:理财|现金管理|存款)",
    r"未到期.*(?:理财|现金管理)",
    r"(?:未到期|尚未到期)余额",
    r"自.*决议.*(?:已到期|尚未到期|累计)",
    r"(?:此前|前期|历史).*(?:未到期|已到期|购买.*汇总|现金管理汇总)",
)

REDEEM_SECTION_HINTS = (
    r"到期赎回",
    r"到期收回",
    r"到期兑付",
    r"到期归还",
    r"赎回情况",
    r"赎回明细",
    r"收回情况",
    r"本次赎回",
    r"前期购买.*到期",
    r"现金管理产品到期",
    r"理财产品到期",
    r"产品赎回",
)

TOTAL_ROW_KEYWORDS = ("合计", "总计", "小计", "汇总", "累计", "共计")


def _is_total_row_label(label: str) -> bool:
    """
    精准判断单元格是否是真正的“合计/小计/汇总/总计”行标签，
    绝不误杀“中国工商银行区间累计型法人人民币结构性存款”等名称含“累计”的真实金融产品！
    """
    s = clean_text(label)
    if not s:
        return False
    if len(s) > 14:
        return False
    if any(w in s for w in ("存款", "存单", "理财", "银行", "证券", "信托", "基金", "产品", "区间累计", "累计型")):
        return False
    if s in TOTAL_ROW_KEYWORDS or any(s.startswith(k) for k in ("合计", "总计", "小计", "汇总", "共计", "以上合计", "累计投入", "累计购买", "累计金额", "累计理财", "累计现金")):
        return True
    if re.fullmatch(r"(?:以上)?(?:合计|总计|小计|汇总|共计|累计)[：:（(]?[^）)]*[）)]?", s):
        return True
    return False


def _strip_empty_columns(rows: List[List[str]]) -> List[List[str]]:
    """剔除整张表中全为空白的幽灵列（如正海磁材等 PDF 表格合并单元格产生的空列），恢复跨页表对齐"""
    if not rows:
        return rows
    ncols = max(len(r) for r in rows)
    keep = [
        ci for ci in range(ncols)
        if any(ci < len(r) and clean_text(r[ci]) for r in rows)
    ]
    if not keep or len(keep) == ncols:
        return rows
    return [[r[ci] if ci < len(r) else "" for ci in keep] for r in rows]


@dataclass
class ExtractedTable:
    page_idx: int
    y0: float
    y1: float
    rows: List[List[str]]
    section_heading: str
    context_above: str
    method: str


def _extract_company_full_name(first_pages_text: str, sec_name: str) -> str:
    """
    从 PDF 前两页抽取上市公司标准主体全称，例如：濮阳惠成电子材料股份有限公司
    """
    lines = [clean_text(line) for line in (first_pages_text or "").splitlines()[:30] if clean_text(line)]
    sec_core = re.sub(r"^(?:\*?ST|S\*ST|N|C|U|W|XD|XR|DR)+", "", clean_text(sec_name))

    candidates: List[Tuple[int, str]] = []
    # 把相邻两行也拼一下，防公司全称过长换行（如深圳高速公路集团股份有限公司）
    joined_lines = list(lines[:20]) + [lines[i] + lines[i + 1] for i in range(min(15, len(lines) - 1))]

    for idx, line in enumerate(joined_lines):
        if any(bad in line for bad in ("证券股份有限公司", "律师事务所", "会计师事务所", "核查意见")):
            continue
        for m in re.finditer(r"([\u4e00-\u9fa5A-Za-z（）()]{4,36}(?:集团股份有限公司|股份有限公司|集团有限责任公司|有限责任公司|有限公司|集团公司))", line):
            name = m.group(1)
            name = re.sub(r"^(?:根据|关于|公司|本公司|经|由|截至|编号[:：][A-Za-z0-9\-]+)", "", name)
            if len(name) < 6 or any(bad in name for bad in ("银行", "证券", "信托", "理财", "基金", "交易所", "董事会", "监会")):
                continue
            score = 0
            overlap = sum(1 for ch in set(sec_core) if ch in name)
            score += overlap * 10
            if idx < 8:
                score += 8
            if "股份" in name:
                score += 5
            if "（以下简称" in line and name in line:
                score += 6
            candidates.append((score, name))

    if candidates:
        candidates.sort(key=lambda x: (-x[0], len(x[1])))
        best_score, best_name = candidates[0]
        if best_score >= 15:
            return best_name
    return sec_name


def _is_heading_line(line: str) -> bool:
    s = clean_text(line)
    if not s or len(s) > 72:
        return False
    if re.match(r"^(?:[一二三四五六七八九十]+[、.．]|（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\)|\d+[、.．](?!\d))", s):
        return True
    if len(s) <= 48 and any(
        k in s
        for k in (
            "本次理财", "本次现金管理", "本次购买", "本次委托理财", "到期赎回", "到期收回",
            "最近十二个月", "前十二个月", "尚未到期", "已到期",
        )
    ):
        return True
    return False


def _extract_tables_pymupdf(pdf_bytes: bytes) -> Tuple[str, List[ExtractedTable]]:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    full_text_parts: List[str] = []
    tables_out: List[ExtractedTable] = []
    current_heading = ""

    try:
        for p_idx, page in enumerate(doc):
            page_text = page.get_text("text") or ""
            full_text_parts.append(page_text)

            blocks = page.get_text("blocks")
            text_lines: List[Tuple[float, float, str]] = []
            for b in blocks:
                if b[6] != 0:
                    continue
                by0, by1, btxt = b[1], b[3], b[4]
                for ln in btxt.splitlines():
                    ln_s = clean_keep_spaces(ln)
                    if ln_s:
                        text_lines.append((by0, by1, ln_s))
            text_lines.sort(key=lambda x: x[0])

            try:
                finder = page.find_tables()
                found = finder.tables if finder else []
            except Exception:
                found = []

            found_sorted = sorted(found, key=lambda t: t.bbox[1])
            line_cursor = 0
            for tb in found_sorted:
                ty0, ty1 = tb.bbox[1], tb.bbox[3]
                above_lines: List[str] = []
                while line_cursor < len(text_lines) and text_lines[line_cursor][0] < ty0 + 2:
                    ln_txt = text_lines[line_cursor][2]
                    if _is_heading_line(ln_txt):
                        current_heading = ln_txt
                    above_lines.append(ln_txt)
                    line_cursor += 1

                raw_rows = tb.extract() or []
                norm_rows = [
                    [clean_keep_spaces(c) if c is not None else "" for c in row]
                    for row in raw_rows
                ]
                norm_rows = [r for r in norm_rows if any(cell != "" for cell in r)]
                if len(norm_rows) >= 2 and _is_header_like_row(norm_rows[0]):
                    norm_rows = _strip_empty_columns(norm_rows)
                if not norm_rows:
                    continue

                context_above = " | ".join(above_lines[-4:])
                tables_out.append(
                    ExtractedTable(
                        page_idx=p_idx,
                        y0=ty0,
                        y1=ty1,
                        rows=norm_rows,
                        section_heading=current_heading,
                        context_above=context_above,
                        method="pymupdf_table",
                    )
                )

            while line_cursor < len(text_lines):
                ln_txt = text_lines[line_cursor][2]
                if _is_heading_line(ln_txt):
                    current_heading = ln_txt
                line_cursor += 1
    finally:
        doc.close()

    return ("\n".join(full_text_parts), tables_out)


def _extract_tables_pdfplumber(pdf_bytes: bytes) -> List[ExtractedTable]:
    tables_out: List[ExtractedTable] = []
    current_heading = ""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for p_idx, page in enumerate(pdf.pages):
            txt = page.extract_text() or ""
            for ln in txt.splitlines():
                if _is_heading_line(ln):
                    current_heading = clean_keep_spaces(ln)
            tbs = page.find_tables()
            for tb in sorted(tbs, key=lambda t: t.bbox[1]):
                raw_rows = tb.extract() or []
                norm_rows = [
                    [clean_keep_spaces(c) if c is not None else "" for c in row]
                    for row in raw_rows
                ]
                norm_rows = [r for r in norm_rows if any(c != "" for c in r)]
                if len(norm_rows) >= 2 and _is_header_like_row(norm_rows[0]):
                    norm_rows = _strip_empty_columns(norm_rows)
                if not norm_rows:
                    continue
                above_crop = page.crop((0, max(0, tb.bbox[1] - 130), page.width, tb.bbox[1]))
                above_raw = above_crop.extract_text() or ""
                for ln in above_raw.splitlines():
                    if _is_heading_line(ln):
                        current_heading = clean_keep_spaces(ln)
                tables_out.append(
                    ExtractedTable(
                        page_idx=p_idx,
                        y0=tb.bbox[1],
                        y1=tb.bbox[3],
                        rows=norm_rows,
                        section_heading=current_heading,
                        context_above=clean_keep_spaces(above_raw)[-200:],
                        method="pdfplumber_table",
                    )
                )
    return tables_out


def _map_header_columns(header_cells: List[str]) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    cleaned = [clean_text(h) for h in header_cells]
    for col_idx, h in enumerate(cleaned):
        if not h:
            continue
        # 若单列表头同时包含起止两类日期词（如“产品起始日-产品到期日”“起息日/到期日”“起息日至到期日”），直接映射为 date_range
        if (
            "date_range" not in mapping
            and any(k in h for k in ("起始", "起息", "起算", "开始", "认购日", "购买日"))
            and any(k in h for k in ("到期", "终止", "结束", "赎回日", "到息"))
        ):
            mapping["date_range"] = col_idx
            continue
        for field_name, keywords in COLUMN_PATTERNS:
            if field_name in mapping:
                continue
            if field_name == "actual_income" and ("预计" in h or "预期" in h):
                continue
            if field_name == "amount" and any(k in h for k in ("收益", "赎回", "收回", "未到期", "逾期")):
                continue
            if field_name == "amount" and "余额" in h and not any(
                k in h for k in ("购买金额", "认购金额", "投资金额", "委托金额", "理财金额", "产品金额", "存入金额", "投入金额")
            ):
                continue
            if field_name == "is_redeemed" and ("金额" in h or "本金金额" in h):
                continue
            if field_name == "yield_rate" and "实际" in h and "预期" not in h and "预计" not in h:
                continue
            if field_name == "product_name" and any(k in h for k in ("受托", "委托", "公司", "机构", "银行", "项目")):
                continue
            if field_name == "product_type" and any(k in h for k in ("资金", "关联")):
                continue
            if field_name == "date_range" and any(k in h for k in ("起息", "到期", "到息", "开始", "结束", "起始", "终止")):
                continue
            if field_name == "redeem_amount" and "赎回" in h and "本金" in h:
                mapping[field_name] = col_idx
                break
            if any(k in h for k in keywords):
                mapping[field_name] = col_idx
                break
    return mapping


def _is_header_like_row(row: List[str]) -> bool:
    joined = "".join(clean_text(c) for c in row)
    if not joined:
        return False
    # 数据行特征：含日期、金额数字、收益率数字、期限数字、或典型数据值（否/是/自有资金/募集资金/保本）
    if re.search(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}", joined):
        return False
    # 若任意单元格是纯数值/带千分位金额/百分比/期限（排除“12个月”表头描述），必为数据行而非表头
    for cell in row:
        c = clean_text(cell)
        if not c or "12个月" in c:
            continue
        if re.search(r"(?:^|\D)\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?:^|\D)\d+\.\d+%?|^\d+(?:天|个月|年|万元|亿元|元)$", c):
            return False
    # 只匹配真正的列标题关键词，避免“中国银行/保本浮动收益/自有资金/理财产品”等数据值误触发
    header_tokens = (
        "序号", "受托方", "受托人", "受托机构", "委托方", "签约方", "产品名称", "产品类型",
        "收益类型", "产品金额", "投资金额", "认购金额", "购买金额", "委托金额", "理财金额",
        "赎回金额", "金额（", "金额(", "预计年化", "预期年化", "年化收益率", "预计年收益率",
        "实际收益", "起息日", "到期日", "到息日", "起始日", "终止日", "产品期限", "资金来源",
        "关联交易", "关联关系", "是否赎回", "本金收回情况", "投资方向", "风险等级", "风险评级",
    )
    hits = 0
    for cell in row:
        c = clean_text(cell)
        if not c:
            continue
        if any(k in c for k in header_tokens):
            hits += 1
    return hits >= 3


def _looks_like_split_header_tail(row: List[str]) -> bool:
    """
    判断跨页首行是否是被分页腰斩的表头下半截，例如 ['称', '', '', '（万元）', '率（%）', '', '', '', '', '为关联交易']
    """
    non_empty = [clean_text(c) for c in row if clean_text(c)]
    if not non_empty:
        return False
    if any(re.search(r"20\d{2}|\d{3,}", c) for c in non_empty):
        return False
    tail_tokens = (
        "称", "名称", "元）", "万元）", "（万元）", "（元）", "（%）", "(万元)", "(元)", "(%)", "率（%）", "率(%)",
        "收益率", "实际年", "方向", "联交易", "为关联交易", "来源", "类型", "日期", "期限", "情况", "金额", "赎回", "赎", "回",
    )
    hits = sum(1 for c in non_empty if len(c) <= 10 and (any(t in c for t in tail_tokens) or len(c) <= 2))
    return hits >= max(1, len(non_empty) * 0.7)


def _looks_like_split_data_tail(prev_row: List[str], next_row: List[str], col_map: Dict[str, int]) -> bool:
    """
    判断跨页首行是否是上一页最后一行被分页劈开的下半截！
    例如：
      prev: ['七天通知存款', '中国建设银行股份有限公司浙江长三角一体化', ..., '4,100', ...]
      next: ['', '示范区支行', '', '', '', '', '', '', '', '']
    或者：
      prev: ['中国工商银行股份', '结构性存款', '中国工商银行区间累计型法', '1,000.00', '1.89%', '2026年5月14', '2026年11月', '全部收回', '募集资金', '否']
      next: ['有限公司江阴支行', '', '人人民币结构性存款产品-专户型2026年第294', '', '', '日', '16日', '', '', '']
    """
    # 若新行自己带有明确的金额或序号，说明是新的一行，不是续行
    amt_idx = col_map.get("amount")
    red_idx = col_map.get("redeem_amount")
    seq_idx = col_map.get("seq")
    if seq_idx is not None and seq_idx < len(next_row) and re.fullmatch(r"\d+", clean_text(next_row[seq_idx])):
        return False
    for idx in (amt_idx, red_idx):
        if idx is not None and idx < len(next_row):
            c = clean_text(next_row[idx])
            if c and re.search(r"\d", c):
                return False

    # 如果金额列在上一行有数值而在本行是空的，高度疑似被劈开的跨页行！
    prev_has_amt = False
    for idx in (amt_idx, red_idx):
        if idx is not None and idx < len(prev_row) and re.search(r"\d", clean_text(prev_row[idx])):
            prev_has_amt = True

    if prev_has_amt:
        # 只要本行没有金额，且非空列占比少于总列数，或者包含残缺日期/机构尾缀/产品尾缀，就拼接到上一行！
        non_empty_cnt = sum(1 for c in next_row if clean_text(c))
        if non_empty_cnt == 0:
            return False
        # 排除“合计”行
        first_ne = next((clean_text(c) for c in next_row if clean_text(c)), "")
        if _is_total_row_label(first_ne):
            return False
        return True

    # 兜底：检查是否存在残缺日期片段（如 '日', '16日', '11月20日' 缺年份）或尾缀词
    for c in next_row:
        ct = clean_text(c)
        if re.fullmatch(r"(?:\d{1,2}月)?\d{1,2}日|日|月", ct):
            return True
    return False


def _concat_rows(row_a: List[str], row_b: List[str]) -> List[str]:
    out = []
    n = max(len(row_a), len(row_b))
    for i in range(n):
        a = row_a[i] if i < len(row_a) else ""
        b = row_b[i] if i < len(row_b) else ""
        if a and b:
            out.append(clean_keep_spaces(f"{a}{b}"))
        else:
            out.append(a or b)
    return out


def _align_rows_to_prev_header(prev_header: List[str], tb_rows: List[List[str]]) -> Optional[List[List[str]]]:
    """
    若跨页续表因 PDF 空列导致列数略有差异（如 9 列 vs 11 列含 2 个空白列），
    但表头非空列与上一页表头完全一致，则按非空列索引映射对齐为上一页同等列数。
    """
    if not prev_header or not tb_rows:
        return None
    prev_ne = [(i, clean_text(c)) for i, c in enumerate(prev_header) if clean_text(c)]
    cur_ne = [(i, clean_text(c)) for i, c in enumerate(tb_rows[0]) if clean_text(c)]
    if not prev_ne or [x[1] for x in prev_ne] != [x[1] for x in cur_ne]:
        return None
    col_map_idx = [cur_idx for cur_idx, _ in cur_ne]
    prev_positions = [prev_idx for prev_idx, _ in prev_ne]
    target_len = len(prev_header)
    aligned: List[List[str]] = []
    for row in tb_rows:
        new_r = [""] * target_len
        for src_i, dst_i in zip(col_map_idx, prev_positions):
            if src_i < len(row):
                new_r[dst_i] = row[src_i]
        aligned.append(new_r)
    return aligned


def _merge_cross_page_tables(tables: List[ExtractedTable]) -> List[ExtractedTable]:
    """
    合并跨页拆分的同一张表格（支持跨 2 页、3 页及更多连续页面），
    同时自动缝合被分页腰斩的表头行和数据行（含下一页重复表头后紧跟残缺续行的情形）！
    """
    if not tables:
        return []
    merged: List[ExtractedTable] = [tables[0]]
    for tb in tables[1:]:
        prev = merged[-1]
        tb_rows = tb.rows
        same_cols = len(tb_rows[0]) == len(prev.rows[0])
        adjacent_page = tb.page_idx == prev.page_idx + 1
        near_top = tb.y0 < 200
        no_new_section = (not tb.section_heading) or (tb.section_heading == prev.section_heading)

        # 若因幽灵空白列导致列数不同但跨页表头一致或去空列后列数一致，自动对齐列索引
        if not same_cols and adjacent_page and near_top and no_new_section:
            aligned = _align_rows_to_prev_header(prev.rows[0], tb_rows)
            if aligned:
                tb_rows = aligned
                same_cols = True
            else:
                stripped_tb = _strip_empty_columns(tb_rows)
                if stripped_tb and len(stripped_tb[0]) == len(prev.rows[0]):
                    tb_rows = stripped_tb
                    same_cols = True

        # 特殊：2列 KV 竖表跨页续表（无新“事项X”标题）
        if len(tb_rows[0]) == 2 and same_cols and adjacent_page and near_top and no_new_section:
            prev.rows.extend(tb_rows)
            prev.page_idx = tb.page_idx
            prev.y1 = tb.y1
            continue

        if same_cols and adjacent_page and near_top and no_new_section:
            first_row = tb_rows[0]
            col_map = _map_header_columns(prev.rows[0])

            # 情况1：上一页只来得及放了1行表头，下一页第0行是表头下半截
            if len(prev.rows) == 1 and _looks_like_split_header_tail(first_row):
                prev.rows[0] = _concat_rows(prev.rows[0], first_row)
                prev.rows.extend(tb_rows[1:])
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

            # 情况2：下一页重复了完整表头（注意：表头后的第一行 data_rows[0] 仍可能是上一页末行被腰斩的下半截！）
            if [clean_text(c) for c in first_row] == [clean_text(c) for c in prev.rows[0]] or _is_header_like_row(first_row):
                data_rows = tb_rows[1:]
                if data_rows and len(prev.rows) >= 2 and _looks_like_split_data_tail(prev.rows[-1], data_rows[0], col_map):
                    prev.rows[-1] = _concat_rows(prev.rows[-1], data_rows[0])
                    prev.rows.extend(data_rows[1:])
                else:
                    prev.rows.extend(data_rows)
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

            # 情况3：下一页第0行是上一页最后一行数据被分页劈开的下半截
            if len(prev.rows) >= 2 and _looks_like_split_data_tail(prev.rows[-1], first_row, col_map):
                prev.rows[-1] = _concat_rows(prev.rows[-1], first_row)
                prev.rows.extend(tb_rows[1:])
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

            prev.rows.extend(tb_rows)
            prev.page_idx = tb.page_idx
            prev.y1 = tb.y1
            continue

        merged.append(tb)
    return merged


def _prepare_table_header_and_body(rows: List[List[str]]) -> Tuple[List[str], List[List[str]]]:
    if not rows:
        return ([], [])
    header = list(rows[0])
    start_idx = 1

    if len(rows) > 1 and not _is_header_like_row(header) and _is_header_like_row(rows[1]):
        header = list(rows[1])
        start_idx = 2

    if len(rows) > start_idx and _looks_like_split_header_tail(rows[start_idx]):
        header = _concat_rows(header, rows[start_idx])
        start_idx += 1

    return (header, rows[start_idx:])


def _is_summary_12m_context(section_heading: str, context_above: str) -> bool:
    for text in (clean_text(section_heading), clean_text(context_above)):
        if not text:
            continue
        # 剔除授权期限短语的干扰，例如“使用期限不超过12个月”“有效期12个月”
        sanitized = re.sub(r"(?:使用期限|投资期限|有效期限|有效期|授权期限|决议通过之日起|审议通过之日起)[^。；，]{0,18}(?:十二|12)个月", "", text)
        sanitized = re.sub(r"不超过(?:十二|12)个月", "", sanitized)
        for pat in SUMMARY_12M_REGEXES:
            if re.search(pat, sanitized):
                return True
    return False


def _classify_table(
    header: List[str],
    col_map: Dict[str, int],
    section_heading: str,
    context_above: str,
    ann_category: str,
) -> str:
    hdr_joined = clean_text("".join(header))
    if any(bad in hdr_joined for bad in REJECT_TABLE_HEADERS):
        if "受托" not in hdr_joined and "理财产品" not in hdr_joined and "结构性存款" not in hdr_joined:
            return "ignore"

    has_entity = ("institution" in col_map) or ("product_name" in col_map)
    has_measure = any(
        k in col_map for k in ("amount", "redeem_amount", "yield_rate", "start_date", "end_date", "date_range", "actual_income")
    )
    if not (has_entity and has_measure):
        return "ignore"
    if ("institution" not in col_map) and ("amount" not in col_map) and ("redeem_amount" not in col_map):
        return "ignore"

    # 专项报告模式（《募集资金存放与实际使用情况专项报告》）：精准命中闲置募集资金现金管理明细表，跳过专户存储/募投对照/补流/置换表，不做35天窗口截断
    if ann_category == "专项报告":
        if any(
            bad in hdr_joined
            for bad in (
                "账号", "帐号", "账户状态", "专户", "存放方式", "承诺投资", "累计投入",
                "投入进度", "置换", "补充流动资金", "补流", "节余", "开户行及账号",
            )
        ):
            return "ignore"
        ctx_sp = clean_text(f"{section_heading}{context_above}")
        has_prod_cols = any(k in col_map for k in ("product_name", "product_type", "yield_rate"))
        has_cm_ctx = any(k in ctx_sp for k in ("现金管理", "委托理财", "理财产品", "结构性存款", "大额存单", "收益凭证", "存款产品"))
        is_bad_ctx = any(k in ctx_sp[-80:] for k in ("专户存储", "专项账户存储", "专户信息", "补充流动资金", "预先投入", "置换"))
        if is_bad_ctx and not has_cm_ctx:
            return "ignore"
        if not (has_prod_cols or has_cm_ctx):
            return "ignore"
        if not (("amount" in col_map) or ("redeem_amount" in col_map)):
            return "ignore"
        return "special_report"

    # 1. 强信号判断 12个月/历史滚动汇总表（若章节明确为“本次赎回/本次购买/本次现金管理”则不误归为汇总表）
    sec_ctx_raw = clean_text(f"{section_heading}{context_above[-45:]}")
    is_explicit_current_sec = (
        any(k in clean_text(section_heading) for k in ("本次赎回", "本次到期赎回", "本次购买", "本次现金管理", "本次委托理财", "本次使用", "本次认购", "本次理财"))
        and not any(k in clean_text(section_heading) for k in ("十二个月", "12个月", "尚未到期", "已到期", "累计"))
    )
    if _is_summary_12m_context(section_heading, context_above) and not is_explicit_current_sec:
        return "summary_12m"
    if any(re.search(p, clean_text(section_heading)) for p in (r"已到期.*(?:理财|现金管理|存款)", r"尚未到期.*(?:理财|现金管理|存款)")):
        return "summary_12m"
    # 凡是含“是否赎回 / 到期状态 / 本金收回情况”或“未到期金额+赎回金额”的，且非“本次赎回/本次购买”章节，为滚动汇总表
    if "is_redeemed" in col_map and not is_explicit_current_sec:
        return "summary_12m"
    if "unredeemed" in col_map and ("redeem_amount" in col_map or "actual_income" in col_map) and not is_explicit_current_sec:
        return "summary_12m"

    # 2. 判断是否为本次到期赎回表（先剥离书名号内引用的历史公告标题，避免干扰本次章节判断）
    above_clean = re.sub(r"《[^》]*》?", "", clean_text(context_above))
    sec_clean = re.sub(r"《[^》]*》?", "", clean_text(section_heading))
    buy_kws = (
        "本次购买", "本次使用", "继续进行", "新购", "继续购买", "本次认购",
        "继续委托", "购买理财产品情况", "购买银行理财", "购买现金管理",
    )
    redeem_tail = any(k in above_clean[-45:] for k in ("赎回情况如下", "具体赎回情况", "到期赎回情况", "到期收回情况"))
    has_explicit_actual_income = any(
        any(k in clean_text(h) for k in ("实际收益", "实际获得收益", "已获收益", "实现收益"))
        for h in header
    )
    buy_override_near = (not redeem_tail) and (
        any(k in above_clean[-60:] for k in buy_kws) or any(k in sec_clean for k in buy_kws)
    )
    if redeem_tail or has_explicit_actual_income:
        return "redeem"
    if any(re.search(h, above_clean) for h in REDEEM_SECTION_HINTS) and not buy_override_near:
        return "redeem"
    if ("redeem_amount" in col_map or "actual_income" in col_map or "actual_yield" in col_map) and not (
        buy_override_near and "redeem_amount" not in col_map and "actual_yield" not in col_map
    ):
        return "redeem"
    if any(re.search(h, sec_clean) for h in REDEEM_SECTION_HINTS) and not buy_override_near:
        return "redeem"
    if ann_category == "到期赎回" and not any(k in f"{sec_clean}{above_clean}" for k in buy_kws):
        return "redeem"

    return "buy"


def _detect_unit_hint(context_above: str) -> str:
    m = re.search(r"单位[：:]\s*([人民币美元港元港币万亿千元]+)", clean_text(context_above))
    return m.group(1) if m else ""


def _try_parse_kv_table(
    ann: Dict[str, Any],
    company_name: str,
    full_text: str,
    table: ExtractedTable,
) -> List[Dict[str, Any]]:
    """
    解析 2 列、4 列键值对明细表（如森霸传感、中鼎股份），以及 3+ 列竖排多产品对照表（如设研院：第0列为字段名，第1..N列为多笔产品）。
    """
    if not table.rows:
        return []
    ncols = len(table.rows[0])
    if ncols < 2 or ncols > 8:
        return []

    kv_key_hints = (
        "受托方", "受托人", "签约方", "签约机构", "签约对象", "发行机构", "银行", "合作机构", "托管人", "管理人",
        "产品名称", "理财产品名称", "产品类型", "收益类型", "认购金额", "购买金额", "投资金额", "委托金额", "产品金额",
        "年化收益率", "预计年收益率", "预期年化", "起息日", "起始日", "委托认购日", "到期日", "终止日", "产品期限", "存续期限",
    )

    kv_list: List[Dict[str, str]] = []
    if ncols == 2:
        kv: Dict[str, str] = {}
        for row in table.rows:
            k = clean_text(row[0]) if len(row) > 0 else ""
            v = clean_keep_spaces(row[1]) if len(row) > 1 else ""
            if k and v:
                kv[k] = v
        if len(kv) >= 4:
            kv_list.append(kv)
    elif ncols == 4:
        # 区分两种 4 列表格：
        # A) 标准 2对 KV：[k1, v1, k2, v2]（第2列也含字段名关键词）
        # B) 1列字段名 + 3笔产品列：[k, p1, p2, p3]（第0列含>=4个KV字段名且第2列不是字段名）
        col0_hits = sum(1 for r in table.rows if len(r) > 0 and any(w in clean_text(r[0]) for w in kv_key_hints))
        col2_hits = sum(1 for r in table.rows if len(r) > 2 and any(w in clean_text(r[2]) for w in kv_key_hints))
        if col0_hits >= 4 and col2_hits <= 1:
            for ci in range(1, ncols):
                kv = {}
                for row in table.rows:
                    k = clean_text(row[0]) if len(row) > 0 else ""
                    v = clean_keep_spaces(row[ci]) if ci < len(row) else ""
                    if k and v:
                        kv[k] = v
                if len(kv) >= 4:
                    kv_list.append(kv)
        else:
            kv = {}
            for row in table.rows:
                for k_raw, v_raw in ((row[0], row[1]), (row[2], row[3])):
                    k = clean_text(k_raw)
                    v = clean_keep_spaces(v_raw)
                    if k and v:
                        kv[k] = v
            if len(kv) >= 4:
                kv_list.append(kv)
    else:
        # 3 列或 5..8 列：仅当第 0 列是明显的 KV 字段名列（命中>=4个字段词）且首行不是常规横表表头时，按竖排多产品表解析
        if _is_header_like_row(table.rows[0]):
            return []
        col0_hits = sum(1 for r in table.rows if len(r) > 0 and any(w in clean_text(r[0]) for w in kv_key_hints))
        if col0_hits < 4:
            return []
        for ci in range(1, ncols):
            kv = {}
            for row in table.rows:
                k = clean_text(row[0]) if len(row) > 0 else ""
                v = clean_keep_spaces(row[ci]) if ci < len(row) else ""
                if k and v:
                    kv[k] = v
            if len(kv) >= 4:
                kv_list.append(kv)

    if not kv_list:
        return []

    is_kv_summary = _is_summary_12m_context(table.section_heading, table.context_above)
    out_records: List[Dict[str, Any]] = []
    dup_counter: Dict[str, int] = {}

    for kv in kv_list:
        # 排除募投/IPO概况表
        if any(bad in "".join(kv.keys()) for bad in ("募集资金总额", "募集资金净额", "发行名称", "保荐机构")):
            continue

        def find_val(keywords: Tuple[str, ...], exclude: Tuple[str, ...] = ()) -> Tuple[str, str]:
            for k, v in kv.items():
                if exclude and any(ex in k for ex in exclude):
                    continue
                if any(w in k for w in keywords):
                    return (k, v)
            return ("", "")

        _, inst_raw = find_val(("受托方", "受托人", "签约机构", "签约对象", "签约方", "发行机构", "银行", "合作机构", "托管人", "资产管理人", "管理人"))
        _, prod_name = find_val(("产品名称", "理财产品名称", "投资产品"))
        _, prod_type_raw = find_val(("产品类型", "收益类型", "产品品种"))
        _, risk_raw = find_val(
            ("产品风险等级", "产品风险评级", "内部风险评级", "风险等级", "风险评级", "风险评定", "风险水平", "风险级别", "产品风险"),
            exclude=("提示", "控制", "措施", "防范", "分析", "评估", "管理"),
        )
        amt_k, amt_raw = find_val(("认购金额", "购买金额", "投资金额", "委托金额", "产品金额", "金额", "本金", "赎回金额"))
        _, curr_raw = find_val(("币种",))
        _, rate_raw = find_val(("年化收益率", "预计年收益率", "预期年化", "收益率", "年化利率"))
        _, start_raw = find_val(("起息日", "起算日", "起始日", "起始时间", "开始日", "委托认购日", "购买日", "认购日", "成立日", "存入日", "生效日", "投资起始"))
        _, end_raw = find_val(("到期日", "到息日", "终止日", "终止时间", "赎回日", "投资到期"))
        _, range_raw = find_val(("起止日", "起止时间", "起息日至到期日", "起始日-产品到期日", "存续期间"))
        _, term_raw = find_val(("产品期限", "产品存续期限", "存款期限", "投资期限", "理财期限", "存续期", "理财天数", "期限"))
        _, fund_raw = find_val(("资金来源", "资金性质"))
        inc_k, inc_raw = find_val(("实际收益", "实际损益", "获得收益", "已获收益", "实现收益", "投资收益", "理财收益"), exclude=("预计", "预期", "参考"))
        _, entr_raw = find_val(("委托方", "购买方", "实施主体"))

        # 若竖排明细表省略了受托方行（如中鼎股份：在表格上方段落写了签约银行），尝试从 context_above 提取受托机构
        if not inst_raw and prod_name and amt_raw:
            ctx_txt = clean_text(f"{table.context_above} {table.section_heading}")
            ctx_inst_m = re.search(
                r"(?:向|与|在|通过)([\u4e00-\u9fa5]{2,18}(?:银行|证券|理财|信托)(?:股份有限公司|有限责任公司|有限公司)?(?:[\u4e00-\u9fa5]{2,12}(?:分行|支行|营业部))?)",
                ctx_txt,
            ) or re.search(
                r"([\u4e00-\u9fa5]{2,14}(?:银行|证券|理财|信托)(?:股份有限公司|有限责任公司|有限公司)?(?:[\u4e00-\u9fa5]{2,12}(?:分行|支行|营业部))?)",
                ctx_txt,
            )
            if ctx_inst_m:
                inst_raw = re.sub(r"^(?:本公司|公司|子公司|全资子公司|控股子公司)?(?:与|向|在|通过)", "", ctx_inst_m.group(1))

        if not inst_raw or not amt_raw:
            continue
        if any(k in amt_raw for k in ("不超过", "最高余额", "余额上限")):
            continue
        if any(k in inst_raw for k in ("大型商业银行", "股份制商业银行", "及其他金融机构", "合格专业机构")):
            continue

        amount_wan, currency = parse_amount_wan(amt_raw, f"{amt_k} {curr_raw}")
        if amount_wan is None or amount_wan <= 0:
            continue

        inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
        y_disp, y_min, y_max = parse_yield_rate(rate_raw)
        s_disp, s_iso = "", ""
        e_disp, e_iso = "", ""
        for cand_rng in (range_raw, start_raw, end_raw, term_raw):
            if not cand_rng:
                continue
            r_s, r_e, r_e_iso, _ = parse_date_range(cand_rng)
            if r_s and r_e_iso:
                s_disp, s_iso = r_s, r_s
                e_disp, e_iso = r_e, r_e_iso
                if cand_rng == term_raw:
                    term_raw = ""
                break
        if not s_disp and start_raw:
            s_disp, s_iso = parse_single_date(start_raw)
        if not e_disp and end_raw:
            e_disp, e_iso = parse_single_date(end_raw)
        if not e_iso and term_raw:
            base_dt = s_iso or ann.get("announce_date", "")
            est = estimate_end_date(base_dt, term_raw)
            if est:
                e_iso = est
                if not e_disp:
                    e_disp = f"{est}(按{term_raw}推算)" if s_iso else f"约{est}({term_raw})"

        if is_kv_summary and e_iso and e_iso < "2025-01-01":
            continue

        inc_not_matured = any(k in (inc_raw or "") for k in ("未到期", "尚未", "未赎回", "存续"))
        income_wan = None if inc_not_matured else (parse_income_wan(inc_raw, inc_k, amount_wan) if inc_raw else None)
        sec_ctx = clean_text(f"{table.section_heading}{table.context_above[-60:]}")
        kv_buy_override = any(k in sec_ctx for k in ("本次购买", "继续购买", "继续进行", "基本情况", "购买了", "认购了", "产品要素"))
        rec_type = (
            "到期赎回"
            if (income_wan is not None or (not kv_buy_override and any(re.search(h, clean_text(table.section_heading)) for h in REDEEM_SECTION_HINTS)))
            else "本次新购"
        )
        ann_date_str = ann.get("announce_date", "")
        if rec_type == "到期赎回" and (inc_not_matured or (e_iso and ann_date_str and e_iso > ann_date_str)):
            is_early = False
            if not inc_not_matured and income_wan is not None:
                has_early_kw = "提前" in f"{ann.get('title', '')}{table.section_heading}{table.context_above}"
                held_days = None
                if s_iso and ann_date_str:
                    try:
                        held_days = (
                            datetime.strptime(ann_date_str, "%Y-%m-%d").date()
                            - datetime.strptime(s_iso, "%Y-%m-%d").date()
                        ).days
                    except ValueError:
                        pass
                if has_early_kw or (held_days is not None and held_days >= 15):
                    is_early = True
            if not is_early:
                rec_type = "本次新购"
                if e_iso and ann_date_str and e_iso > ann_date_str:
                    income_wan = None

        kv_prod_std = normalize_product_type(prod_name, prod_type_raw)
        kv_fund_src = normalize_fund_source(fund_raw, ann.get("fund_source_hint", ""))
        kv_risk_exp = parse_explicit_risk_level(risk_raw, allow_bare_words=True)
        kv_risk_lvl = normalize_risk_level(
            risk_raw, kv_prod_std, prod_type_raw, prod_name or prod_type_raw, inst_type, kv_fund_src
        )
        rec: Dict[str, Any] = {
            "announcement_id": ann["announcement_id"],
            "sec_code": ann["sec_code"],
            "sec_name": ann["sec_name"],
            "company_name": company_name,
            "market": ann["market"],
            "announce_date": ann["announce_date"],
            "entrusting_party": entr_raw or company_name,
            "record_type": rec_type,
            "maturity_status": compute_maturity_status(rec_type, e_disp, e_iso, term_raw),
            "institution_raw": inst_raw,
            "institution_type": inst_type,
            "institution_main": inst_main or inst_raw,
            "branch_name": branch_name,
            "product_name": prod_name or prod_type_raw,
            "product_type": kv_prod_std,
            "product_type_raw": prod_type_raw,
            "risk_level": kv_risk_lvl,
            "_risk_explicit": bool(kv_risk_exp),
            "amount_wan": amount_wan,
            "amount_raw": amt_raw,
            "currency": currency,
            "yield_rate_raw": y_disp,
            "yield_min": y_min,
            "yield_max": y_max,
            "actual_income_wan": income_wan,
            "actual_yield_pct": None,
            "start_date": s_disp,
            "end_date": e_disp or term_raw,
            "end_date_iso": e_iso,
            "term_raw": term_raw,
            "fund_source": kv_fund_src,
            "section_title": table.section_heading[:80] or "竖排明细表",
            "pdf_url": ann["pdf_url"],
            "ann_title": ann["title"],
            "parse_method": f"{table.method}_kv_summary12m" if is_kv_summary else f"{table.method}_kv",
        }
        base_k = f"{rec['record_type']}|{rec['institution_main']}|{rec['product_name']}|{rec['amount_wan']}|{rec['start_date']}|{rec['end_date']}"
        dup_counter[base_k] = dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
        out_records.append(rec)

    return out_records


def _rows_to_records(
    ann: Dict[str, Any],
    company_name: str,
    full_text: str,
    table: ExtractedTable,
    header: List[str],
    body_rows: List[List[str]],
    col_map: Dict[str, int],
    record_type: str,
    only_recent_window: bool = False,
    special_report: bool = False,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    unit_hint = _detect_unit_hint(table.context_above)
    if not unit_hint and not re.search(r"[万亿千元]", clean_text("".join(header))):
        if re.search(r"单位[：:]\s*(?:人民币)?千元", clean_text(full_text)):
            unit_hint = "千元"

    last_entrusting = ""
    last_institution = ""
    last_fund_source = ""
    dup_counter: Dict[str, int] = {}

    def get_cell(row: List[str], field: str) -> str:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return ""
        return clean_keep_spaces(row[idx])

    def get_hdr(field: str) -> str:
        idx = col_map.get(field)
        if idx is None or idx >= len(header):
            return ""
        return clean_keep_spaces(header[idx])

    # 表级“元”计价检测：若表内存在 >= 1,000,000 且不带“万/亿”的纯人民币金额（如 400,000,000.00 元），
    # 说明整张表的金额列均为“元”（而非“万元”），确保同表中较小金额行（如 500,000.00 元）一并换算为万元
    table_force_yuan = False
    for r_chk in body_rows:
        c_amt = clean_text(get_cell(r_chk, "amount") or get_cell(r_chk, "redeem_amount"))
        if not c_amt or re.search(r"[万亿]|印尼|越南|泰铢|韩元|日元", c_amt):
            continue
        m_num = re.search(r"(\d{1,3}(?:,\d{3}){2,}(?:\.\d+)?|\d{7,}(?:\.\d+)?)", c_amt)
        if m_num:
            try:
                if float(m_num.group(1).replace(",", "")) >= 1_000_000:
                    table_force_yuan = True
                    break
            except ValueError:
                pass

    for row in body_rows:
        row_joined = clean_text("".join(row))
        if not row_joined:
            continue
        first_non_empty = next((clean_text(c) for c in row if clean_text(c)), "")
        if _is_total_row_label(first_non_empty):
            continue
        if first_non_empty.startswith(("注：", "注:", "说明：", "备注：")):
            continue
        if _is_header_like_row(row):
            # 若表内中途出现与原表头不同的第二段横排子表头（上交所常见的“12列拆上下两半6列”堆叠表，如沪光股份），立即终止防止列错位！
            orig_hdr_clean = [clean_text(h) for h in header]
            cur_row_clean = [clean_text(c) for c in row]
            if cur_row_clean != orig_hdr_clean and any(
                k in "".join(cur_row_clean) for k in ("逾期未收回", "是否构成关联交易", "预计收益金额", "资金来源", "实际收益")
            ) and not any(k in "".join(orig_hdr_clean) for k in ("逾期未收回", "是否构成关联交易")):
                break
            continue
        if _looks_like_split_header_tail(row):
            continue

        entrusting = get_cell(row, "entrusting_party")
        inst_raw = get_cell(row, "institution")
        prod_name = get_cell(row, "product_name")
        prod_type_raw = get_cell(row, "product_type")
        risk_raw = get_cell(row, "risk_level")
        amt_cell = get_cell(row, "amount")
        red_cell = get_cell(row, "redeem_amount")
        red_hdr = get_hdr("redeem_amount")
        # 到期赎回表优先用赎回本金列；但如果该列是“赎回本金及利息（元）”等本息合计数且已存在本金列，则保留本金列；
        # 无论选中哪一列，amt_hdr 必须严格对应同一列的表头，杜绝把“元”列错配给“万元”表头！
        use_redeem_col = (
            (not amt_cell and bool(red_cell))
            or (
                record_type == "到期赎回"
                and bool(red_cell)
                and not (amt_cell and any(k in red_hdr for k in ("利息", "收益", "本息")))
            )
        )
        if use_redeem_col:
            amt_raw = red_cell
            amt_hdr = red_hdr
        else:
            amt_raw = amt_cell
            amt_hdr = get_hdr("amount")
        income_raw = get_cell(row, "actual_income")
        income_hdr = get_hdr("actual_income")
        yield_raw = get_cell(row, "yield_rate")
        actual_yield_raw = get_cell(row, "actual_yield")
        start_raw = get_cell(row, "start_date")
        end_raw = get_cell(row, "end_date")
        range_raw = get_cell(row, "date_range")
        fund_raw = get_cell(row, "fund_source")
        redeemed_flag = get_cell(row, "is_redeemed")
        if not redeemed_flag:
            remark_val = get_cell(row, "remark")
            if remark_val and any(k in remark_val for k in ("已赎回", "未到期", "尚未到期", "已到期", "全部收回", "已收回", "未赎回", "存续")):
                redeemed_flag = remark_val

        if not (prod_name or amt_raw or inst_raw):
            continue

        if not entrusting and last_entrusting and (prod_name or amt_raw):
            entrusting = last_entrusting
        elif entrusting:
            last_entrusting = entrusting

        if inst_raw in ("行", "支行", "分行", "有限公司", "股份有限公司"):
            inst_raw = ""
        if not inst_raw and last_institution and (prod_name or amt_raw):
            inst_raw = last_institution
        elif inst_raw:
            last_institution = inst_raw

        if not fund_raw and last_fund_source and (prod_name or amt_raw):
            fund_raw = last_fund_source
        elif fund_raw:
            last_fund_source = fund_raw

        # 纠偏 PyMuPDF 偶发列粘连：起息日年份前缀“20”粘进金额列左侧（如“203,000” + “25年5月12日”或“725年5月...”）
        amt_clean_chk = clean_text(amt_raw)
        if re.fullmatch(r"20\d,\d{3}(?:\.\d+)?", amt_clean_chk) and re.search(
            r"(?<!20)2[3-7]年", f"{start_raw}{end_raw}{range_raw}"
        ):
            amt_raw = amt_clean_chk[2:]

        eff_unit_hint = "元" if (table_force_yuan and not re.search(r"[万亿]", amt_raw)) else unit_hint
        eff_amt_hdr = "金额（元）" if (table_force_yuan and not re.search(r"[万亿]", amt_raw)) else amt_hdr
        amount_wan, currency = parse_amount_wan(amt_raw, eff_amt_hdr, eff_unit_hint)
        # 严控碎片行、0元错位行，以及额度计划表中的“不超过XX亿元/最高余额上限”计划行
        if amount_wan is None or amount_wan <= 0:
            continue
        if any(k in amt_raw for k in ("不超过", "最高余额", "余额上限")):
            continue
        if any(k in inst_raw for k in ("大型商业银行", "股份制商业银行", "及其他金融机构", "合格专业机构")):
            continue

        if not prod_name and prod_type_raw:
            prod_name = prod_type_raw

        start_disp, start_iso = "", ""
        end_disp, end_iso = "", ""
        # 若 start_raw 或 end_raw 单元格本身包含双日期区间（如 2026/11/11-2027/6/21），优先完整拆分
        for cand_rng in (start_raw, end_raw):
            if cand_rng:
                rs, re_d, re_i, _ = parse_date_range(cand_rng)
                if rs and re_i:
                    start_disp, start_iso = rs, rs
                    end_disp, end_iso = re_d, re_i
                    break
        if not start_disp and start_raw:
            start_disp, start_iso = parse_single_date(start_raw)
        if not end_disp and end_raw:
            end_disp, end_iso = parse_single_date(end_raw)
        term_raw = ""
        if range_raw:
            r_s, r_e, r_e_iso, r_term = parse_date_range(range_raw)
            if not start_disp and r_s:
                start_disp = r_s
                start_iso = r_s
            if not end_disp and r_e:
                end_disp = r_e
                end_iso = r_e_iso
            if r_term:
                term_raw = r_term
                # 若表头写了“产品期限（天）”而单元格是纯数字“14”，补上“天”
                if re.fullmatch(r"\d+", term_raw) and "天" in get_hdr("date_range"):
                    term_raw = f"{term_raw}天"

        if not end_iso and term_raw:
            base_dt = start_iso or ("" if only_recent_window else ann.get("announce_date", ""))
            est_iso = estimate_end_date(base_dt, term_raw) if base_dt else ""
            if est_iso:
                end_iso = est_iso
                if not end_disp:
                    tag = f"按{term_raw}推算" if start_iso else f"约{est_iso}({term_raw})"
                    end_disp = f"{est_iso}({tag})" if start_iso else tag

        y_disp, y_min, y_max = parse_yield_rate(yield_raw)
        _, ay_min, ay_max = parse_yield_rate(actual_yield_raw)
        actual_yield_pct = ay_max if ay_max is not None else ay_min
        if not y_disp and actual_yield_raw:
            y_disp, y_min, y_max = parse_yield_rate(actual_yield_raw)

        row_not_matured = any(k in (income_raw or "") for k in ("未到期", "尚未到期", "未赎回", "尚未收回", "存续")) or any(
            k in (redeemed_flag or "") for k in ("未到期", "尚未到期", "未赎回", "否")
        )
        actual_income_wan = (
            None
            if row_not_matured
            else (parse_income_wan(income_raw, income_hdr, amount_wan, unit_hint) if income_raw else None)
        )

        if special_report:
            # 专项报告整期全量提取：剔除2025年以前已结束的纯历史旧交易，其余按行判定是否已赎回
            if end_iso and end_iso < "2025-01-01":
                continue
            if not end_iso and start_iso and start_iso < "2024-01-01":
                continue
            if (
                not row_not_matured
                and (
                    any(k in redeemed_flag for k in ("是", "已到期", "已赎回", "全部收回", "已收回", "收回", "到期"))
                    or actual_income_wan is not None
                )
            ):
                row_rec_type = "到期赎回"
            else:
                row_rec_type = "本次新购"
        elif only_recent_window:
            # 12个月/尚未到期/已到期滚动汇总表全量提取（仅剔除2025年以前已结束的纯历史旧交易及年度滚动累计汇总行，
            # 跨公告重复由同公告回填 + db.py 跨公告智能去重兜底，绝不因35天窗口漏录前期未单独披露的真实交易！）
            if end_iso and end_iso < "2025-01-01":
                continue
            if not end_iso and start_iso and start_iso < "2024-01-01":
                continue
            # 过滤 12 个月滚动汇总表中的“年度累计发生额汇总行”（如跨度>=300天的国债逆回购/现金管理滚动汇总行）
            if start_iso and end_iso:
                try:
                    span_days = (
                        datetime.strptime(end_iso, "%Y-%m-%d").date()
                        - datetime.strptime(start_iso, "%Y-%m-%d").date()
                    ).days
                    if span_days >= 300 and (
                        amount_wan >= 200000
                        or any(k in f"{prod_name}{prod_type_raw}" for k in ("国债逆回购", "逆回购", "时时付"))
                    ):
                        continue
                except ValueError:
                    pass
            sec_s12 = clean_text(f"{table.section_heading}{table.context_above[-60:]}")
            sec_is_matured = (
                any(k in sec_s12 for k in ("已到期", "已赎回", "赎回的委托理财", "赎回的理财", "赎回情况"))
                and not any(k in sec_s12 for k in ("尚未到期", "未到期"))
            )
            if row_not_matured:
                row_rec_type = "本次新购"
            elif (
                sec_is_matured
                or any(k in redeemed_flag for k in ("是", "已到期", "已赎回", "全部收回", "已收回", "收回", "到期"))
                or actual_income_wan is not None
            ):
                row_rec_type = "到期赎回"
            else:
                row_rec_type = "本次新购"
        else:
            row_rec_type = record_type

        # 通用行级日期一致性护栏：
        # 1) 原文明确标注“未到期/未赎回”的行绝不能归类为到期赎回
        # 2) 到期日严格晚于公告日的行，除非是明确的提前赎回（有实际收益且持有>=15天或明确含“提前”字样，或赎回类公告缺起息日但披露了实际收益），否则纠偏为“本次新购”
        ann_date_str = ann.get("announce_date", "")
        if row_rec_type == "到期赎回":
            if row_not_matured:
                row_rec_type = "本次新购"
            elif end_iso and ann_date_str and end_iso > ann_date_str:
                is_early_redeem = False
                if actual_income_wan is not None:
                    ctx_all = f"{ann.get('title', '')}{table.section_heading}{table.context_above}"
                    has_early_kw = "提前" in ctx_all
                    held_days = None
                    if start_iso:
                        try:
                            held_days = (
                                datetime.strptime(ann_date_str, "%Y-%m-%d").date()
                                - datetime.strptime(start_iso, "%Y-%m-%d").date()
                            ).days
                        except ValueError:
                            pass
                    if (
                        has_early_kw
                        or (held_days is not None and held_days >= 15)
                        or (
                            held_days is None
                            and any(k in f"{ann.get('title', '')}{table.section_heading}" for k in ("赎回", "收回", "兑付"))
                        )
                    ):
                        is_early_redeem = True
                if not is_early_redeem:
                    row_rec_type = "本次新购"
                    # 若原本因为旧版表头误把预计收益金额读进了 actual_income_wan，一并清空
                    if actual_income_wan is not None and "提前" not in f"{ann.get('title', '')}{table.section_heading}":
                        actual_income_wan = None
            elif not end_iso and start_iso and ann_date_str and actual_income_wan is None:
                try:
                    held_days = (
                        datetime.strptime(ann_date_str, "%Y-%m-%d").date()
                        - datetime.strptime(start_iso, "%Y-%m-%d").date()
                    ).days
                    if held_days <= 3 and not any(k in table.section_heading for k in ("赎回", "收回", "兑付")):
                        row_rec_type = "本次新购"
                except ValueError:
                    pass

        inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
        # 仅当受托方列缺失且产品名中明确含真实银行/券商/理财子名或专属系列品牌时才兜底，绝不把产品名当作机构名
        if (not inst_main or inst_main == "未披露") and prod_name:
            brand_infer = [
                ("利多多", ("银行", "上海浦东发展银行", "未披露")),
                ("幸福99", ("银行", "杭州银行", "未披露")),
                ("阳光金", ("银行理财子", "光大理财", "未披露")),
                ("聚益生金", ("银行", "中国农业银行", "未披露")),
                ("共赢智信", ("银行", "中信银行", "未披露")),
                ("蕴通财富", ("银行", "交通银行", "未披露")),
                ("点金系列", ("银行", "招商银行", "未披露")),
                ("聚赢汇率", ("银行", "中国民生银行", "未披露")),
                ("聚赢利率", ("银行", "中国民生银行", "未披露")),
            ]
            matched_brand = None
            for bk, bval in brand_infer:
                if bk in prod_name:
                    matched_brand = bval
                    break
            if matched_brand:
                inst_type, inst_main, branch_name = matched_brand
            else:
                cand_type, cand_main, cand_branch = normalize_institution(prod_name, full_text)
                if (
                    cand_type != "其他"
                    and cand_main
                    and cand_main != "未披露"
                    and len(cand_main) <= 14
                    and not re.search(r"\d|期|号|款|产品|存款|存单|计划|策略", cand_main)
                ):
                    if cand_branch and not re.search(r"(?:分行营业部|支行营业部|分行|支行|营业部|营业室|分理处)$", cand_branch):
                        cand_branch = "未披露"
                    inst_type, inst_main, branch_name = cand_type, cand_main, cand_branch
                else:
                    inst_type, inst_main, branch_name = "其他", "未披露", "未披露"

        prod_type_std = normalize_product_type(prod_name, prod_type_raw)
        if special_report:
            # 专项报告二次清洗：过滤空产品名且无起止日期的汇总/专户余额行，及纯活期/募投项目/补流行
            no_dates = (start_disp in ("", "-", "--", "——", "/")) and (end_disp in ("", "-", "--", "——", "/"))
            if prod_name in ("", "-", "--", "——", "/") and prod_type_std == "其他" and no_dates:
                continue
            if any(bad in prod_name for bad in ("活期存款", "活期账户", "已注销", "建设项目", "补充流动资金")) and prod_type_std == "其他":
                continue
        maturity_status = compute_maturity_status(row_rec_type, end_disp, end_iso, term_raw)
        fund_source = normalize_fund_source(fund_raw, ann.get("fund_source_hint", ""))
        row_risk_exp = parse_explicit_risk_level(risk_raw, allow_bare_words=True)
        risk_level = normalize_risk_level(
            risk_raw, prod_type_std, prod_type_raw, prod_name, inst_type, fund_source
        )

        rec: Dict[str, Any] = {
            "announcement_id": ann["announcement_id"],
            "sec_code": ann["sec_code"],
            "sec_name": ann["sec_name"],
            "company_name": company_name,
            "market": ann["market"],
            "announce_date": ann["announce_date"],
            "entrusting_party": entrusting or company_name,
            "record_type": row_rec_type,
            "maturity_status": maturity_status,
            "institution_raw": inst_raw,
            "institution_type": inst_type,
            "institution_main": inst_main or inst_raw,
            "branch_name": branch_name,
            "product_name": prod_name,
            "product_type": prod_type_std,
            "product_type_raw": prod_type_raw,
            "risk_level": risk_level,
            "_risk_explicit": bool(row_risk_exp),
            "amount_wan": amount_wan,
            "amount_raw": amt_raw,
            "currency": currency,
            "yield_rate_raw": y_disp,
            "yield_min": y_min,
            "yield_max": y_max,
            "actual_income_wan": actual_income_wan,
            "actual_yield_pct": actual_yield_pct,
            "start_date": start_disp,
            "end_date": end_disp or term_raw,
            "end_date_iso": end_iso,
            "term_raw": term_raw,
            "fund_source": fund_source,
            "section_title": table.section_heading[:80],
            "pdf_url": ann["pdf_url"],
            "ann_title": ann["title"],
            "parse_method": (
                f"{table.method}_special"
                if special_report
                else (f"{table.method}_summary12m" if only_recent_window else table.method)
            ),
        }

        base_k = f"{rec['record_type']}|{rec['institution_main']}|{rec['product_name']}|{rec['amount_wan']}|{rec['start_date']}|{rec['end_date']}"
        dup_counter[base_k] = dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)

        records.append(rec)

    return records


def _extract_contract_date_clauses(
    merged_tables: List[ExtractedTable], full_text: str
) -> List[Dict[str, Any]]:
    """
    从公告正文及「合同主要条款」2列/4列竖表中抽取每个产品的精确起息日、到期日、期限、金额及产品标识，
    用于回填上交所等标准模板汇总横表里缺失的起息日与推算到期日（如中南传媒、开开实业、荣泰健康）。
    """
    clauses: List[Dict[str, Any]] = []
    seen_keys = set()

    # 1. 从 2列 / 4列 合同主要条款竖表抽取
    start_pri_keys = ("起息日", "收益起算日", "产品起息日", "起算日", "成立日", "起始日", "存入日", "投资起始")
    start_sec_keys = ("认购日", "购买日", "交易日")
    end_keys = ("到期日", "产品到期日", "终止日", "到息日", "投资到期", "结束日")

    for tb in merged_tables:
        if not tb.rows or len(tb.rows[0]) not in (2, 4):
            continue
        ncols = len(tb.rows[0])
        kv: Dict[str, str] = {}
        for row in tb.rows:
            pairs = [(row[0], row[1])] if ncols == 2 else [(row[0], row[1]), (row[2], row[3])]
            for k_r, v_r in pairs:
                k = clean_text(k_r)
                v = clean_keep_spaces(v_r)
                if k and v:
                    kv[k] = v
        if not kv:
            continue

        s_raw = ""
        for kw in start_pri_keys:
            for k, v in kv.items():
                if kw in k and "预计" not in k:
                    s_raw = v
                    break
            if s_raw:
                break
        if not s_raw:
            for kw in start_sec_keys:
                for k, v in kv.items():
                    if kw in k:
                        s_raw = v
                        break
                if s_raw:
                    break

        e_raw = ""
        for kw in end_keys:
            for k, v in kv.items():
                if kw in k:
                    e_raw = v
                    break
            if e_raw:
                break

        _, s_iso = parse_single_date(s_raw)
        _, e_iso = parse_single_date(e_raw)
        if s_iso and e_iso and e_iso < s_iso:
            s_iso, e_iso = "", ""

        r_exp = ""
        for k, v in kv.items():
            if any(ex in k for ex in ("提示", "控制", "措施", "防范", "分析", "评估", "管理")):
                continue
            if any(w in k for w in ("产品风险等级", "产品风险评级", "内部风险评级", "风险等级", "风险评级", "风险评定", "风险水平", "风险级别", "产品风险")):
                cand_r = parse_explicit_risk_level(v, allow_bare_words=True)
                if cand_r:
                    r_exp = cand_r
                    break

        if not (s_iso or e_iso or r_exp):
            continue

        p_name = ""
        p_code = ""
        t_raw = ""
        amt_wan = None
        for k, v in kv.items():
            if not p_name and any(w in k for w in ("产品名称", "理财产品名称", "产品全称")):
                p_name = v
            elif not p_code and any(w in k for w in ("产品编号", "产品代码", "编码", "代码")):
                p_code = v
            elif not t_raw and any(w in k for w in ("存款期限", "产品期限", "投资期限", "理财期限", "存续期", "期限")):
                t_raw = v
            elif amt_wan is None and any(w in k for w in ("认购金额", "购买金额", "投资金额", "委托金额", "本金", "金额")):
                amt_wan, _ = parse_amount_wan(v, k)

        ctx = clean_text(f"{tb.section_heading} {tb.context_above[-80:]} {p_name} {p_code} {' '.join(kv.values())[:200]}")
        ck = (s_iso, e_iso, clean_text(t_raw), round(amt_wan, 1) if amt_wan else None, clean_text(p_name)[:30], r_exp)
        if ck not in seen_keys:
            seen_keys.add(ck)
            clauses.append(
                {
                    "start_iso": s_iso,
                    "end_iso": e_iso,
                    "term_raw": t_raw,
                    "amount_wan": amt_wan,
                    "prod_name": p_name,
                    "prod_code": p_code,
                    "risk_level": r_exp,
                    "context": ctx,
                }
            )

    # 2. 从正文条款段落抽取（如荣泰健康：“起息日：2026年11月27日 ... 到期日：2027年3月2日 ... 产品风险评级：中低风险”）
    clean_body = re.sub(r"[ \t\r]+", "", full_text or "")
    start_pat = re.compile(
        r"(?:产品起息日|收益起算日|起息日|成立日|起始日|起算日)[：:]\s*(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)"
    )
    end_pat = re.compile(
        r"(?:产品到期日|到期日|终止日|到息日)[：:]\s*(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)"
    )
    term_pat = re.compile(
        r"(?:产品期限|存款期限|凭证存续期|投资期限|理财期限|存续期|期限)[：:]\s*(\d+\s*(?:个?(?:自然|交易|工作)?)?[天日]|(?:\d+\s*个?[年月]))"
    )
    amt_pat = re.compile(
        r"(?:认购金额|购买金额|投资金额|委托金额|产品金额|本金)[：:]\s*(?:人民币)?([\d,.]+\s*[万亿]?元?)"
    )
    risk_anchor_pat = re.compile(
        r"(?:产品风险等级|产品风险评级|内部风险评级|风险评定等级|风险等级|风险评级|风险级别|产品风险)(?:评定为|评级为|为|[：:])\s*([^\n。；;，,]{1,28})"
    )

    for m in start_pat.finditer(clean_body):
        _, s_iso = parse_single_date(m.group(1))
        if not s_iso:
            continue
        w_start = max(0, m.start() - 320)
        w_end = min(len(clean_body), m.end() + 360)
        win = clean_body[w_start:w_end]
        after = clean_body[m.end() : w_end]

        e_iso = ""
        me = end_pat.search(after)
        if me:
            _, cand_e = parse_single_date(me.group(1))
            if cand_e and cand_e >= s_iso:
                e_iso = cand_e

        mt = term_pat.search(win)
        t_raw = mt.group(1) if mt else ""
        ma = amt_pat.search(win)
        amt_wan = parse_amount_wan(ma.group(1))[0] if ma else None
        mr = risk_anchor_pat.search(win)
        r_exp = parse_explicit_risk_level(mr.group(1), allow_bare_words=True) if mr else ""

        ctx = clean_text(win)
        ck = (s_iso, e_iso, clean_text(t_raw), round(amt_wan, 1) if amt_wan else None, "", r_exp)
        if ck not in seen_keys:
            seen_keys.add(ck)
            clauses.append(
                {
                    "start_iso": s_iso,
                    "end_iso": e_iso,
                    "term_raw": t_raw,
                    "amount_wan": amt_wan,
                    "prod_name": "",
                    "prod_code": "",
                    "risk_level": r_exp,
                    "context": ctx,
                }
            )

    # 3. 兜底抓取正文中独立出现的显式锚定风险评级段落（如康弘药业“产品风险：本期产品风险评定等级为I级”、爱尔眼科“风险等级：R1”）
    for mr in risk_anchor_pat.finditer(clean_body):
        r_exp = parse_explicit_risk_level(mr.group(1), allow_bare_words=True)
        if not r_exp:
            continue
        w_start = max(0, mr.start() - 260)
        w_end = min(len(clean_body), mr.end() + 220)
        win = clean_body[w_start:w_end]
        ma = amt_pat.search(win)
        amt_wan = parse_amount_wan(ma.group(1))[0] if ma else None
        mt = term_pat.search(win)
        t_raw = mt.group(1) if mt else ""
        ctx = clean_text(win)
        ck = ("", "", clean_text(t_raw), round(amt_wan, 1) if amt_wan else None, "", r_exp)
        if ck not in seen_keys:
            seen_keys.add(ck)
            clauses.append(
                {
                    "start_iso": "",
                    "end_iso": "",
                    "term_raw": t_raw,
                    "amount_wan": amt_wan,
                    "prod_name": "",
                    "prod_code": "",
                    "risk_level": r_exp,
                    "context": ctx,
                }
            )

    return clauses


def _term_to_days(term_raw: str) -> Optional[int]:
    if not term_raw:
        return None
    t = clean_text(term_raw)
    m_d = re.search(r"(\d+)\s*(?:个?(?:自然|交易|工作)?)?[天日]", t)
    if m_d:
        return int(m_d.group(1))
    m_m = re.search(r"(\d+)\s*个?月", t)
    if m_m:
        return int(m_m.group(1)) * 30
    m_y = re.search(r"(\d+)\s*年", t)
    if m_y:
        return int(m_y.group(1)) * 365
    return None


def _enrich_records_from_contract_clauses(
    records: List[Dict[str, Any]],
    merged_tables: List[ExtractedTable],
    full_text: str,
) -> None:
    """
    用同一份公告后文「合同主要条款」中的精确起息日、到期日及显式风险评级，
    回填汇总横表里缺失的起息日、“约...”推算到期日，以及未直接写入表格列的显式产品风险评级（R1-R5）。
    """
    clauses = _extract_contract_date_clauses(merged_tables, full_text)
    if not clauses:
        for rec in records:
            rec.pop("_risk_explicit", None)
        return

    date_clauses = [c for c in clauses if c.get("start_iso") or c.get("end_iso")]
    risk_clauses = [c for c in clauses if c.get("risk_level")]

    # Part A: 回填缺失起息日与推算到期日
    need_recs = [
        r
        for r in records
        if r.get("record_type") == "本次新购"
        and (
            not r.get("start_date")
            or (r.get("end_date") or "").startswith("约")
            or "推算" in (r.get("end_date") or "")
        )
    ]
    if need_recs and date_clauses:
        unique_date_pairs = {(c["start_iso"], c["end_iso"]) for c in date_clauses}

        for r_idx, r in enumerate(need_recs):
            ann_dt_str = r.get("announce_date") or ""
            try:
                ann_dt = datetime.strptime(ann_dt_str, "%Y-%m-%d").date() if ann_dt_str else None
            except ValueError:
                ann_dt = None

            r_term_days = _term_to_days(r.get("term_raw") or "")
            r_prod = clean_text(r.get("product_name") or "")
            prod_tokens = [
                tok
                for tok in re.findall(r"[A-Za-z]{2,}\d{3,}|\d{3,}", r_prod)
                if tok not in ("2024", "2025", "2026", "2027", "2028")
            ]

            best_c = None
            best_score = -1
            for c in date_clauses:
                s_iso = c["start_iso"]
                e_iso = c["end_iso"]
                if s_iso and ann_dt:
                    try:
                        s_dt = datetime.strptime(s_iso, "%Y-%m-%d").date()
                        delta = (s_dt - ann_dt).days
                        if delta < -45 or delta > 20:
                            continue
                    except ValueError:
                        continue
                if s_iso and e_iso and r_term_days:
                    try:
                        span = (
                            datetime.strptime(e_iso, "%Y-%m-%d").date()
                            - datetime.strptime(s_iso, "%Y-%m-%d").date()
                        ).days
                        if abs(span - r_term_days) > 10:
                            continue
                    except ValueError:
                        continue

                score = 0
                if prod_tokens and any(tok in c["context"] for tok in prod_tokens):
                    score += 50
                if c["amount_wan"] is not None and r.get("amount_wan") is not None:
                    if abs(float(c["amount_wan"]) - float(r["amount_wan"])) <= 0.05:
                        score += 30
                c_term_days = _term_to_days(c["term_raw"])
                if r_term_days and c_term_days and abs(r_term_days - c_term_days) <= 3:
                    score += 20
                inst_m = clean_text(r.get("institution_main") or "")
                if inst_m and inst_m != "未披露" and inst_m[:4] in c["context"]:
                    score += 10

                if score > best_score:
                    best_score = score
                    best_c = c

            chosen = None
            if best_c is not None and best_score >= 20:
                chosen = best_c
            elif best_c is not None and len(unique_date_pairs) == 1:
                chosen = best_c
            elif len(date_clauses) == len(need_recs):
                cand = date_clauses[r_idx]
                ok_1to1 = True
                if cand["start_iso"] and cand["end_iso"] and r_term_days:
                    try:
                        span = (
                            datetime.strptime(cand["end_iso"], "%Y-%m-%d").date()
                            - datetime.strptime(cand["start_iso"], "%Y-%m-%d").date()
                        ).days
                        if abs(span - r_term_days) > 10:
                            ok_1to1 = False
                    except ValueError:
                        pass
                if ok_1to1:
                    chosen = cand

            if not chosen:
                continue

            changed = False
            if chosen["start_iso"] and not r.get("start_date"):
                r["start_date"] = chosen["start_iso"]
                changed = True
            if chosen["end_iso"] and (
                not r.get("end_date_iso")
                or (r.get("end_date") or "").startswith("约")
                or "推算" in (r.get("end_date") or "")
            ):
                r["end_date"] = chosen["end_iso"]
                r["end_date_iso"] = chosen["end_iso"]
                changed = True
            elif chosen["start_iso"] and r.get("term_raw") and (
                not r.get("end_date_iso") or (r.get("end_date") or "").startswith("约")
            ):
                est = estimate_end_date(chosen["start_iso"], r["term_raw"])
                if est:
                    r["end_date_iso"] = est
                    r["end_date"] = f"{est}(按{r['term_raw']}推算)"
                    changed = True
            if chosen.get("risk_level") and not r.get("_risk_explicit"):
                r["risk_level"] = chosen["risk_level"]
                r["_risk_explicit"] = True

            if changed:
                r["maturity_status"] = compute_maturity_status(
                    r["record_type"], r.get("end_date") or "", r.get("end_date_iso") or "", r.get("term_raw") or ""
                )

    # Part B: 用合同条款/正文中锚定的显式风险评级（如“风险等级：R1”“产品风险评级：中低风险”）回填未显式标注风险列的记录
    if risk_clauses:
        unique_risks = {c["risk_level"] for c in risk_clauses if c.get("risk_level")}
        buy_recs = [x for x in records if x.get("record_type") == "本次新购"]
        buy_inst_types = {(x.get("institution_main"), x.get("product_type")) for x in buy_recs}
        for r in records:
            if r.get("_risk_explicit"):
                continue
            r_term_days = _term_to_days(r.get("term_raw") or "")
            r_prod = clean_text(r.get("product_name") or "")
            prod_tokens = [
                tok
                for tok in re.findall(r"[A-Za-z]{2,}\d{3,}|\d{3,}", r_prod)
                if tok not in ("2024", "2025", "2026", "2027", "2028")
            ]
            best_rc = None
            best_rs = -1
            for c in risk_clauses:
                score = 0
                if prod_tokens and any(tok in c["context"] for tok in prod_tokens):
                    score += 50
                if c["amount_wan"] is not None and r.get("amount_wan") is not None:
                    if abs(float(c["amount_wan"]) - float(r["amount_wan"])) <= 0.05:
                        score += 30
                c_term_days = _term_to_days(c["term_raw"])
                if r_term_days and c_term_days and abs(r_term_days - c_term_days) <= 3:
                    score += 20
                inst_m = clean_text(r.get("institution_main") or "")
                if inst_m and inst_m != "未披露" and inst_m[:4] in c["context"]:
                    score += 10
                if score > best_rs:
                    best_rs = score
                    best_rc = c

            if best_rc is not None and best_rs >= 20:
                r["risk_level"] = best_rc["risk_level"]
                r["_risk_explicit"] = True
            elif (
                len(unique_risks) == 1
                and r.get("record_type") == "本次新购"
                and (len(buy_recs) == 1 or len(buy_inst_types) == 1)
            ):
                r["risk_level"] = next(iter(unique_risks))
                r["_risk_explicit"] = True

    # 若有任何记录的起息日/到期日被回填，统一刷新本公告内所有记录指纹（保持同公告多笔序号唯一）
    dup_counter: Dict[str, int] = {}
    for rec in records:
        rec.pop("_risk_explicit", None)
        base_k = f"{rec['record_type']}|{rec['institution_main']}|{rec['product_name']}|{rec['amount_wan']}|{rec['start_date']}|{rec['end_date']}"
        dup_counter[base_k] = dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)


def _extract_from_prose(ann: Dict[str, Any], company_name: str, full_text: str) -> List[Dict[str, Any]]:
    """
    兜底解析：针对没有画表格、仅用文字段落披露单笔购买/赎回的公告（如 600713 南京医药 等）
    """
    clean_body = re.sub(r"\s+", "", full_text)
    # 保留换行边界的文本，防止正文键值对“（二）签约银行：... \n（三）产品类型：...”跨行粘连
    line_body = "\n".join(re.sub(r"\s+", "", ln) for ln in (full_text or "").splitlines() if ln.strip())
    records: List[Dict[str, Any]] = []

    # 1. 键值对正文（含“1、产品名称：...”）
    kv_inst = re.search(r"(?:受托方|受托人|签约方名称|发行机构|签约银行|开户银行|合作银行)[：:]([^\n。；;，,]{2,40})", line_body)
    kv_prod = re.search(r"(?:产品名称|理财产品名称|投资产品)[：:]([^\n。；;，,]{2,50})", line_body)
    kv_amt = re.search(r"(?:认购金额|购买金额|投资金额|委托金额|产品金额|本金|赎回金额)[：:](?:人民币)?([\d,.]+\s*[万亿]?元?)", line_body)
    kv_rate = re.search(r"(?:预期年化收益率|预计年化收益率|预计年收益率|年化收益率|年收益率|预期收益率)[：:]([^\n。；;，,]{1,35})", line_body)
    kv_start = re.search(r"(?:起息日|起算日|起始日|认购日|购买日|成立日|投资起始日)[：:](20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)", line_body)
    kv_end = re.search(r"(?:到期日|终止日|赎回日|投资到期日)[：:](20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?|随时[^\n。；;，,]{1,10}|无固定期限)", line_body)
    kv_term = re.search(r"(?:产品期限|存款期限|投资期限|存续期)[：:]([^\n。；;]{1,45})", line_body)
    kv_income = re.search(r"(?:实际收益|获得收益|投资收益|理财收益|利息收入)[：:](?:人民币)?([\d,.]+\s*[万亿]?元?)", line_body)
    kv_risk = re.search(r"(?:产品风险等级|产品风险评级|内部风险评级|风险评定等级|风险等级|风险评级|风险级别|产品风险)(?:评定为|评级为|为|[：:])([^\n。；;，,]{1,28})", line_body)

    if kv_inst and kv_amt:
        inst_raw = re.split(r"[（(][一二三四五六七八九十\d]+[）)]", kv_inst.group(1))[0].strip()
        prod_name = re.split(r"[（(][一二三四五六七八九十\d]+[）)]", kv_prod.group(1))[0].strip() if kv_prod else ""
        amt_raw = kv_amt.group(1)
        amount_wan, currency = parse_amount_wan(amt_raw)
        if amount_wan is not None:
            inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
            y_disp, y_min, y_max = parse_yield_rate(kv_rate.group(1) if kv_rate else "")
            s_disp, s_iso = parse_single_date(kv_start.group(1) if kv_start else "")
            e_disp, e_iso = parse_single_date(kv_end.group(1) if kv_end else "")
            term_raw = kv_term.group(1) if kv_term else ""
            if term_raw and (not s_iso or not e_iso):
                r_s, r_e, r_e_iso, r_t = parse_date_range(term_raw)
                if r_s and r_e_iso:
                    s_disp = s_disp or r_s
                    s_iso = s_iso or r_s
                    e_disp = e_disp or r_e
                    e_iso = e_iso or r_e_iso
                    term_raw = r_t
            if not e_iso and s_iso and term_raw:
                e_iso = estimate_end_date(s_iso, term_raw)
            rec_type = "到期赎回" if (ann.get("ann_category") == "到期赎回" or kv_income) else "本次新购"
            income_wan = parse_income_wan(kv_income.group(1), "", amount_wan) if kv_income else None
            prose_pt = normalize_product_type(prod_name, "")
            prose_fs = normalize_fund_source("", ann.get("fund_source_hint", ""))
            rec = {
                "announcement_id": ann["announcement_id"],
                "sec_code": ann["sec_code"],
                "sec_name": ann["sec_name"],
                "company_name": company_name,
                "market": ann["market"],
                "announce_date": ann["announce_date"],
                "entrusting_party": company_name,
                "record_type": rec_type,
                "maturity_status": compute_maturity_status(rec_type, e_disp, e_iso, term_raw),
                "institution_raw": inst_raw,
                "institution_type": inst_type,
                "institution_main": inst_main or inst_raw,
                "branch_name": branch_name,
                "product_name": prod_name,
                "product_type": prose_pt,
                "product_type_raw": "",
                "risk_level": normalize_risk_level(
                    kv_risk.group(1) if kv_risk else "", prose_pt, "", prod_name, inst_type, prose_fs
                ),
                "amount_wan": amount_wan,
                "amount_raw": amt_raw,
                "currency": currency,
                "yield_rate_raw": y_disp,
                "yield_min": y_min,
                "yield_max": y_max,
                "actual_income_wan": income_wan,
                "actual_yield_pct": None,
                "start_date": s_disp,
                "end_date": e_disp or term_raw,
                "end_date_iso": e_iso,
                "term_raw": term_raw,
                "fund_source": prose_fs,
                "section_title": "正文键值对提取",
                "pdf_url": ann["pdf_url"],
                "ann_title": ann["title"],
                "parse_method": "prose_regex",
            }
            rec["_dup_seq"] = 0
            rec["fingerprint"] = make_fingerprint(rec)
            rec.pop("_dup_seq", None)
            records.append(rec)
            return records

    # 2. 句式A：“向/在/与XX银行(XX支行)购买/认购/赎回...金额XX万元”
    # 3. 句式B：“使用...资金XX万元购买/认购/存入XX银行(XX支行)单位大额存单...” (如 600713 南京医药)
    pat_a = re.compile(
        r"(?:向|在|与|通过)([\u4e00-\u9fa5A-Za-z]{2,26}(?:银行|证券|理财|信托)(?:股份有限公司|有限责任公司|有限公司)?(?:[\u4e00-\u9fa5]{2,14}(?:分行|支行|营业部))?)"
        r"[^。；]{0,35}?(?:购买|认购|办理|存入|赎回|收回)[^。；]{0,40}?"
        r"(?:金额|本金|人民币)?(?:为)?([\d,.]+)\s*(万元|亿元|元)"
    )
    pat_b = re.compile(
        r"(?:使用|以)[^。；]{0,28}?(?:人民币)?([\d,.]+)\s*(万元|亿元|元)[^。；]{0,12}?(?:购买|认购|办理|存入)了?"
        r"([\u4e00-\u9fa5A-Za-z]{2,24}(?:银行|证券|理财|信托)(?:股份有限公司|有限责任公司|有限公司)?(?:[\u4e00-\u9fa5]{2,14}(?:分行|支行|营业部))?)"
        r"([^。；，,]{0,40})"
    )

    matches: List[Tuple[int, int, str, str, str]] = []
    for m in pat_a.finditer(clean_body):
        matches.append((m.start(), m.end(), m.group(1), f"{m.group(2)}{m.group(3)}", ""))
    if not matches:
        for m in pat_b.finditer(clean_body):
            matches.append((m.start(), m.end(), m.group(3), f"{m.group(1)}{m.group(2)}", m.group(4)))

    for idx, (ms, me, inst_raw, amt_raw, tail_prod) in enumerate(matches):
        span_start = max(0, ms - 40)
        span_end = min(len(clean_body), me + 260)
        snippet = clean_body[span_start:span_end]
        # 仅在当前句（以句号/分号为界）内检查额度/授权拦截词，避免上一段“上述额度可滚动使用。”误杀下一段“本次到期赎回”正文！
        rel_pos = ms - span_start
        sent_l = max(snippet.rfind("。", 0, rel_pos), snippet.rfind("；", 0, rel_pos))
        sent_r_cand = [p for p in (snippet.find("。", rel_pos), snippet.find("；", rel_pos)) if p != -1]
        sent_r = min(sent_r_cand) if sent_r_cand else len(snippet)
        cur_sent = snippet[sent_l + 1 : sent_r]
        if any(
            q in cur_sent
            for q in (
                "不超过", "额度", "拟使用", "授权", "审议通过", "最高额",
                "累计", "十二个月", "12个月", "截至本公告", "尚未到期", "未到期余额", "单日最高",
            )
        ):
            continue
        if any(bad in inst_raw for bad in ("累计", "个月", "募集资金", "自有资金", "购买理财", "闲置", "网上银行")):
            continue
        amount_wan, currency = parse_amount_wan(amt_raw)
        if amount_wan is None or amount_wan <= 0:
            continue

        # 优先使用紧跟受托方之后的产品描述（避免误抓“以下简称‘XX子公司’”的引号）
        prod_name = ""
        tail_clean = tail_prod.strip("的 ，,。")
        if tail_clean and any(kw in tail_clean for kw in ("存单", "存款", "理财", "凭证", "计划", "基金", "回购", "信托", "期")):
            prod_name = tail_clean
        if not prod_name:
            for qm in re.finditer(r"(?<!简称)[“《\"]([^”》\"]{2,40})[”》\"]", snippet):
                cand = qm.group(1)
                if cand != "公司" and not cand.endswith(("公司", "有限")):
                    prod_name = cand
                    break
        if not prod_name or len(prod_name) < 2:
            for kw in ("结构性存款", "大额存单", "通知存款", "定期存款", "协定存款", "收益凭证", "国债逆回购", "理财产品"):
                if kw in snippet:
                    prod_name = kw
                    break

        rate_m = re.search(r"(?:收益率|年化|利率)(?:（年化）|\(年化\))?[^\d]{0,8}([\d.]+%?(?:\s*[-~至—/或]\s*[\d.]+%?)?)", snippet)
        y_disp, y_min, y_max = parse_yield_rate(rate_m.group(1) if rate_m else "")

        s_m = re.search(r"(?:起息日|起始日|购买日|认购日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)", snippet)
        e_m = re.search(
            r"(?:(?:到期日|终止日|赎回日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)|已于(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)(?:到期)?赎回)",
            snippet,
        )
        e_m_val = (e_m.group(1) or e_m.group(2)) if e_m else ""
        if s_m or e_m_val:
            s_disp, s_iso = parse_single_date(s_m.group(1)) if s_m else ("", "")
            e_disp, e_iso = parse_single_date(e_m_val) if e_m_val else ("", "")
        else:
            dates = re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", snippet)
            s_disp, s_iso = parse_single_date(dates[0]) if len(dates) >= 1 else ("", "")
            e_disp, e_iso = parse_single_date(dates[1]) if len(dates) >= 2 else ("", "")

        term_m = re.search(r"(?:期限|共)[^\d]{0,4}(\d+[天日个年]+月?)", snippet)
        term_raw = term_m.group(1) if term_m else ""
        if not e_iso and s_iso and term_raw:
            e_iso = estimate_end_date(s_iso, term_raw)

        inc_m = re.search(r"(?:实际收益|获得收益|获得理财收益|理财收益|投资收益|利息)[^\d]{0,8}([\d,.]+)\s*(万元|元)", snippet)
        income_wan = parse_income_wan(f"{inc_m.group(1)}{inc_m.group(2)}", "", amount_wan) if inc_m else None

        is_redeem = any(k in snippet for k in ("已赎回", "到期赎回", "到期收回", "到期兑付", "已收回本金", "收回本金", "赎回，收回")) or (income_wan is not None) or (ann.get("ann_category") == "到期赎回")
        rec_type = "到期赎回" if is_redeem else "本次新购"
        inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
        sn_pt = normalize_product_type(prod_name, "")
        sn_fs = normalize_fund_source(snippet, ann.get("fund_source_hint", ""))
        sn_risk_m = re.search(
            r"(?:产品风险等级|产品风险评级|内部风险评级|风险评定等级|风险等级|风险评级|风险级别|产品风险)(?:评定为|评级为|为|[：:])([^\n。；;，,]{1,28})",
            snippet,
        )

        rec = {
            "announcement_id": ann["announcement_id"],
            "sec_code": ann["sec_code"],
            "sec_name": ann["sec_name"],
            "company_name": company_name,
            "market": ann["market"],
            "announce_date": ann["announce_date"],
            "entrusting_party": company_name,
            "record_type": rec_type,
            "maturity_status": compute_maturity_status(rec_type, e_disp, e_iso, term_raw),
            "institution_raw": inst_raw,
            "institution_type": inst_type,
            "institution_main": inst_main or inst_raw,
            "branch_name": branch_name,
            "product_name": prod_name,
            "product_type": sn_pt,
            "product_type_raw": "",
            "risk_level": normalize_risk_level(
                sn_risk_m.group(1) if sn_risk_m else "", sn_pt, "", prod_name, inst_type, sn_fs
            ),
            "amount_wan": amount_wan,
            "amount_raw": amt_raw,
            "currency": currency,
            "yield_rate_raw": y_disp,
            "yield_min": y_min,
            "yield_max": y_max,
            "actual_income_wan": income_wan,
            "actual_yield_pct": None,
            "start_date": s_disp,
            "end_date": e_disp or term_raw,
            "end_date_iso": e_iso,
            "term_raw": term_raw,
            "fund_source": sn_fs,
            "section_title": "正文语义提取",
            "pdf_url": ann["pdf_url"],
            "ann_title": ann["title"],
            "parse_method": "prose_regex",
        }
        rec["_dup_seq"] = idx
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
        records.append(rec)

    return records


def _looks_like_quota_only(title: str, full_text: str) -> bool:
    t = clean_text(title)
    body = clean_text(full_text[:3500])
    if any(k in t for k in ("进展", "赎回", "收回", "兑付", "到期")):
        return False
    quota_signals = sum(
        1
        for k in (
            "拟使用", "拟利用", "不超过人民币", "不超过", "投资额度", "预计委托理财额度",
            "授权董事长", "授权管理层", "有效期自", "审议通过了", "投资品种",
            "额度内可循环", "循环滚动使用", "滚动使用", "委托理财目的", "增加使用", "额度内",
        )
        if k in body
    )
    # 既然表格引擎已经跑完且未提取到任何产品记录，只要文本含明显额度审议信号即归为额度授权公告
    return quota_signals >= 3


def _merge_and_enrich_summary_records(
    primary_records: List[Dict[str, Any]],
    summary_records: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    将同公告内“尚未到期 / 已到期 / 前十二个月”明细表（summary_records）与常规“本次新购 / 本次赎回”表（primary_records）融合：
      1) 若某笔 summary 记录与 primary 记录为同笔交易（同机构或未披露、同金额±0.05、同交易类型、日期/产品名相容），
         执行 1对1 匹配回填：补齐精确起息日、用精确到期日覆盖“约/推算”到期日、补齐支行与实际收益，不重复输出；
      2) 其余未在 primary 出现过的历史/未到期/已到期真实交易全部保留输出（标记 _summary12m），
         交由 db.py 跨公告智能去重与回填引擎统一入库，彻底消除按10%门槛披露造成的漏录！
    """
    if not summary_records:
        return primary_records

    used_primary = set()
    extras: List[Dict[str, Any]] = []

    def _dates_compatible(p_rec: Dict[str, Any], s_rec: Dict[str, Any]) -> bool:
        ps, pe = (p_rec.get("start_date") or "").strip(), (p_rec.get("end_date_iso") or "").strip()
        ss, se = (s_rec.get("start_date") or "").strip(), (s_rec.get("end_date_iso") or "").strip()
        p_est = (p_rec.get("end_date") or "").startswith("约") or ("推算" in (p_rec.get("end_date") or ""))
        if ps and ss:
            try:
                if abs((datetime.strptime(ps, "%Y-%m-%d").date() - datetime.strptime(ss, "%Y-%m-%d").date()).days) > 5:
                    return False
            except ValueError:
                if ps != ss:
                    return False
        if pe and se:
            try:
                diff = abs((datetime.strptime(pe, "%Y-%m-%d").date() - datetime.strptime(se, "%Y-%m-%d").date()).days)
                tol = 10 if p_est else 5
                if diff > tol:
                    return False
            except ValueError:
                if pe != se:
                    return False
        return True

    for srec in summary_records:
        s_amt = srec.get("amount_wan")
        s_inst = clean_text(srec.get("institution_main") or "")
        s_prod = clean_text(srec.get("product_name") or "")
        s_type = srec.get("record_type") or ""

        best_idx = -1
        best_score = -1
        for i, prec in enumerate(primary_records):
            if i in used_primary:
                continue
            if prec.get("record_type") != s_type:
                continue
            p_amt = prec.get("amount_wan")
            if p_amt is None or s_amt is None or abs(float(p_amt) - float(s_amt)) > 0.05:
                continue
            p_inst = clean_text(prec.get("institution_main") or "")
            if p_inst and s_inst and p_inst != "未披露" and s_inst != "未披露" and p_inst != s_inst:
                continue
            if not _dates_compatible(prec, srec):
                continue

            score = 10
            p_prod = clean_text(prec.get("product_name") or "")
            if p_prod and s_prod:
                if p_prod == s_prod:
                    score += 50
                elif p_prod[:8] == s_prod[:8] or (p_prod in s_prod) or (s_prod in p_prod):
                    score += 30
            if (prec.get("branch_name") or "") == (srec.get("branch_name") or ""):
                score += 10
            if score > best_score:
                best_score = score
                best_idx = i

        if best_idx >= 0:
            used_primary.add(best_idx)
            prec = primary_records[best_idx]
            changed = False
            # 回填精确起息日
            if not (prec.get("start_date") or "").strip() and (srec.get("start_date") or "").strip():
                prec["start_date"] = srec["start_date"]
                changed = True
            # 用精确到期日覆盖空值或“约/推算”到期日
            p_end_disp = prec.get("end_date") or ""
            s_end_iso = (srec.get("end_date_iso") or "").strip()
            s_end_disp = srec.get("end_date") or ""
            s_is_exact = bool(s_end_iso) and not (s_end_disp.startswith("约") or "推算" in s_end_disp)
            p_is_est = (not p_end_disp) or p_end_disp.startswith("约") or ("推算" in p_end_disp)
            if s_is_exact and p_is_est:
                prec["end_date"] = s_end_iso
                prec["end_date_iso"] = s_end_iso
                changed = True
            # 回填更细的分支行/机构/收益率/实际收益
            if (not prec.get("branch_name") or prec["branch_name"] == "未披露") and srec.get("branch_name") and srec["branch_name"] != "未披露":
                prec["branch_name"] = srec["branch_name"]
                changed = True
            if (not prec.get("institution_main") or prec["institution_main"] == "未披露") and srec.get("institution_main") and srec["institution_main"] != "未披露":
                prec["institution_main"] = srec["institution_main"]
                prec["institution_type"] = srec.get("institution_type") or prec.get("institution_type")
                changed = True
            if not prec.get("yield_rate_raw") and srec.get("yield_rate_raw"):
                prec["yield_rate_raw"] = srec["yield_rate_raw"]
                prec["yield_min"] = srec.get("yield_min")
                prec["yield_max"] = srec.get("yield_max")
                changed = True
            if prec.get("actual_income_wan") is None and srec.get("actual_income_wan") is not None:
                prec["actual_income_wan"] = srec["actual_income_wan"]
                changed = True
            if changed:
                prec["maturity_status"] = compute_maturity_status(
                    prec["record_type"], prec.get("end_date") or "", prec.get("end_date_iso") or "", prec.get("term_raw") or ""
                )
        else:
            extras.append(srec)

    combined = list(primary_records) + extras
    # 统一刷新指纹（确保同公告内多笔同字段分笔合同序号唯一）
    dup_counter: Dict[str, int] = {}
    for rec in combined:
        base_k = f"{rec['record_type']}|{rec['institution_main']}|{rec['product_name']}|{rec['amount_wan']}|{rec['start_date']}|{rec['end_date']}"
        dup_counter[base_k] = dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
    return combined


def parse_pdf_announcement(
    ann: Dict[str, Any], pdf_bytes: bytes, llm_fallback_fn=None
) -> Tuple[str, str, str, List[Dict[str, Any]]]:
    full_text, raw_tables = _extract_tables_pymupdf(pdf_bytes)
    clean_len = len(clean_text(full_text))
    if clean_len < 60:
        return (ann["sec_name"], "needs_review", "扫描件或无可用文字层", [])

    company_name = _extract_company_full_name(full_text[:2200], ann["sec_name"])
    is_special_report = ann.get("ann_category") == "专项报告"
    if ann.get("fund_source_hint") in ("", "未注明"):
        ann = dict(ann)
        ann["fund_source_hint"] = normalize_fund_source(full_text[:1500])

    # 专项报告极速预检：若全文不含任何现金管理/理财具体产品关键词，直接跳过（避免无谓的 pdfplumber 开销）
    if is_special_report and not any(
        k in full_text
        for k in (
            "结构性存款", "大额存单", "收益凭证", "理财产品", "通知存款", "协定存款",
            "定期存款", "国债逆回购", "货币基金", "收益型", "银行理财", "券商理财", "现金管理产品",
        )
    ):
        return (company_name, "skipped", "专项报告无现金管理具体产品明细", [])

    def run_table_pipeline(tables: List[ExtractedTable]) -> List[Dict[str, Any]]:
        merged = _merge_cross_page_tables(tables)
        extracted: List[Dict[str, Any]] = []
        summary_tables: List[Tuple[ExtractedTable, List[str], List[List[str]], Dict[str, int]]] = []
        kv_summary_recs: List[Dict[str, Any]] = []

        for tb in merged:
            # 优先识别 2..8 列竖排键值对/多产品对照表（如森霸传感、中鼎股份、设研院）；专项报告跳过防误匹配对照表
            if not is_special_report and tb.rows and 2 <= len(tb.rows[0]) <= 8:
                kv_recs = _try_parse_kv_table(ann, company_name, full_text, tb)
                if kv_recs:
                    if str(kv_recs[0].get("parse_method") or "").endswith("_summary12m"):
                        kv_summary_recs.extend(kv_recs)
                    else:
                        extracted.extend(kv_recs)
                    continue

            header, body_rows = _prepare_table_header_and_body(tb.rows)
            if not header or not body_rows:
                continue
            col_map = _map_header_columns(header)
            t_kind = _classify_table(
                header, col_map, tb.section_heading, tb.context_above, ann.get("ann_category", "")
            )
            if t_kind == "ignore":
                continue
            if t_kind == "special_report":
                recs = _rows_to_records(
                    ann, company_name, full_text, tb, header, body_rows, col_map, "本次新购", special_report=True
                )
                extracted.extend(recs)
                continue
            if t_kind == "summary_12m":
                summary_tables.append((tb, header, body_rows, col_map))
                continue
            rec_type = "到期赎回" if t_kind == "redeem" else "本次新购"
            recs = _rows_to_records(ann, company_name, full_text, tb, header, body_rows, col_map, rec_type)
            extracted.extend(recs)

        # 解析所有 尚未到期 / 已到期 / 前十二个月 明细表：
        # 1) 同公告内与本次新购/赎回匹配上的，回填精确起止日/支行/收益且不重复；
        # 2) 未在本次表出现的历史/未到期/已到期真实交易，作为 _summary12m 输出并交由 db.py 跨公告智能去重入库！
        summary_recs: List[Dict[str, Any]] = list(kv_summary_recs)
        for tb, header, body_rows, col_map in summary_tables:
            s_recs = _rows_to_records(
                ann, company_name, full_text, tb, header, body_rows, col_map, "本次新购", only_recent_window=True
            )
            summary_recs.extend(s_recs)

        if not extracted and summary_recs:
            # 若无本次新购/赎回表（如南京医药正文写赎回+底部12个月表），先试正文提取，再与 summary_recs 融合
            prose_first = _extract_from_prose(ann, company_name, full_text)
            if prose_first:
                extracted = prose_first

        if summary_recs:
            extracted = _merge_and_enrich_summary_records(extracted, summary_recs)

        # 若常规新购记录缺少起息日或到期日为推算值，尝试用同公告「合同主要条款」竖表/正文回填精确日期与风险级别
        if extracted and not is_special_report:
            _enrich_records_from_contract_clauses(extracted, merged, full_text)

        return extracted

    records = run_table_pipeline(raw_tables)

    if is_special_report:
        if not records and any(
            k in full_text
            for k in ("起息日", "到期日", "认购金额", "购买金额", "委托理财金额", "受托方", "受托人", "预期年化")
        ):
            try:
                pb_tables = _extract_tables_pdfplumber(pdf_bytes)
                if pb_tables:
                    records = run_table_pipeline(pb_tables)
            except Exception:
                pass
        if records:
            for r in records:
                r.pop("_risk_explicit", None)
            return (company_name, "parsed", f"专项报告提取{len(records)}条记录", records)
        return (company_name, "skipped", "专项报告无逐笔现金管理明细表", [])

    # 提前识别纯额度授权公告，避免在无任何交易明细表的PDF上浪费慢速 pdfplumber 解析
    if (
        not records
        and _looks_like_quota_only(ann["title"], full_text)
        and not any(
            k in full_text
            for k in ("认购金额", "购买金额", "受托方", "受托人", "产品名称", "理财产品名称", "起息日", "到期日")
        )
    ):
        return (company_name, "quota_only", "额度授权/审议类公告，无具体购买明细", [])

    if not records:
        try:
            pb_tables = _extract_tables_pdfplumber(pdf_bytes)
            if pb_tables:
                records = run_table_pipeline(pb_tables)
        except Exception:
            pass

    if not records and _looks_like_quota_only(ann["title"], full_text):
        return (company_name, "quota_only", "额度授权/审议类公告，无具体购买明细", [])

    if not records:
        records = _extract_from_prose(ann, company_name, full_text)

    if not records and llm_fallback_fn is not None:
        try:
            llm_recs = llm_fallback_fn(ann, company_name, full_text)
            if llm_recs:
                records = llm_recs
        except Exception:
            pass

    if records:
        for r in records:
            r.pop("_risk_explicit", None)
        return (company_name, "parsed", f"提取{len(records)}条记录", records)

    if ann.get("ann_category") in ("待识别", "额度授权") and any(
        k in clean_text(full_text[:2500]) for k in ("拟使用", "拟利用", "额度", "授权", "议案", "预计委托理财")
    ):
        return (company_name, "quota_only", "额度授权类公告（未含单笔产品明细）", [])

    return (company_name, "needs_review", "未识别到标准理财明细表（可能为复杂/无框排版）", [])
