import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import pdfplumber
import pymupdf

from app.normalizer import (
    _has_flexible_clause,
    clean_keep_spaces,
    clean_text,
    compute_maturity_status,
    estimate_end_date,
    extract_product_code_tokens,
    make_fingerprint,
    normalize_fund_source,
    normalize_institution,
    normalize_product_key,
    normalize_product_type,
    normalize_risk_level,
    parse_amount_wan,
    parse_cn_upper_amount_wan,
    parse_date_range,
    parse_explicit_risk_level,
    parse_income_wan,
    parse_single_date,
    parse_yield_rate,
    products_conflict_explicit_codes,
)


# 繁体港股/H股公告金融词汇轻量化转简体映射表（仅当检测到繁体标记字时触发，零外部依赖）
_T2S_PAIRS = (
    "認认 購购 託托 財财 結结 構构 產产 銀银 億亿 萬万 參参 與与 評评 級级 風风 險险 "
    "糧粮 製制 訂订 筆笔 宣宣 佈布 惟惟 撥拨 支支 營营 運运 結结 餘余 條条 項项 類类 屬属 "
    "贖赎 歸归 還还 終终 協协 議议 條条 對对 儲储 證证 計计 劃划 專专 戶户 閒闲 閑闲 "
    "資资 總总 額额 編编 號号 類类 稱称 無无 關关 聯联 連连 帶带 責责 並并 於于 進进 "
    "團团 營营 銷销 廚厨 衛卫 濱滨 蘇苏 閩闽 粵粤 滬沪 廣广 東东 廈厦 門门 寧宁 錫锡 "
    "雲云 華华 國国 際际 機机 發发 預预 實实 幣币 種种 匯汇 掛挂 鉤钩 鈎钩 個个 區区 滾滚 動动 "
    "開开 簽签 約约 單单 體体 範范 圍围 債债 權权 確确 為为 時时 間间 準准 隨随 變变 "
    "將将 業业 績绩 現现 決决 審审 經经 過过 項项 內内 處处 設设 備备 電电 氣气 車车 "
    "鐵铁 橋桥 碼码 頭头 遠远 達达 豐丰 潤润 鴻鸿 銘铭 錦锦 騰腾 鵬鹏 龍龙 寶宝 誠诚 "
    "興兴 順顺 創创 藍蓝 亞亚 農农 郵邮 恆恒 鄭郑 長长 漢汉 陽阳 貴贵 蘭兰 溫温 紹绍 "
    "臺台 灣湾 慶庆 崗岗 羅罗 鹽盐 買买 賣卖 轉转 讓让 兌兑 擔担 負负 請请 閱阅 詳详 "
    "見见 載载 錄录 報报 屆届 滿满 補补 異异 獨独 監监 股股 會会 臨临 適适 則则 須须 "
    "併并 僅仅 數数 據据 顯显 視视 況况 損损 餘余 續续 遞递 說说 書书 該该 茲兹 釋释 "
    "義义 註注 冊册 擁拥 詢询 獲获 規规 從从 優优 調调 換换 選选 擇择 質质 穩稳 靈灵 "
    "護护 綜综 據据 顯显 頁页 複复 雜杂 監监 管管 檔档 案案 權权 益益 帳帐 賬账 標标 "
    "準准 準准 數数 據据 價价 格格 漲涨 跌跌 雙双 層层 階阶 梯梯 鎖锁 閉闭 放放 活活 "
    "歲岁 歷历 史史 錄录 錄录 統统 計计 淨净 值值 浮浮 動动 固固 額额 餘余 額额 劃划 "
    "撥拨 轉转 帳帐 屆届 期期 還还 本本 付付 息息 詳详 細细 說说 明明 稱称 謂谓 簡简 "
    "稱称 屬属 附附 屬属 控控 股股 聯联 營营 合合 營营 獨独 立立 審审 閱阅 核核 數数 "
    "師师 律律 師师 顧顾 問问 辦办 理理 執执 行行 董董 事事 秘秘 書書 主主 席席 總总 "
    "裁裁 經经 理理 廠厂 區区 鎮镇 縣县 鄉乡 村村 島岛 嶺岭 灣湾 峽峡 廈厦 閩闽 贛赣 "
    "陝陕 隴陇 晉晋 冀冀 豫豫 魯鲁 皖皖 浙浙 鄂鄂 湘湘 桂桂 瓊琼 蜀蜀 黔黔 滇滇 藏藏 "
    "遼辽 蒙蒙 疆疆 澳澳 港港 匯汇 豐丰 渣渣 打打 恆恒 生生 東东 亞亚 滙汇 豐丰 臺台 "
    "銀银 郵邮 儲储 農农 商商 興兴 業业 華华 夏夏 光光 大大 浦浦 發发 招招 商商 民民 "
    "生生 平平 安安 廣广 發发 浙浙 商商 渤渤 海海 恆恒 豐丰 信信 託托 證证 券券 資资 "
    "管管 基基 金金 期期 貨货 債债 券券 票票 據据 匯汇 率率 利利 率率 指指 數数 商商 "
    "品品 衍衍 生生 權权 益益 混混 合合 貨货 幣币 現现 金金 管管 理理 委委 託托 理理 "
    "財财 結结 構构 性性 存存 款款 大大 額额 存存 單单 通通 知知 協协 定定 定定 期期 "
    "收收 益益 憑凭 證证 國国 債债 逆逆 回回 購购 集集 合合 計计 劃划 單单 一一 專专 "
    "項项 報报 告告 進进 展展 公公 告告 補补 充充 更更 正正 提提 示示 說说 明明"
)
_T2S_MAP: Dict[int, str] = {}
for _tok in _T2S_PAIRS.split():
    if len(_tok) == 2 and _tok[0] != _tok[1]:
        _T2S_MAP[ord(_tok[0])] = _tok[1]
_TRAD_MARKERS = frozenset("認購託財結構產銀億萬參與評級風險贖歸還協議條儲證劃專戶閒閑資總額編號類稱無關聯個鈎")


def _t2s_finance(text: str) -> str:
    if not text:
        return text
    # 先归一化兼容表意文字（如 HKEX PDF 常见的 U+F98E 年 -> 年, U+F9F1 聯 -> 聯 -> 联）
    norm = unicodedata.normalize("NFKC", text)
    return norm.translate(_T2S_MAP)


# 表格列语义映射词典（顺序即匹配优先级）
COLUMN_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("seq", ("序号", "编号")),
    ("entrusting_party", ("委托方", "认购方", "认购主体", "认购人", "购买方", "实施主体", "投资主体", "委托人", "购买主体", "子公司名称", "公司名称")),
    ("institution", ("受托方", "受托人", "受托机构", "受托银行", "受托银行名称", "受托金融机构", "受托方名称", "签约方", "签约对象", "签约机构", "签约单位", "签订单位", "签约银行", "签约银行名称", "协议方", "参与方", "交易方", "发行银行", "发行主体", "产品发行主体", "产品发行人", "发行机构", "发行方", "发行人", "合作机构", "合作方", "理财机构", "理财银行", "金融机构", "银行名称", "存款银行", "存放银行", "存放机构", "开户银行", "开户行", "存款机构", "销售机构", "代销机构", "机构名称", "资产管理人", "托管人", "管理人", "交易对手", "银行")),
    ("product_name", ("产品名称", "理财产品名称", "投资产品名称", "存款产品", "产品简称", "理财品种", "购买品种", "投资品种", "现金管理产品", "名称")),
    ("risk_level", ("产品风险等级", "产品风险评级", "内部风险评级", "风险等级", "风险评级", "风险评定", "风险水平", "风险级别")),
    ("product_type", ("产品类型", "收益类型", "产品品种", "投资类型", "理财类型", "保本类型", "产品类别", "类型")),
    ("actual_income", ("实际收益", "实际到账收益", "到账收益", "实际损益", "获得收益", "已获收益", "实现收益", "投资收益", "理财收益", "到期收益", "收益金额", "实际获得收益", "利息收入", "实际利息", "利息金额", "理财利息", "存款利息", "实现利息", "本期收益", "报告期收益", "已实现收益")),
    ("unredeemed", ("逾期未收回", "未到期金额", "尚未收回", "未收回本金", "未收回金额", "尚未归还金额", "尚未归还", "未归还金额", "未归还本金", "期末未归还", "期末余额")),
    ("redeem_amount", ("到期赎回情况本金", "赎回本金金额", "收回本金金额", "赎回金额", "收回本金", "赎回本金", "到期收回金额", "已收回本金", "收回金额")),
    ("amount", ("认购金额", "购买金额", "投资金额", "委托金额", "理财金额", "产品金额", "理财本金", "本金", "存款金额", "现金管理金额", "交易金额", "发生额", "资金数额", "认购份额", "购买份额", "投资份额", "本期投入", "本期购买", "本期认购", "金额", "规模")),
    ("actual_yield", ("实际年化", "实际收益率", "实际利率")),
    ("yield_rate", ("年化收益率", "预计年收益率", "预期年化", "预计年化", "预期收益", "预计收益", "收益率", "年收益率", "年化利率", "利率", "业绩比较基准", "基准收益")),
    ("start_date", ("起息日", "起算日", "起始日", "开始日", "起始时间", "开始时间", "委托认购日", "认购（起息）", "认购(起息)", "购买日", "认购日", "成立日", "存入日", "交易日", "买入日", "投资日期", "委托理财起始", "理财起始", "生效日", "协议生效", "计息日", "投资起始", "起息时间", "购买时间")),
    ("end_date", ("到期日", "到息日", "终止日", "结束日", "终止时间", "到期时间", "截止日", "截止时间", "截至日", "截至时间", "赎回日", "赎回时间", "收回日", "到账日", "委托理财终止", "投资到期")),
    ("return_date", ("归还日期", "实际归还日期", "实际归还日", "实际赎回日期", "实际赎回日", "本金归还日期")),
    ("date_range", ("起止日", "起止时间", "投资期限", "理财期限", "产品期限", "持有期限", "投资期间", "理财期间", "投资期", "存续期", "存款期限", "收益计算天数", "计息天数", "投资天数", "实际理财天数", "理财天数", "期限")),
    ("fund_source", ("资金来源", "资金类型", "资金性质")),
    ("trade_dir", ("购买/赎回", "买入/赎回", "申购/赎回")),
    ("is_redeemed", ("是否赎回", "赎回情况", "本金收回情况", "本金及收益收回", "是否到期", "到期状态", "进展情况", "履约情况", "当前状态", "是否收回", "是否如期归还", "是否归还")),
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
    "债券名称",
    "债券简称",
    "到账金额",
    "三方监管协议",
    "受托管理人",
    "募集账户",
    "现金管理类型",  # 上交所12个月按类型聚合表（不含受托银行/产品明细）
)

# 精准的12个月/历史滚动汇总表章节正则（排除“使用期限不超过12个月”之类的授权语句）
SUMMARY_12M_REGEXES = (
    r"(?:最近|前|过去|近)(?:十二|12)个月",
    r"(?:十二|12)个月内.*(?:使用|进行|购买|现金管理|委托理财)",
    r"20\d{2}年\d{1,2}月\d{1,2}日至今.*(?:现金管理|委托理财|理财)",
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

TOTAL_ROW_KEYWORDS = ("合计", "总计", "小计", "汇总", "累计", "共计", "期末余额", "期初余额", "期末未到期余额", "尚未到期余额")


def _is_total_row_label(label: str) -> bool:
    """
    精准判断单元格是否是真正的“合计/小计/汇总/总计”行标签，
    绝不误杀“中国工商银行区间累计型法人人民币结构性存款”等名称含“累计”的真实金融产品！
    """
    s = clean_text(label)
    if not s:
        return False
    # 明确的上交所/深交所表尾额度汇总长标签（如海量数据、中再资环、华宝股份），优先拦截
    if any(
        k in s
        for k in ("目前已使用的", "尚未使用的", "单日最高投入金额", "总理财额度", "总现金管理额度")
    ) or re.search(r"(?:本金|收益|金额)(?:合计|总计|小计)", s):
        return True
    if any(w in s for w in ("存款", "存单", "理财", "银行", "证券", "信托", "基金", "产品", "区间累计", "累计型")):
        return False
    if any(k in s for k in ("合计", "总计", "小计", "汇总")) and any(
        k in s for k in ("累计金额", "逾期未收回", "本金和收益", "未到期金额", "理财金额")
    ):
        return True
    if len(s) > 14:
        return False
    if s in TOTAL_ROW_KEYWORDS or any(
        s.startswith(k)
        for k in ("合计", "总计", "小计", "汇总", "共计", "以上合计", "累计投入", "累计购买", "累计金额", "累计理财", "累计现金")
    ):
        return True
    if s.endswith(("小计", "合计", "总计", "汇总")):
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
            table_y_ranges = [(t.bbox[1], t.bbox[3]) for t in found_sorted]

            def _in_any_table(ly0: float) -> bool:
                return any(ry0 - 1.5 <= ly0 <= ry1 + 1.5 for ry0, ry1 in table_y_ranges)

            line_cursor = 0
            for tb in found_sorted:
                ty0, ty1 = tb.bbox[1], tb.bbox[3]
                above_lines: List[str] = []
                while line_cursor < len(text_lines) and text_lines[line_cursor][0] < ty0 + 2:
                    ly0, _, ln_txt = text_lines[line_cursor]
                    if not _in_any_table(ly0):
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
                ly0, _, ln_txt = text_lines[line_cursor]
                if not _in_any_table(ly0) and _is_heading_line(ln_txt):
                    current_heading = ln_txt
                line_cursor += 1
    finally:
        doc.close()

    return ("\n".join(full_text_parts), tables_out)


def _extract_tables_pdfplumber(
    pdf_bytes: bytes, table_settings: Optional[Dict[str, Any]] = None
) -> List[ExtractedTable]:
    tables_out: List[ExtractedTable] = []
    current_heading = ""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for p_idx, page in enumerate(pdf.pages):
            prev_page_heading = current_heading
            tbs = page.find_tables(table_settings=table_settings) if table_settings else page.find_tables()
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
                tb_heading = prev_page_heading
                if tb.bbox[1] > 0:
                    full_above_crop = page.crop((0, 0, page.width, tb.bbox[1]))
                    full_above_raw = full_above_crop.extract_text() or ""
                    for ln in full_above_raw.splitlines():
                        if _is_heading_line(ln):
                            tb_heading = clean_keep_spaces(ln)
                above_crop = page.crop((0, max(0, tb.bbox[1] - 130), page.width, tb.bbox[1]))
                above_raw = above_crop.extract_text() or ""
                tables_out.append(
                    ExtractedTable(
                        page_idx=p_idx,
                        y0=tb.bbox[1],
                        y1=tb.bbox[3],
                        rows=norm_rows,
                        section_heading=tb_heading,
                        context_above=clean_keep_spaces(above_raw)[-200:],
                        method="pdfplumber_table",
                    )
                )
            txt = page.extract_text() or ""
            for ln in txt.splitlines():
                if _is_heading_line(ln):
                    current_heading = clean_keep_spaces(ln)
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
            if field_name == "institution" and any(bad in h for bad in ("账号", "帐号", "理财产品", "结构性", "存款产品")):
                continue
            if (
                field_name == "institution"
                and h in ("签约方", "签约主体", "协议方")
                and any(
                    any(bk in oh for bk in ("银行", "受托", "金融机构", "合作机构"))
                    for oi, oh in enumerate(cleaned)
                    if oi != col_idx
                )
            ):
                if "entrusting_party" not in mapping:
                    mapping["entrusting_party"] = col_idx
                continue
            if field_name == "amount" and (
                any(k in h for k in ("赎回", "收回", "未到期", "逾期", "减值", "计提", "受限", "尚未归还", "未归还"))
                or ("收益" in h and "本金" not in h)
            ):
                continue
            if field_name == "amount" and "余额" in h and not any(
                k in h for k in ("购买金额", "认购金额", "投资金额", "委托金额", "理财金额", "产品金额", "存入金额", "投入金额")
            ):
                continue
            if field_name == "end_date" and any(k in h for k in ("金额", "余额", "本金")):
                continue
            if field_name == "is_redeemed" and ("金额" in h or "本金金额" in h or h in ("购买/赎回", "买入/赎回", "申购/赎回")):
                continue
            if field_name == "yield_rate" and "实际" in h and "预期" not in h and "预计" not in h:
                continue
            if field_name == "product_name" and any(k in h for k in ("受托", "委托", "公司", "机构", "银行", "项目")):
                continue
            if field_name == "product_type" and any(k in h for k in ("资金", "关联", "机构", "受托人", "委托人", "受托方", "委托方", "发行方", "发行人", "签约方")):
                continue
            if field_name == "date_range" and any(k in h for k in ("起息", "到期", "到息", "开始", "结束", "起始", "终止", "截止", "截至", "归还")):
                continue
            if field_name == "redeem_amount" and any(k in h for k in ("逾期", "未收回", "尚未收回", "未到期", "减值")):
                continue
            if field_name == "redeem_amount" and "赎回" in h and "本金" in h:
                mapping[field_name] = col_idx
                break
            if any(k in h for k in keywords):
                mapping[field_name] = col_idx
                break

    # 二次兜底：处理专项报告/进展表常见的简写列名（如“机构”“类别”）及以“余额/未到期金额/截止日余额”作为唯一金额列的持仓明细表
    for col_idx, h in enumerate(cleaned):
        if not h or col_idx in mapping.values():
            continue
        if "institution" not in mapping and h in ("机构", "受托", "金融机构", "合作银行/机构"):
            mapping["institution"] = col_idx
        elif "product_type" not in mapping and (h == "类别" or (h.endswith("类别") and not any(b in h for b in ("资金", "项目", "账户")))):
            mapping["product_type"] = col_idx

    if "amount" not in mapping and "redeem_amount" not in mapping:
        has_acct_col = any(("账号" in ch or "帐号" in ch) for ch in cleaned)
        has_deal_cols = any(k in mapping for k in ("product_name", "product_type")) and any(
            k in mapping for k in ("start_date", "end_date", "date_range", "yield_rate", "actual_income", "is_redeemed")
        )
        if not has_acct_col or has_deal_cols:
            if "unredeemed" in mapping and not any(
                b in cleaned[mapping["unredeemed"]] for b in ("逾期", "专户", "账户")
            ):
                mapping["amount"] = mapping["unredeemed"]
            else:
                for col_idx, h in enumerate(cleaned):
                    if not h or col_idx in mapping.values():
                        continue
                    if any(b in h for b in ("专户余额", "账户余额", "余额上限", "最高余额", "期初余额", "累计余额", "留存额度")):
                        continue
                    if "余额" in h or "基本存款额度" in h:
                        mapping["amount"] = col_idx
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
        "序号", "受托方", "受托人", "受托机构", "受托银行", "受托金融", "委托方", "签约方", "签约单位", "签订单位", "协议方",
        "签约银行", "存放银行", "银行名称", "机构名称", "产品发行主体", "产品发行人",
        "发行主体", "认购主体", "产品名称", "购买品种", "投资品种", "产品类型", "收益类型",
        "产品金额", "投资金额", "认购金额", "购买金额", "委托金额", "理财金额", "赎回金额", "赎回本金", "尚未归还",
        "资金数额", "认购份额", "未到期金额", "截止日余额", "期末余额", "本期投入", "本期收益",
        "金额（", "金额(", "余额（", "余额(", "预计年化", "预期年化", "年化收益率", "预计年收益率", "预计收益率",
        "实际收益", "投资收益", "理财收益", "到期收益", "收益金额", "利息金额",
        "起息日", "到期日", "到息日", "起始日", "终止日", "截止日", "截至日", "归还日", "认购日", "成立日", "赎回日",
        "产品期限", "持有期限", "资金来源", "关联交易", "关联关系", "是否赎回", "本金收回情况",
        "投资方向", "风险等级", "风险评级",
    )
    hits = 0
    for cell in row:
        c = clean_text(cell)
        if not c:
            continue
        if c == "银行" or any(k in c for k in header_tokens):
            hits += 1
    return hits >= 3


def _looks_like_split_header_tail(row: List[str]) -> bool:
    """
    判断跨页首行是否是被分页腰斩的表头下半截，例如 ['称', '', '', '（万元）', '率（%）', '', '', '', '', '为关联交易']
    绝不误杀包含日期残片（'26日'/'04'/'年11月10日'/'月8日'）、机构/分行残片或 1~2 字数据微行（'结构'/'款'/'日'/'产品'）！
    """
    non_empty = [clean_text(c) for c in row if clean_text(c)]
    if not non_empty:
        return False
    _date_frag_re = re.compile(
        r"^(?:年\d{1,2}月\d{1,2}日|月\d{1,2}日|\d{1,2}月\d{1,2}日|\d{1,2}日|日|月|\d{1,2}[-./]\d{1,2}|\d{1,2})$"
    )
    for c in non_empty:
        if re.search(r"20\d{2}|\d{3,}|[%％]", c):
            return False
        if _date_frag_re.fullmatch(c):
            return False
        if any(
            d in c
            for d in (
                "分行", "支行", "营业部", "营业室", "有限公司", "银行", "证券", "信托",
                "财产品", "定期限", "无固定", "募集资金", "自有资金", "全部收回", "已赎回",
            )
        ):
            return False
        if c in ("到期", "已到期", "未到期", "赎回", "收回"):
            return False

    tail_tokens = (
        "称", "名称", "元）", "万元）", "（万元）", "（元）", "（%）", "(万元)", "(元)", "(%)", "率（%）", "率(%)",
        "收益率", "实际年", "方向", "联交易", "为关联交易", "来源", "类型", "日期", "期限", "情况", "金额",
        "余额（", "余额(",
    )
    strong_tokens = (
        "名称", "万元）", "（万元）", "（元）", "（%）", "(万元)", "(元)", "(%)", "率（%）", "率(%)",
        "收益率", "实际年", "联交易", "为关联交易", "余额（", "余额(",
    )
    explicit_hits = 0
    strong_hits = 0
    fill_hits = 0
    for c in non_empty:
        if len(c) <= 10 and any(t in c for t in tail_tokens) and not any(d in c for d in ("产品", "存款", "存单", "定期限")):
            explicit_hits += 1
            if any(st in c for st in strong_tokens):
                strong_hits += 1
        elif len(c) <= 2 and not re.search(r"\d", c):
            fill_hits += 1

    if len(non_empty) == 1:
        return strong_hits >= 1
    if explicit_hits == 0:
        return False
    if len(non_empty) >= 3 and explicit_hits < 2 and strong_hits == 0:
        return False
    return (explicit_hits + fill_hits) >= len(non_empty) * 0.7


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
    # 若新行自己是重复表头或表头碎片，绝不是数据续行
    if _is_header_like_row(next_row) or _looks_like_split_header_tail(next_row):
        return False
    if any(
        len(clean_text(c)) <= 12
        and not any(pk in clean_text(c) for pk in ("挂钩", "国债", "看涨", "看跌", "结构", "存款", "存单", "理财"))
        and any(hk in clean_text(c) for hk in ("预计年化", "预期年化", "赎回本金", "认购金额", "购买金额", "到期收益", "起息日", "到期日", "产品名称", "产品类型", "资金来源"))
        for c in next_row
    ):
        return False

    # 若新行自己带有明确的序号，说明是新的一行，不是续行
    amt_idx = col_map.get("amount")
    red_idx = col_map.get("redeem_amount")
    seq_idx = col_map.get("seq")
    inst_idx = col_map.get("institution")
    start_idx = col_map.get("start_date")
    end_idx = col_map.get("end_date")
    yield_idx = col_map.get("yield_rate")
    prod_idx = col_map.get("product_name")

    if seq_idx is not None and seq_idx < len(next_row) and re.fullmatch(r"\d+", clean_text(next_row[seq_idx])):
        return False

    first_ne = next((clean_text(c) for c in next_row if clean_text(c)), "")
    if _is_total_row_label(first_ne):
        return False

    def _cell(r: List[str], idx: Optional[int]) -> str:
        return clean_text(r[idx]) if (idx is not None and idx < len(r)) else ""

    prev_amt = _cell(prev_row, amt_idx) or _cell(prev_row, red_idx)
    next_amt = _cell(next_row, amt_idx) or _cell(next_row, red_idx)
    prev_has_amt = bool(prev_amt and re.search(r"\d", prev_amt))
    next_has_amt = bool(next_amt and re.search(r"\d", next_amt))

    next_inst = _cell(next_row, inst_idx)
    next_start = _cell(next_row, start_idx)
    next_end = _cell(next_row, end_idx)
    next_yield = _cell(next_row, yield_idx)
    next_prod = _cell(next_row, prod_idx)
    prev_seq = _cell(prev_row, seq_idx)
    prev_start = _cell(prev_row, start_idx)
    prev_end = _cell(prev_row, end_idx)
    prev_yield = _cell(prev_row, yield_idx)

    _date_tail_re = re.compile(
        r"^(?:[-./]?\d{1,2}[-./]\d{1,2}|[-./]\d{1,2}|年\d{1,2}月\d{1,2}日|\d{1,2}月\d{1,2}日|月\d{1,2}日|\d{1,2}日|日|月)$"
    )
    # 若新行在起息日或到期日列已自带完整日期且上一行对应列也已有完整日期，必为独立新交易（如金额写“账户日终余额”的协定/通知存款行），绝不可误拼为续行！
    _prev_s_ok = bool(prev_start and parse_single_date(prev_start)[1])
    _prev_e_ok = bool(prev_end and parse_single_date(prev_end)[1])
    _next_s_ok = bool(next_start and parse_single_date(next_start)[1])
    _next_e_ok = bool(next_end and parse_single_date(next_end)[1])
    if (_next_s_ok and _prev_s_ok) or (_next_e_ok and _prev_e_ok):
        return False
    has_date_tail = bool(
        (next_start and _date_tail_re.fullmatch(next_start))
        or (next_end and _date_tail_re.fullmatch(next_end))
        or (prev_start and not _prev_s_ok and next_start and bool(parse_single_date(prev_start + next_start)[1]))
        or (prev_end and not _prev_e_ok and next_end and bool(parse_single_date(prev_end + next_end)[1]))
        or (prev_start and re.search(r"[/.\-月]$", prev_start) and next_start and re.fullmatch(r"\d{1,2}日?", next_start))
        or (prev_end and re.search(r"[/.\-月]$", prev_end) and next_end and re.fullmatch(r"\d{1,2}日?", next_end))
    )
    has_inst_tail = bool(
        next_inst
        and (
            next_inst.startswith(("行", "有限公司", "股份有限公司", "份", "司", "支行", "分行", "营业部", "营业室"))
            or (
                _cell(prev_row, inst_idx).endswith(("银", "股", "股份", "有限", "分", "支"))
                and not re.match(r"^(?:中国|招商|兴业|中信|民生|华夏|广发|平安|浙商|上海|江苏|宁波|杭州|北京|南京|苏州)", next_inst)
            )
        )
    )
    has_yield_tail = bool(
        next_yield
        and (
            next_yield.startswith(("-", "－", "%", "％"))
            or (
                prev_yield
                and prev_yield.endswith(("-", "－", "~", "至", "/", "或"))
                and re.match(r"^\d+(?:\.\d+)?[%％]?", next_yield)
            )
        )
    )

    if next_has_amt:
        # 情况A：金额折算括号跨页续行（如华利集团：prev='1,100亿印尼'/'225亿印', next='盾（约4,157.01万人民币）'/'尼盾（约902.9万人民币）'）
        if prev_has_amt and (
            (next_amt.startswith(("盾", "尼盾", "南盾", "越南盾", "美元", "港元", "港币", "泰铢", "韩元", "日元", "欧元", "英镑", "元", "人民币", "万人民币", "（", "(")) and not re.match(r"^\d", next_amt))
            or (("（" in prev_amt and "）" not in prev_amt) or ("(" in prev_amt and ")" not in prev_amt))
        ):
            return True
        # 情况B：金额千分位/末位小数被分页劈落到下一页（如江天科技 '2,500.0'+'0'、皓元医药 '60,000,'+'000.00'、希荻微 '3,000.'+'00'）
        if (
            prev_has_amt
            and (
                (re.search(r"[.,]\d?$", prev_amt) and re.fullmatch(r"\d{1,3}(?:,\d{3})*(?:\.\d{1,4})?|\.\d{1,4}", next_amt))
                or (re.search(r"\d$", prev_amt) and re.fullmatch(r"[.,]\d{1,4}", next_amt))
            )
            and (has_date_tail or has_inst_tail or has_yield_tail or prev_amt.endswith((",", ".")) or next_amt.startswith((",", ".")))
        ):
            return True
        # 情况C：跨页劈行时整笔金额落在下一页下半截，而上一页上半截无金额数字（如奥雅股份、一心堂）
        if not prev_has_amt and (
            has_date_tail
            or has_inst_tail
            or has_yield_tail
            or (bool(prev_seq) and not next_start and not next_end and (not next_prod or has_inst_tail))
        ):
            return True
        return False

    # 如果金额列在上一行有数值而在本行是空的，高度疑似被劈开的跨页行！
    if prev_has_amt:
        non_empty_cnt = sum(1 for c in next_row if clean_text(c))
        if non_empty_cnt == 0:
            return False
        return True

    # 兜底：检查是否存在残缺日期片段（如 '日', '16日', '11月20日' 缺年份）或机构尾缀
    if has_date_tail or has_inst_tail:
        return True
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


_SSE_META_BANNER_KEYS = (
    "发行名称",
    "募集资金到账时间",
    "募集资金到账日期",
    "本次报告期",
    "发行类型",
    "单位名称",
    "公司名称",
    "募集资金来源",
    "募资名称",
)


def _is_sse_meta_banner_row(row: List[str]) -> bool:
    """识别上交所 2025/2026 新版专项报告表格顶部内嵌的表题/元信息横幅行（表题/单位名称/发行名称/募集资金到账时间/本次报告期）。"""
    nes = [clean_text(c) for c in row if clean_text(c)]
    if not nes or len(nes) > 4:
        return False
    return nes[0] in _SSE_META_BANNER_KEYS or any(
        nes[0].startswith(k)
        for k in (
            "发行名称", "募集资金到账时间", "募集资金到账日期", "单位名称", "公司名称",
            "募集资金现金管理明细表", "现金管理明细表", "募集资金现金管理情况",
            "募集资金存储情况表", "募集资金基本情况表", "募集资金现金管理审核情况表",
            "节余募集资金使用情况表", "募集资金使用情况对照表", "超募资金使用情况",
        )
    )


def _strip_leading_meta_rows(rows: List[List[str]]) -> List[List[str]]:
    """若表格顶部为 1~6 行上交所表题/元信息横幅（表题/单位名称/发行名称/到账时间等）且紧跟真实表头行，剥离横幅行返回净表。"""
    if len(rows) < 2:
        return rows
    idx = 0
    while idx < min(6, len(rows) - 1) and _is_sse_meta_banner_row(rows[idx]):
        idx += 1
    if idx == 0:
        return rows
    rest = rows[idx:]
    if _is_header_like_row(rest[0]) or len(_map_header_columns(rest[0])) >= 3:
        return rest
    if len(rest) >= 2:
        comb = _concat_rows(rest[0], rest[1])
        if _is_header_like_row(comb) or len(_map_header_columns(comb)) >= 4:
            return rest
    return rows


def _find_effective_header_row(rows: List[List[str]]) -> List[str]:
    """返回表格用于跨页对齐与续行判断的有效表头行（自动跳过上交所顶部 发行名称/到账时间 元信息行或单单元格表题横幅）。"""
    if not rows:
        return []
    stripped = _strip_leading_meta_rows(rows)
    if len(stripped) >= 2 and not _is_header_like_row(stripped[0]) and _is_header_like_row(stripped[1]):
        return stripped[1]
    return stripped[0]


def _align_rows_to_prev_header(prev_header: List[str], tb_rows: List[List[str]]) -> Optional[List[List[str]]]:
    """
    若跨页续表因 PDF 空列导致列数略有差异（如 9 列 vs 11 列含 2 个空白列），
    但表头非空列与上一页表头完全一致，则按非空列索引映射对齐为上一页同等列数。
    严禁对 2 单元格元信息横幅（如 ['发行名称', '2023年首次公开发行股份']）误触发列对齐截断！
    """
    if not prev_header or not tb_rows:
        return None
    prev_ne = [(i, clean_text(c)) for i, c in enumerate(prev_header) if clean_text(c)]
    if len(prev_ne) < 3 or not _is_header_like_row(prev_header):
        return None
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
        same_page = tb.page_idx == prev.page_idx
        near_top = tb.y0 < 200
        no_new_section = (not tb.section_heading) or (tb.section_heading == prev.section_heading)

        # 上交所新版表格页尾孤立元信息行（如仅剩1~2行 ['发行名称', '...'] 在上页底部，正文11列表头从下一页顶部开始）：
        # 将上页表题/单位上下文透传给下页完整表，避免把11列表错并入2列残片！
        prev_is_meta_stub = len(prev.rows) <= 2 and all(_is_sse_meta_banner_row(r) for r in prev.rows)
        if (
            prev_is_meta_stub
            and adjacent_page
            and near_top
            and (_is_sse_meta_banner_row(tb_rows[0]) or _is_header_like_row(tb_rows[0]))
        ):
            if prev.context_above and (not tb.context_above or "单位" not in tb.context_above):
                tb.context_above = f"{prev.context_above} | {tb.context_above}".strip(" |")
            if not tb.section_heading:
                tb.section_heading = prev.section_heading
            merged[-1] = tb
            continue

        # 若新表自身以“发行名称 / 募集资金到账时间”开头，或表前上下文明确开启了新表题（如 募集资金现金管理明细表），
        # 必为独立新表（绝不可与上一张 审核情况表/上一发行批次表 合并！）
        tb_ctx_clean = clean_text(tb.context_above)
        tb_starts_new_table = _is_sse_meta_banner_row(tb_rows[0]) or bool(
            re.search(
                r"(?:募集资金现金管理明细表|募集资金现金管理审核情况表|募集资金存储情况表|超募资金使用情况明细表|临时补充流动资金明细表|募集资金基本情况表)",
                tb_ctx_clean,
            )
        )
        if tb_starts_new_table:
            merged.append(tb)
            continue

        eff_prev_hdr = _find_effective_header_row(prev.rows)
        prev_is_header_only = (
            len(prev.rows) <= 3
            and all(not _looks_like_data_row(r) for r in prev.rows)
            and (_is_header_like_row(eff_prev_hdr) or len(_map_header_columns(eff_prev_hdr)) >= 4)
        )
        # 若上一页仅留有纯表头（0 行数据），且下一页顶部同列数紧跟真实数据行（如泰禾智能、山河药辅），
        # 即使页眉/表内小标题改变了 section_heading，也允许无条件合并表头与表体！
        if (
            not no_new_section
            and prev_is_header_only
            and adjacent_page
            and near_top
            and _looks_like_data_row(tb_rows[0])
            and not _is_header_like_row(tb_rows[0])
        ):
            no_new_section = True

        # 同页分段续表继承表头（如博实结专项报告：p3 顶1行表头 + 同页紧邻“2025年投资/2026年投资”无表头子表）：
        # 仅当同页、同列数、同章节、上表具备有效表头，且新表首行是真实数据行（非新表头）时合并，防止落入无表头推断误把元收益当本金！
        if (
            same_page
            and same_cols
            and no_new_section
            and len(tb_rows[0]) >= 5
            and (_is_header_like_row(eff_prev_hdr) or len(_map_header_columns(eff_prev_hdr)) >= 4)
            and _looks_like_data_row(tb_rows[0])
            and not _is_header_like_row(tb_rows[0])
            and not _is_sse_meta_banner_row(tb_rows[0])
        ):
            prev.rows.extend(tb_rows)
            prev.y1 = max(prev.y1, tb.y1)
            continue

        # 若因幽灵空白列或表头/数据错位列导致列数不同，但跨页表头一致、去空列或清理错位列后列数一致，自动对齐列索引
        if not same_cols and adjacent_page and near_top and no_new_section:
            aligned = _align_rows_to_prev_header(eff_prev_hdr, tb_rows)
            if aligned:
                tb_rows = aligned
                same_cols = True
            else:
                stripped_tb = _strip_empty_columns(tb_rows)
                if stripped_tb and len(stripped_tb[0]) == len(prev.rows[0]):
                    tb_rows = stripped_tb
                    same_cols = True
                else:
                    stripped_prev = _strip_empty_columns(prev.rows)
                    if stripped_tb and stripped_prev and len(stripped_tb[0]) == len(stripped_prev[0]):
                        prev.rows = stripped_prev
                        eff_prev_hdr = _find_effective_header_row(prev.rows)
                        tb_rows = stripped_tb
                        same_cols = True
                    elif stripped_tb and (_is_header_like_row(eff_prev_hdr) or len(_map_header_columns(eff_prev_hdr)) >= 4):
                        # 若上表在清理错位列后（如华亚智能 9->8列、精测电子 11->10列）与下页去空列后列数完全一致，合并！
                        ph_clean, pb_clean = _prepare_table_header_and_body(prev.rows)
                        if ph_clean and len(ph_clean) == len(stripped_tb[0]):
                            prev.rows = [ph_clean] + pb_clean
                            eff_prev_hdr = ph_clean
                            tb_rows = stripped_tb
                            same_cols = True

        # 特殊：2列 KV 竖表跨页续表（无新“事项X”标题，且下一页首行不是一份新协议的开头！）
        if len(tb_rows[0]) == 2 and same_cols and adjacent_page and near_top and no_new_section:
            first_k = clean_text(tb_rows[0][0])
            first_v = clean_text(tb_rows[0][1])
            prev_keys = {clean_text(r[0]) for r in prev.rows if len(r) > 0 and clean_text(r[0])}
            starts_new_kv = (
                bool(re.match(r"^[（(]?[1一][）)]", first_k))
                or bool(re.search(r"第\d+份.*协议", first_v))
                or (bool(first_k) and first_k in prev_keys)
            )
            if not starts_new_kv:
                prev.rows.extend(tb_rows)
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

        if same_cols and adjacent_page and near_top and no_new_section:
            first_row = tb_rows[0]
            col_map = _map_header_columns(eff_prev_hdr)

            # 情况1：上一页只来得及放了1行表头，下一页第0行是表头下半截（含“委托理”+“财产品类型/财金额/财起始日期”被分页腰斩的北交所表头！）
            _comb_hdr_1 = _concat_rows(prev.rows[0], first_row) if len(prev.rows) == 1 else []
            _is_split_hdr_1 = len(prev.rows) == 1 and (
                _looks_like_split_header_tail(first_row)
                or (
                    not _looks_like_data_row(prev.rows[0])
                    and not _looks_like_data_row(first_row)
                    and [clean_text(c) for c in first_row] != [clean_text(c) for c in prev.rows[0]]
                    and len(_map_header_columns(_comb_hdr_1)) > len(_map_header_columns(prev.rows[0]))
                )
            )
            if _is_split_hdr_1:
                prev.rows[0] = _comb_hdr_1
                prev.rows.extend(tb_rows[1:])
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

            # 情况2：下一页重复了完整表头（注意：表头后的第一行 data_rows[0] 仍可能是上一页末行被腰斩的下半截！）
            if [clean_text(c) for c in first_row] == [clean_text(c) for c in eff_prev_hdr] or _is_header_like_row(first_row):
                data_rows = tb_rows[1:]
                if data_rows and len(prev.rows) >= 2 and not _is_header_like_row(prev.rows[-1]) and _looks_like_split_data_tail(prev.rows[-1], data_rows[0], col_map):
                    prev.rows[-1] = _concat_rows(prev.rows[-1], data_rows[0])
                    prev.rows.extend(data_rows[1:])
                else:
                    prev.rows.extend(data_rows)
                prev.page_idx = tb.page_idx
                prev.y1 = tb.y1
                continue

            # 情况3：下一页第0行是上一页最后一行数据被分页劈开的下半截（绝不把数据首行拼到纯表头行上！）
            if len(prev.rows) >= 2 and not _is_header_like_row(prev.rows[-1]) and _looks_like_split_data_tail(prev.rows[-1], first_row, col_map):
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


def _looks_like_data_row(row: List[str]) -> bool:
    joined = "".join(clean_text(c) for c in row)
    if not joined:
        return False
    if re.search(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}|(?<!\d)20\d{6}(?!\d)", joined):
        return True
    for cell in row:
        c = clean_text(cell)
        if not c or "12个月" in c:
            continue
        if re.search(r"(?:^|\D)\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?:^|\D)\d+\.\d+%?|^\d{3,}$", c):
            return True
    first_ne = next((clean_text(c) for c in row if clean_text(c)), "")
    non_empty_cnt = sum(1 for c in row if clean_text(c))
    if re.fullmatch(r"\d{1,3}", first_ne) and non_empty_cnt >= 3 and not _is_header_like_row(row):
        return True
    return False


def _merge_shifted_header_value_cols(
    header: List[str], body_rows: List[List[str]]
) -> Tuple[List[str], List[List[str]]]:
    """
    修复 PyMuPDF 在居中窄列/合并单元格表格中产生的“表头列与数据列左右错位相邻”问题
    （典型案例：天玑科技、曼卡龙、冠中生态：表头在 col+1 但数据全在空表头的 col）：
      1) 先剔除表头与数据均全空的幽灵列；
      2) 若相邻两列一列仅有表头无数据、另一列仅有数据无表头，则自动合并为同一列。
    """
    if not header or not body_rows:
        return (header, body_rows)
    ncols = max(len(header), max(len(r) for r in body_rows))
    hdr = list(header) + [""] * (ncols - len(header))
    brows = [list(r) + [""] * (ncols - len(r)) for r in body_rows]

    hdr_has = [bool(clean_text(hdr[c])) for c in range(ncols)]
    # 统计数据列是否非空时，剔除跨页重复表头、碎片行与合计行（防止合计行/重复表头干扰空列识别，如天玑科技 T1、航天彩虹）
    real_brows = [
        r for r in brows
        if not _is_header_like_row(r)
        and not _looks_like_split_header_tail(r)
        and not _is_total_row_label(next((clean_text(x) for x in r if clean_text(x)), ""))
    ]
    chk_brows = real_brows if real_brows else brows
    body_has = [any(bool(clean_text(r[c])) for r in chk_brows) for c in range(ncols)]

    # 1. 剔除表头与数据均全空的列
    keep = [c for c in range(ncols) if hdr_has[c] or body_has[c]]
    if len(keep) < ncols:
        hdr = [hdr[c] for c in keep]
        brows = [[r[c] for c in keep] for r in brows]
        hdr_has = [hdr_has[c] for c in keep]
        body_has = [body_has[c] for c in keep]
        ncols = len(keep)

    # 1.5 整表列错位还原（如中直股份 20列：非空表头列数 == 非空数据列数 >= 4，但超半数表头与数据落在错开的不同列索引上）
    hdr_cols = [c for c in range(ncols) if hdr_has[c]]
    body_cols = [c for c in range(ncols) if body_has[c]]
    overlap_cnt = sum(1 for c in range(ncols) if hdr_has[c] and body_has[c])
    if len(hdr_cols) >= 4 and len(hdr_cols) == len(body_cols) and overlap_cnt < len(hdr_cols) * 0.5:
        aligned_hdr = [hdr[c] for c in hdr_cols]
        aligned_brows = [[r[c] for c in body_cols] for r in brows]
        return (aligned_hdr, aligned_brows)

    # 2. 合并相邻的 (空表头/碎片表头+有数据) 与 (有表头+全空数据) 错位列对
    _frag_hdr_tokens = (
        "（万元）", "(万元)", "（元）", "(元)", "（%）", "(%)", "万元）", "元）", "万元)", "元)",
        "类型", "名称", "收益率", "收益", "日期", "期限", "金额", "余额", "额", "率", "情况",
    )

    def _is_hdr_frag(s: str) -> bool:
        c = clean_text(s)
        return bool(c) and len(c) <= 6 and (
            c.startswith(("（", "(")) or c in _frag_hdr_tokens or c.endswith(("（万", "(万", "（元", "(元"))
        )

    new_hdr: List[str] = []
    col_sources: List[Tuple[int, int]] = []  # (hdr_col_idx, body_col_idx)
    c = 0
    while c < ncols:
        if (
            c + 1 < ncols
            and (not hdr_has[c])
            and body_has[c]
            and hdr_has[c + 1]
            and (not body_has[c + 1])
        ):
            new_hdr.append(hdr[c + 1])
            col_sources.append((c + 1, c))
            c += 2
        elif (
            c + 1 < ncols
            and hdr_has[c]
            and (not body_has[c])
            and (not hdr_has[c + 1])
            and body_has[c + 1]
        ):
            new_hdr.append(hdr[c])
            col_sources.append((c, c + 1))
            c += 2
        elif (
            c + 1 < ncols
            and body_has[c]
            and _is_hdr_frag(hdr[c])
            and hdr_has[c + 1]
            and (not body_has[c + 1])
        ):
            # 如 *ST天创：col 3='类型'(body='结构性存款') + col 4='产品'(body='') -> '产品类型'；col 6='（万元）'(body='2,000') + col 7='金额'(body='') -> '金额（万元）'
            comb_h = clean_keep_spaces(f"{hdr[c + 1]}{hdr[c]}") if clean_text(hdr[c]).startswith(("（", "(")) or clean_text(hdr[c]) in ("类型", "名称", "收益率", "额", "率") else clean_keep_spaces(f"{hdr[c]}{hdr[c + 1]}")
            new_hdr.append(comb_h)
            col_sources.append((c, c))
            c += 2
        elif (
            c + 1 < ncols
            and hdr_has[c]
            and (not body_has[c])
            and body_has[c + 1]
            and _is_hdr_frag(hdr[c + 1])
        ):
            comb_h = clean_keep_spaces(f"{hdr[c]}{hdr[c + 1]}")
            new_hdr.append(comb_h)
            col_sources.append((c + 1, c + 1))
            c += 2
        else:
            new_hdr.append(hdr[c])
            col_sources.append((c, c))
            c += 1

    if len(new_hdr) == ncols:
        return (hdr, brows)
    new_brows = [[r[b_idx] for _, b_idx in col_sources] for r in brows]
    return (new_hdr, new_brows)


_HEADER_CONT_TOKENS = (
    "受托", "委托", "方名", "名称", "称", "产品", "类型", "型", "金额", "本金", "余额",
    "（万", "(万", "万元", "元）", "元)", "（%）", "(%)", "起始", "终止", "起息", "到期", "截止",
    "日期", "时间", "期限", "收益", "年化", "利率", "率", "资金", "来源", "方向", "投向",
    "关联", "交易", "赎回", "收回", "情况", "状态", "备注", "序号", "编号", "主体", "机构",
    "风险", "等级", "评级", "签约", "发行", "开户", "是否", "为关", "联方", "联交", "易",
    "损益", "查询", "概述", "报酬", "减值", "程序", "参考", "实际", "预期", "预计", "财",
)
_DATA_VALUE_STOP_TOKENS = (
    "银行", "证券", "信托", "支行", "分行", "营业部", "股份", "有限", "公司", "存款", "存单",
    "保本", "非保本", "浮动", "固定", "招商", "兴业", "中信", "民生", "华夏", "广发", "平安",
    "浙商", "工商", "农业", "建设", "交通", "浦发", "光大", "邮储",
)


def _is_header_continuation_row(row: List[str]) -> bool:
    """判断多行拆分表头的后续微行（如合肥高科/宗申动力），严格拦截真实数据微行（如博迅生物 ['','','招商']）。"""
    nes = [clean_text(c) for c in row if clean_text(c)]
    if not nes:
        return False
    joined = "".join(nes)
    if re.search(r"20\d{2}|\d{3,}", joined):
        return False
    if any(tok in joined for tok in _DATA_VALUE_STOP_TOKENS):
        # 仅当本行明确属于多列表头行（如含“银行名称/证券代码”等 >=3 个表头词）才例外
        if not _is_header_like_row(row):
            return False
    hits = sum(1 for c in nes if len(c) <= 14 and any(t in c for t in _HEADER_CONT_TOKENS))
    return hits >= 1


def _prepare_table_header_and_body(rows: List[List[str]]) -> Tuple[List[str], List[List[str]]]:
    if not rows:
        return ([], [])

    # 0. 剥离上交所 2025/2026 新版专项报告表格顶部内嵌的 1~4 行元信息横幅（发行名称 / 募集资金到账时间 / 本次报告期）
    rows = _strip_leading_meta_rows(rows)

    # 1. 检测纵向跨多行（2~9行）拆分的复杂表头（如格林精密、凌霄泵业、天玑科技、曼卡龙、冠中生态、博迅生物、远航精密、合肥高科）
    first_data = -1
    scan_limit = min(10, len(rows))
    stitched_probe = list(rows[0])
    for k in range(scan_limit):
        if _looks_like_data_row(rows[k]):
            first_data = k
            break
        if k >= 1:
            if (
                (_is_header_like_row(stitched_probe) or len(_map_header_columns(stitched_probe)) >= 4)
                and not _is_header_like_row(rows[k])
                and not _is_header_continuation_row(rows[k])
            ):
                first_data = k
                break
            stitched_probe = _concat_rows(stitched_probe, rows[k])

    def _split_merged_signatory_header(h_in: List[str], b_in: List[List[str]]) -> Tuple[List[str], List[List[str]]]:
        """兼容 2 列合并表头 ['签约方', ''] -> 数据 ['公司', '兴业银行']（如 *ST合泰），自动拆分为委托方 + 受托方。"""
        h_out = list(h_in)
        for ci in range(len(h_out) - 1):
            if clean_text(h_out[ci]) in ("签约方", "协议方", "交易双方") and not clean_text(h_out[ci + 1]):
                col_b1 = "".join(clean_text(r[ci + 1]) for r in b_in[:15] if ci + 1 < len(r))
                if any(k in col_b1 for k in ("银行", "证券", "信托", "理财", "农商行")):
                    h_out[ci] = "委托方"
                    h_out[ci + 1] = "受托方"
        return (h_out, b_in)

    if first_data >= 2:
        hdr_rows = rows[:first_data]
        # 若首行是整张表的长标题横幅（仅1个非空长单元格且第2行起就是独立完整表头），跳过首行横幅
        r0_ne = [clean_text(c) for c in hdr_rows[0] if clean_text(c)]
        if len(r0_ne) == 1 and len(r0_ne[0]) >= 10 and len(hdr_rows) >= 2 and _is_header_like_row(hdr_rows[1]):
            hdr_rows = hdr_rows[1:]
        stitched = list(hdr_rows[0])
        for hr in hdr_rows[1:]:
            stitched = _concat_rows(stitched, hr)
        if _is_header_like_row(stitched) or len(_map_header_columns(stitched)) >= 3:
            mh, mb = _merge_shifted_header_value_cols(stitched, rows[first_data:])
            return _split_merged_signatory_header(mh, mb)

    header = list(rows[0])
    start_idx = 1

    if len(rows) > 1 and not _is_header_like_row(header) and _is_header_like_row(rows[1]):
        header = list(rows[1])
        start_idx = 2

    if len(rows) > start_idx and _looks_like_split_header_tail(rows[start_idx]):
        header = _concat_rows(header, rows[start_idx])
        start_idx += 1

    mh, mb = _merge_shifted_header_value_cols(header, rows[start_idx:])
    return _split_merged_signatory_header(mh, mb)


def _is_summary_12m_context(section_heading: str, context_above: str) -> bool:
    for text in (clean_text(section_heading), clean_text(context_above)):
        if not text:
            continue
        # 剔除授权期限短语的干扰，例如“使用期限不超过12个月”“有效期12个月”
        sanitized = re.sub(r"(?:使用期限|投资期限|有效期限|有效期|授权期限|决议通过之日起|审议通过之日起)[^。；，]{0,18}(?:十二|12)个月", "", text)
        sanitized = re.sub(r"不超过(?:十二|12)个月", "", sanitized)
        # 排除“截至本公告披露日，上述/该/本次结构性存款已到期赎回”类当次赎回导语（非12个月汇总表，防海泰科类重复！）
        if (
            re.search(r"截至本公告(?:披露|出具)?日[，,]?(?:上述|该笔?|本次|前述)[^。；]{0,36}已到期(?:赎回|收回|兑付)", sanitized)
            and not any(k in sanitized for k in ("十二个月", "12个月", "累计", "汇总", "尚未到期", "未到期"))
        ):
            continue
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
    has_rich_deal_cols = (
        any(k in col_map for k in ("product_name", "product_type"))
        and any(k in col_map for k in ("start_date", "end_date", "date_range", "yield_rate", "actual_income", "is_redeemed"))
        and any(k in col_map for k in ("amount", "redeem_amount"))
    )
    if any(bad in hdr_joined for bad in REJECT_TABLE_HEADERS):
        only_acct_bad = all(
            bad in ("银行账号", "银行帐号", "专户账号", "专户帐号")
            for bad in REJECT_TABLE_HEADERS
            if bad in hdr_joined
        )
        if not (
            (only_acct_bad and has_rich_deal_cols)
            or (
                not any(bond_k in hdr_joined for bond_k in ("债券名称", "债券简称", "三方监管协议", "受托管理人", "募集账户"))
                and any(k in hdr_joined for k in ("受托", "理财产品", "结构性存款"))
            )
        ):
            return "ignore"

    has_entity = ("institution" in col_map) or ("product_name" in col_map)
    has_measure = any(
        k in col_map for k in ("amount", "redeem_amount", "yield_rate", "start_date", "end_date", "date_range", "actual_income")
    )
    if not (has_entity and has_measure):
        # 特殊允许1：单次“本次到期赎回”简表（如盛景微：序号|理财产品类型|理财金额|赎回本金|理财收益），
        # 严防误抓上交所12个月按类型聚合表（含“尚未收回本金金额”或在12个月章节下）
        is_type_only_redeem = (
            ("product_type" in col_map)
            and ("redeem_amount" in col_map)
            and ("actual_income" in col_map)
            and ("unredeemed" not in col_map)
            and (not _is_summary_12m_context(section_heading, context_above))
            and (
                ann_category == "到期赎回"
                or any(re.search(h, clean_text(f"{section_heading}{context_above}")) for h in REDEEM_SECTION_HINTS)
            )
        )
        if is_type_only_redeem:
            return "redeem"
        # 特殊允许2：缺受托机构和产品名、但具备产品类型 + 金额 + 明确起止日期的逐笔明细表（如万华化学：序号|产品类型|币种|购买金额|起息日|到期日|是否到期|实际收益）
        # 绝不放行无日期的按类型汇总表（如众辰科技/普莱柯）！
        is_dated_type_detail = (
            ("product_type" in col_map)
            and (("amount" in col_map) or ("redeem_amount" in col_map))
            and ((("start_date" in col_map) and ("end_date" in col_map)) or ("date_range" in col_map))
        )
        if not is_dated_type_detail:
            return "ignore"
    if ("institution" not in col_map) and ("amount" not in col_map) and ("redeem_amount" not in col_map):
        return "ignore"

    # 专项报告模式（《募集资金存放与实际使用情况专项报告》）：精准命中闲置募集资金现金管理明细表，跳过专户存储/募投对照/审核情况/补流/置换表，不做35天窗口截断
    if ann_category == "专项报告":
        if any(
            bad in hdr_joined
            for bad in (
                "账户状态", "承诺投资", "累计投入", "投入进度", "置换", "补充流动资金", "补流", "节余", "开户行及账号",
                "计划进行现金管理", "董事会审议通过", "股东会审议通过", "归还募集资金", "变更后的项目", "募投项目",
            )
        ):
            return "ignore"
        if any(bad in hdr_joined for bad in ("账号", "帐号", "专户", "存放方式")) and not has_rich_deal_cols:
            return "ignore"
        ctx_sp = clean_text(f"{section_heading}{context_above}")
        has_prod_cols = any(k in col_map for k in ("product_name", "product_type", "yield_rate"))
        has_cm_ctx = any(k in ctx_sp for k in ("现金管理", "委托理财", "理财产品", "结构性存款", "大额存单", "收益凭证", "存款产品"))
        is_bad_ctx = any(k in ctx_sp[-80:] for k in ("专户存储", "专项账户存储", "专户信息", "补充流动资金", "预先投入", "置换"))
        if is_bad_ctx and not has_cm_ctx and not has_rich_deal_cols:
            return "ignore"
        if not (has_prod_cols or has_cm_ctx):
            return "ignore"
        if not (("amount" in col_map) or ("redeem_amount" in col_map)):
            return "ignore"
        return "special_report"

    # 1. 强信号判断 12个月/历史滚动汇总表（若章节明确为“本次赎回/本次购买/本次现金管理”则不误归为汇总表）
    def _finalize_summary_12m() -> str:
        # 拦截上交所 12 个月按类型聚合表（无受托机构且无任何起止日期列，如天味食品/伯特利/好太太/恒兴新材），绝不把滚动汇总额当逐笔交易！
        if "institution" not in col_map and not any(k in col_map for k in ("start_date", "end_date", "date_range")):
            return "ignore"
        return "summary_12m"

    sec_ctx_raw = clean_text(f"{section_heading}{context_above[-45:]}")
    is_explicit_current_sec = (
        any(k in clean_text(section_heading) for k in ("本次赎回", "本次到期赎回", "本次购买", "本次现金管理", "本次委托理财", "本次使用", "本次认购", "本次理财"))
        and not any(k in clean_text(section_heading) for k in ("十二个月", "12个月", "尚未到期", "已到期", "累计"))
    )
    if _is_summary_12m_context(section_heading, context_above) and not is_explicit_current_sec:
        return _finalize_summary_12m()
    # 深市进展公告常见第4/5/6节（如“四、使用部分闲置募集资金进行现金管理的情况”）为历史滚动汇总表
    if (
        not is_explicit_current_sec
        and re.match(r"^[四五六]、", clean_text(section_heading))
        and any(k in clean_text(section_heading) for k in ("现金管理的情况", "现金管理情况", "委托理财的情况", "委托理财情况", "理财产品的情况", "理财产品情况"))
    ):
        return _finalize_summary_12m()
    if any(re.search(p, clean_text(section_heading)) for p in (r"已到期.*(?:理财|现金管理|存款)", r"尚未到期.*(?:理财|现金管理|存款)")):
        return _finalize_summary_12m()
    # 凡是含“是否赎回 / 到期状态 / 本金收回情况”或“未到期金额+赎回金额”的，且非“本次赎回/本次购买”章节，为滚动汇总表
    if "is_redeemed" in col_map and not is_explicit_current_sec:
        return _finalize_summary_12m()
    # 上交所 2025/2026 标准 13 列进展/赎回明细表（含产品起始日-到期日 + 未到期金额 + 实际收益，无独立赎回本金列）属于当期主表，
    # 仅在章节明确提及 12 个月/历史滚动时才归为 summary_12m（已在上方 973 行拦截），防止误触发正文正则兜底抓出合计行
    is_sse_13col_detail = (
        ("product_name" in col_map)
        and ("institution" in col_map)
        and ("date_range" in col_map)
        and ("amount" in col_map)
        and ("unredeemed" in col_map)
        and ("actual_income" in col_map)
        and ("redeem_amount" not in col_map)
    )
    if (
        "unredeemed" in col_map
        and ("redeem_amount" in col_map or "actual_income" in col_map)
        and not is_explicit_current_sec
        and not is_sse_13col_detail
    ):
        return _finalize_summary_12m()

    # 2. 判断是否为本次到期赎回表（先剥离书名号内引用的历史公告标题，避免干扰本次章节判断）
    above_clean = re.sub(r"《[^》]*》?", "", clean_text(context_above))
    sec_clean = re.sub(r"《[^》]*》?", "", clean_text(section_heading))
    buy_kws = (
        "本次购买", "本次使用", "继续进行", "新购", "继续购买", "本次认购",
        "继续委托", "购买理财产品情况", "购买银行理财", "购买现金管理",
        "本次现金管理", "本次委托理财", "本次理财", "现金管理基本情况", "委托理财基本情况",
    )
    redeem_tail = any(k in above_clean[-45:] for k in ("赎回情况如下", "具体赎回情况", "到期赎回情况", "到期收回情况"))
    has_explicit_actual_income = any(
        any(k in clean_text(h) for k in ("实际收益", "实际获得收益", "已获收益", "实现收益"))
        for h in header
    )
    has_redeem_word_near = any(k in sec_clean for k in ("赎回", "收回", "兑付")) or any(
        k in above_clean[-60:] for k in ("赎回", "收回", "兑付")
    )
    buy_override_near = (not redeem_tail) and (not has_redeem_word_near) and (
        any(k in above_clean[-60:] for k in buy_kws) or any(k in sec_clean for k in buy_kws)
    )
    # 上交所 2025/2026 标准 13 列进展表同时包含“实际收益或损失”和“未到期金额”列，纯新购表也会带这两列，不能仅凭列名强制归为 redeem
    is_sse_progress_mixed = (
        ("unredeemed" in col_map)
        and ("actual_income" in col_map)
        and ("redeem_amount" not in col_map)
    )
    if redeem_tail or (has_explicit_actual_income and not (is_sse_progress_mixed and not has_redeem_word_near)):
        return "redeem"
    if any(re.search(h, above_clean) for h in REDEEM_SECTION_HINTS) and not buy_override_near:
        return "redeem"
    if (
        "redeem_amount" in col_map
        or ("actual_income" in col_map and not (is_sse_progress_mixed and not has_redeem_word_near))
        or "actual_yield" in col_map
    ) and not (
        buy_override_near and "redeem_amount" not in col_map and "actual_yield" not in col_map
    ):
        return "redeem"
    if any(re.search(h, sec_clean) for h in REDEEM_SECTION_HINTS) and not buy_override_near:
        return "redeem"
    if ann_category == "到期赎回" and not any(k in f"{sec_clean}{above_clean}" for k in buy_kws):
        return "redeem"

    return "buy"


def _infer_headerless_table(
    rows: List[List[str]],
    section_heading: str,
    context_above: str,
    ann_category: str,
) -> Optional[Tuple[List[str], Dict[str, int], str]]:
    """
    兜底还原 PyMuPDF 因表头底色/无顶框线漏抓表头而遗留的纯数据明细表（如舜禹股份 43x11、威尔高 7x5）：
    仅在满足严格多列数据特征（受托机构 + 金额 + >=3 项产品/日期/收益率/资金来源特征，且无银行专户/募投特征）时触发。
    """
    if not rows or len(rows) < 2:
        return None
    ncols = len(rows[0])
    if ncols < 5:
        return None
    if _is_header_like_row(rows[0]) or not _looks_like_data_row(rows[0]):
        return None

    sample = []
    for r in rows[:25]:
        first_ne = next((clean_text(c) for c in r if clean_text(c)), "")
        if not first_ne or _is_total_row_label(first_ne) or first_ne.startswith(("注：", "注:", "说明：")):
            continue
        if len(r) == ncols:
            sample.append(r)
    if len(sample) < 2:
        return None

    all_sample_txt = clean_text(" ".join(" ".join(r) for r in sample))
    if any(b in all_sample_txt for b in ("募投项目", "建设项目", "研发中心", "补充流动资金", "活期存款", "监管协议", "专项账户", "偿还公司有息债务", "公司债券")):
        return None

    col_vals = [[clean_text(r[c]) for r in sample if clean_text(r[c])] for c in range(ncols)]
    # 若存在 15~22 位纯数字银行账号列且无明确产品类型列，极可能是专户存储表，直接拒判
    acct_like_cols = {
        c for c, vs in enumerate(col_vals)
        if vs and sum(1 for v in vs if re.fullmatch(r"\d{15,24}", v)) >= max(1, len(vs) * 0.5)
    }

    cm: Dict[str, int] = {}
    used: set = set()
    n_s = len(sample)

    # 1. seq
    if col_vals[0] and sum(1 for v in col_vals[0] if re.fullmatch(r"\d{1,3}", v)) >= n_s * 0.6:
        cm["seq"] = 0
        used.add(0)

    # 2. institution
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if any(k in v for k in ("银行", "证券", "理财", "信托", "农商行", "支行", "分行"))) >= len(vs) * 0.5:
            # 排除产品名列（产品名往往带“结构性存款/大额存单/收益凭证/第X期/号”）
            if sum(1 for v in vs if any(k in v for k in ("结构性存款", "大额存单", "收益凭证", "第", "期", "号", "款"))) < len(vs) * 0.5:
                cm["institution"] = c
                used.add(c)
                break

    # 3. product_type
    _pt_re = re.compile(r"结构性存款|大额存单|定期存款|定期存单|通知存款|协定存款|收益凭证|保本|浮动收益|固定收益|银行理财|现金管理|国债逆回购|货币基金|资产管理")
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if _pt_re.search(v) and len(v) <= 20) >= len(vs) * 0.5:
            cm["product_type"] = c
            used.add(c)
            break

    # 4. date_range (contains 2 dates in one cell)
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if len(re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}", v)) >= 2) >= len(vs) * 0.5:
            cm["date_range"] = c
            used.add(c)
            break

    # 5. single dates -> start_date / end_date
    date_cols: List[Tuple[int, List[str]]] = []
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        isos = [parse_single_date(v)[1] for v in vs]
        ok = [x for x in isos if x]
        if len(ok) >= max(2, len(vs) * 0.6):
            date_cols.append((c, ok))
    if len(date_cols) >= 2:
        # 按中位日期升序分配 start_date / end_date
        date_cols.sort(key=lambda x: sorted(x[1])[len(x[1]) // 2])
        cm["start_date"] = date_cols[0][0]
        cm["end_date"] = date_cols[1][0]
        used.update([date_cols[0][0], date_cols[1][0]])
    elif len(date_cols) == 1 and "date_range" not in cm:
        cm["end_date"] = date_cols[0][0]
        used.add(date_cols[0][0])

    # 6. yield_rate
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if ("%" in v or "％" in v) and re.search(r"\d", v)) >= len(vs) * 0.5:
            cm["yield_rate"] = c
            used.add(c)
            break

    # 7. fund_source
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if any(k in v for k in ("募集资金", "自有资金", "超募资金", "闲置资金"))) >= len(vs) * 0.5:
            cm["fund_source"] = c
            used.add(c)
            break

    # 8. is_redeemed
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(1 for v in vs if v in ("是", "否", "已赎回", "未赎回", "已到期", "未到期", "已收回", "尚未到期", "全部收回")) >= len(vs) * 0.5:
            cm["is_redeemed"] = c
            used.add(c)
            break

    # 9. numeric columns -> amount (and optional actual_income)
    # 同时支持阿拉伯数字列与中文大写金额列（如弘宇股份 '贰仟万元'/'柒仟伍佰万元'），并严防把右列“实际收益(元)”误认成“本金(万元)”！
    # 每项为 (col_idx, median_val, non_int_ratio, is_cn_upper)
    num_cols: List[Tuple[int, float, float, bool]] = []
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        nums = []
        non_int_cnt = 0
        cn_hits = 0
        for v in vs:
            if "%" in v or "％" in v or re.search(r"20\d{2}[年./\-]", v):
                continue
            m = re.fullmatch(r"[\d,]+(?:\.\d+)?(?:万|亿|元)?", v)
            if m:
                try:
                    fv = float(re.sub(r"[^\d.]", "", v))
                    nums.append(fv)
                    if abs(fv - round(fv)) > 0.001:
                        non_int_cnt += 1
                except ValueError:
                    pass
            else:
                cn_v = parse_cn_upper_amount_wan(v)
                if cn_v is not None:
                    nums.append(cn_v)
                    cn_hits += 1
        if len(nums) >= max(2, len(vs) * 0.5):
            nums.sort()
            med = nums[len(nums) // 2]
            non_int_ratio = non_int_cnt / len(nums)
            is_cn_upper = cn_hits >= len(nums) * 0.5
            num_cols.append((c, med, non_int_ratio, is_cn_upper))

    if not num_cols:
        return None

    # 识别本金列 vs 收益列：
    # A股公告常见“左列=购买金额(万元，多为整百/整千整数，位于日期/是否赎回之前) + 右列=实际收益(元，多带随机角分小数，位于日期/收益率/是否赎回之后)”！
    # 绝不能按裸数字大小排序（否则 423,514.43 元会被排在 8,000 万元前面，导致 10,000 倍放大）！
    num_cols.sort(key=lambda x: x[0])  # 按表内从左到右列序排列
    right_anchor = max(
        [cm[k] for k in ("end_date", "date_range", "yield_rate", "is_redeemed") if k in cm],
        default=-1,
    )
    amt_col = -1
    amt_med = 0.0
    amt_is_cn = False
    inc_col = -1
    inc_in_yuan = False

    if len(num_cols) >= 2:
        c0, m0, nir0, cn0 = num_cols[0]
        c1, m1, nir1, cn1 = num_cols[-1]
        # 情况1：左列为万元本金（或中文大写），右列为元计价的实际收益（裸数 > 左列，但除以10000后 < 左列*25%）
        if m1 > m0 and (m1 / 10000.0) < max(m0, 1.0) * 0.25 and (cn0 or nir1 > nir0 or c1 > right_anchor):
            amt_col, amt_med, amt_is_cn = c0, m0, cn0
            inc_col, inc_in_yuan = c1, True
        # 情况2：同单位下左列本金显著大于右列收益（右列 < 左列*25%）
        elif m1 < m0 * 0.25:
            amt_col, amt_med, amt_is_cn = c0, m0, cn0
            inc_col, inc_in_yuan = c1, (m0 >= 1_000_000)
        # 情况3：优先选取更靠左且整数占比高、位于日期/是否赎回之前的列作为本金
        else:
            def _principal_score(item: Tuple[int, float, float, bool]) -> Tuple[int, int, float, int]:
                ci, mv, nir, is_cn = item
                before_right = 1 if (right_anchor < 0 or ci < right_anchor) else 0
                round_ok = 1 if (is_cn or nir < 0.35) else 0
                return (1 if is_cn else 0, before_right + round_ok, -nir, -ci)
            best = max(num_cols, key=_principal_score)
            amt_col, amt_med, amt_is_cn = best[0], best[1], best[3]
            for ci, mv, nir, is_cn in num_cols:
                if ci > amt_col and not is_cn:
                    if mv < amt_med * 0.25:
                        inc_col, inc_in_yuan = ci, (amt_med >= 1_000_000)
                        break
                    if mv > amt_med and (mv / 10000.0) < max(amt_med, 1.0) * 0.25:
                        inc_col, inc_in_yuan = ci, True
                        break
    else:
        c0, m0, nir0, cn0 = num_cols[0]
        # 单数字列护栏：若唯一数字列位于到期日/收益率/是否赎回最右侧，且多为带随机角分小数（<100万，疑似仅剩“实际收益(元)”列而漏识本金列），直接拒判！
        if not cn0 and right_anchor >= 0 and c0 > right_anchor and nir0 >= 0.5 and m0 < 1_000_000:
            return None
        amt_col, amt_med, amt_is_cn = c0, m0, cn0

    cm["amount"] = amt_col
    used.add(amt_col)
    if inc_col >= 0:
        cm["actual_income"] = inc_col
        used.add(inc_col)

    # 10. product_name (remaining text column)
    for c, vs in enumerate(col_vals):
        if c in used or c in acct_like_cols or not vs:
            continue
        if sum(len(v) for v in vs) / len(vs) >= 4.0 and not all(re.fullmatch(r"[\d.,\-/]+", v) for v in vs):
            cm["product_name"] = c
            used.add(c)
            break

    if acct_like_cols and "product_type" not in cm and "product_name" not in cm:
        return None
    evidence = sum(1 for k in ("product_type", "product_name", "start_date", "end_date", "date_range", "yield_rate", "fund_source", "is_redeemed") if k in cm)
    if "institution" not in cm or "amount" not in cm or evidence < 3:
        return None

    # 合成等价表头（严格区分本金万元 vs 收益元，绝不把元收益放大成万元）
    if amt_is_cn:
        amt_hdr = "购买金额"
    elif amt_med >= 1_000_000:
        amt_hdr = "购买金额（元）"
    elif inc_in_yuan:
        amt_hdr = "购买金额（万元）"
    else:
        amt_hdr = "购买金额"
    inc_hdr = "实际收益（元）" if (inc_in_yuan or amt_med >= 1_000_000) else "实际收益"
    synth_names = {
        "seq": "序号",
        "institution": "受托方名称",
        "product_name": "产品名称",
        "product_type": "产品类型",
        "amount": amt_hdr,
        "start_date": "起息日",
        "end_date": "到期日",
        "date_range": "起止日",
        "yield_rate": "预期年化收益率",
        "fund_source": "资金来源",
        "is_redeemed": "是否赎回",
        "actual_income": inc_hdr,
    }
    synth_hdr = [""] * ncols
    for f, ci in cm.items():
        synth_hdr[ci] = synth_names.get(f, f)
    kind = _classify_table(synth_hdr, cm, section_heading, context_above, ann_category)
    if kind == "ignore":
        return None
    return (synth_hdr, cm, kind)


def _detect_unit_hint(context_above: str) -> str:
    m = re.search(r"单位[：:]\s*([人民币美元港元港币万亿百千元]+)", clean_text(context_above))
    return m.group(1) if m else ""


def _history_cutoffs(ann: Dict[str, Any]) -> Tuple[str, str]:
    """根据公告日期及可选手工回补起点 `_history_date_from` 计算历史汇总/专项报告截止日（仅放宽不收窄）。"""
    ann_date = str(ann.get("announce_date") or "").strip()
    m = re.match(r"^(20\d{2})-", ann_date)
    if not m:
        return ("", "")
    yr = int(m.group(1))
    end_cutoff = f"{yr - 1}-01-01"
    start_cutoff = f"{yr - 2}-01-01"

    hist_raw = str(ann.get("_history_date_from") or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", hist_raw):
        try:
            datetime.strptime(hist_raw, "%Y-%m-%d")
        except ValueError:
            hist_raw = ""
        if hist_raw:
            if hist_raw < end_cutoff:
                end_cutoff = hist_raw
            if hist_raw < start_cutoff:
                start_cutoff = hist_raw
    return (end_cutoff, start_cutoff)


_NON_ACTUAL_EARLY_RE = re.compile(
    r"(?:不[可得能允许支持接受]|不得|无法|禁止|无权|未|尚未|非|不|可(?:以)?|有权|允许|支持|拟|计划|将|如(?:需)?|若|是否(?:可|允许|支持)?|能否)"
    r"\s*(?:申请|办理|随时|自由|部分|全部)?\s*"
    r"提前(?:部分|全部|办理|申请|可|不可|不得|不能)?(?:赎回|收回|终止|兑付|归还|到期|支取)"
    r"|提前[^，,。；;）)]{0,10}(?:不[可得能允许支持接受]|不得|无法|禁止|无权|可(?:以)?|有权|允许|支持)(?:申请|办理|随时)?(?:赎回|收回|终止|兑付|归还|支取)"
    r"|提前(?:赎回|收回|终止|兑付|归还|到期|支取)(?:权|条款|条件|规则|安排|约定|费用?|手续费|说明|机制|限制)"
    r"|(?:合同|协议|产品说明书?)约定[^，,。；;）)]{0,12}提前(?:赎回|收回|终止|兑付|归还|到期|支取)"
)
_ACTUAL_EARLY_RE = re.compile(
    r"提前(?:部分|全部)?(?:赎回|收回|终止|兑付|归还|到期)"
    r"|(?:已|本次|实际|现已|完成)[^，,。；;）)]{0,6}提前[^，,。；;）)]{0,6}(?:赎回|收回|兑付|终止|归还)"
)


def _has_actual_early_redemption(text: str) -> bool:
    """区分已发生的提前赎回与合同条款中的可/不可提前赎回约定。"""
    if not text or "提前" not in text:
        return False
    cleaned = clean_keep_spaces(text)
    stripped = _NON_ACTUAL_EARLY_RE.sub(" ", cleaned)
    return bool(_ACTUAL_EARLY_RE.search(stripped))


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
    rows = _strip_empty_columns(table.rows)
    if not rows:
        return []
    ncols = len(rows[0])
    if ncols < 2 or ncols > 8:
        return []

    kv_key_hints = (
        "受托方", "受托人", "签约方", "签约银行", "签约机构", "签约对象", "订约方", "参与方", "发行银行", "发行机构", "银行", "合作机构", "托管人", "管理人",
        "产品名称", "理财产品名称", "产品类型", "收益类型", "认购金额", "认购本金", "购买金额", "投资金额", "委托金额", "产品金额",
        "年化收益率", "预计年收益率", "预期年化", "起息日", "起始日", "委托认购日", "认购日期", "到期日", "终止日", "产品期限", "存续期限", "投资期",
    )

    def _norm_kv_key(raw_k: str) -> str:
        k = clean_text(raw_k)
        k = re.sub(r"^(?:[（(]\d+[）)]|\d+[、.．])", "", k)
        return k.rstrip(":：")

    # 兼容首两列错位存放字段名（如设研院：r0=['签约银行名称', '', '交通银行...'], r1=['', '产品名称', '交通银行蕴通...']）
    if ncols >= 3:
        c0_k = sum(1 for r in rows if len(r) > 0 and any(w in _norm_kv_key(r[0]) for w in kv_key_hints))
        c1_k = sum(1 for r in rows if len(r) > 1 and any(w in _norm_kv_key(r[1]) for w in kv_key_hints))
        c01_disjoint = all(not (clean_text(r[0]) and clean_text(r[1])) for r in rows if len(r) > 1)
        if c0_k >= 1 and c1_k >= 1 and (c0_k + c1_k) >= 4 and c01_disjoint:
            rows = [[clean_keep_spaces(f"{r[0]}{r[1]}")] + list(r[2:]) for r in rows]
            ncols = len(rows[0])

    kv_list: List[Dict[str, str]] = []
    if ncols == 2:
        kv: Dict[str, str] = {}
        for row in rows:
            k = _norm_kv_key(row[0]) if len(row) > 0 else ""
            v = clean_keep_spaces(row[1]) if len(row) > 1 else ""
            if k and v:
                if k in kv and len(kv) >= 4:
                    kv_list.append(kv)
                    kv = {}
                kv[k] = v
        if len(kv) >= 4:
            kv_list.append(kv)
    elif ncols == 4:
        # 区分两种 4 列表格：
        # A) 标准 2对 KV：[k1, v1, k2, v2]（第2列也含字段名关键词）
        # B) 1列字段名 + 3笔产品列：[k, p1, p2, p3]（第0列含>=4个KV字段名且第2列不是字段名）
        col0_hits = sum(1 for r in rows if len(r) > 0 and any(w in _norm_kv_key(r[0]) for w in kv_key_hints))
        col2_hits = sum(1 for r in rows if len(r) > 2 and any(w in _norm_kv_key(r[2]) for w in kv_key_hints))
        if col0_hits >= 4 and col2_hits <= 1:
            for ci in range(1, ncols):
                kv = {}
                for row in rows:
                    k = _norm_kv_key(row[0]) if len(row) > 0 else ""
                    v = clean_keep_spaces(row[ci]) if ci < len(row) else ""
                    if k and v:
                        kv[k] = v
                if len(kv) >= 4:
                    kv_list.append(kv)
        else:
            kv = {}
            for row in rows:
                pairs = []
                if len(row) >= 2:
                    pairs.append((row[0], row[1]))
                if len(row) >= 4:
                    pairs.append((row[2], row[3]))
                for k_raw, v_raw in pairs:
                    k = _norm_kv_key(k_raw)
                    v = clean_keep_spaces(v_raw)
                    if k and v:
                        kv[k] = v
            if len(kv) >= 4:
                kv_list.append(kv)
    else:
        # 3 列或 5..8 列：仅当第 0 列是明显的 KV 字段名列（命中>=4个字段词）且首行不是常规横表表头时，按竖排多产品表解析
        if _is_header_like_row(rows[0]):
            return []
        col0_hits = sum(1 for r in rows if len(r) > 0 and any(w in _norm_kv_key(r[0]) for w in kv_key_hints))
        if col0_hits < 4:
            return []
        for ci in range(1, ncols):
            kv = {}
            for row in rows:
                k = _norm_kv_key(row[0]) if len(row) > 0 else ""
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

        inst_k, inst_raw = find_val(("受托方", "受托人", "签约机构", "签约对象", "签约方", "订约方", "参与方", "发行银行", "发行机构", "银行", "合作机构", "托管人", "资产管理人", "管理人"))
        _, prod_name = find_val(("产品名称", "理财产品名称", "投资产品"))
        _, prod_type_raw = find_val(("产品类型", "收益类型", "产品品种"))
        _, risk_raw = find_val(
            ("产品风险等级", "产品风险评级", "内部风险评级", "风险等级", "风险评级", "风险评定", "风险水平", "风险级别", "产品风险"),
            exclude=("提示", "控制", "措施", "防范", "分析", "评估", "管理"),
        )
        amt_k, amt_raw = find_val(("认购金额", "认购本金", "购买金额", "投资金额", "委托金额", "产品金额", "金额", "本金", "赎回金额"))
        kv_redeem_k, kv_redeem_raw = find_val(
            ("赎回金额", "赎回本金", "收回金额", "收回本金", "到期收回金额"),
            exclude=("逾期", "未收回", "尚未收回", "未到期"),
        )
        _, curr_raw = find_val(("币种",))
        _, rate_raw = find_val(("年化收益率", "预计年收益率", "预期年化", "收益率", "年化利率"))
        _, start_raw = find_val(("起息日", "起算日", "起始日", "起始时间", "开始日", "委托认购日", "认购日期", "购买日", "认购日", "成立日", "存入日", "生效日", "投资起始"))
        _, end_raw = find_val(("到期日", "到息日", "终止日", "终止时间", "赎回日", "投资到期"))
        _, range_raw = find_val(("起止日", "起止时间", "起息日至到期日", "起始日-产品到期日", "存续期间"))
        _, term_raw = find_val(("产品期限", "产品存续期限", "存款期限", "投资期限", "理财期限", "投资期", "存续期", "理财天数", "期限"))
        _, fund_raw = find_val(("资金来源", "资金性质"))
        inc_k, inc_raw = find_val(("实际收益", "实际损益", "获得收益", "已获收益", "实现收益", "投资收益", "理财收益"), exclude=("预计", "预期", "参考"))
        _, entr_raw = find_val(("委托方", "购买方", "实施主体", "认购方", "认购人"))
        _, remark_raw = find_val(("备注", "说明", "赎回情况", "是否赎回", "履约情况", "当前状态"))

        # H股公告常见“参与方/订约方：(i)金谷信托作为管理人 (ii)冰箱营销公司作为认购方”拆分
        if inst_raw and ("参与方" in inst_k or "订约方" in inst_k or "作为管理人" in inst_raw or "作为受托" in inst_raw or "作为发行" in inst_raw):
            raw_party = inst_raw
            m_mgr = re.search(
                r"(?:[（(][ivxIVX\d]+[）)])?\s*([^（(）)作为，,；;]{2,26}?)\s*作为(?:管理人|受托人|受托方|发行人|发行银行|托管人|签约银行|银行)",
                raw_party,
            )
            if m_mgr:
                inst_raw = m_mgr.group(1).strip()
            if not entr_raw:
                m_sub = re.search(
                    r"(?:[（(][ivxIVX\d]+[）)])?\s*([^（(）)作为，,；;]{2,26}?)\s*作为(?:认购方|认购人|委托人|委托方|购买方)",
                    raw_party,
                )
                if m_sub:
                    entr_raw = m_sub.group(1).strip()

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
        if len(amt_raw) > 36 and any(
            k in amt_raw for k in ("起点金额", "认购起点", "份额面值", "四舍五入", "整数倍", "计算公式", "到期兑付金额=")
        ):
            continue
        if any(k in inst_raw for k in ("大型商业银行", "股份制商业银行", "及其他金融机构", "合格专业机构", "可根据登记编码", "万元购买")):
            continue

        amount_wan, currency = parse_amount_wan(amt_raw, f"{amt_k} {curr_raw}")
        if amount_wan is None or amount_wan <= 0:
            continue

        kv_redeem_wan = None
        if kv_redeem_raw:
            rv, _ = parse_amount_wan(kv_redeem_raw, f"{kv_redeem_k} {curr_raw}")
            if rv is not None and rv > 0:
                kv_redeem_wan = rv
        kv_is_redeem_card = kv_redeem_wan is not None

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
        if not s_iso and s_disp:
            if _has_flexible_clause(s_disp) and not term_raw:
                term_raw = s_disp
            s_disp = ""
        if not e_disp and end_raw:
            e_disp, e_iso = parse_single_date(end_raw)
        if s_iso and ann.get("announce_date", ""):
            try:
                _ks_dt = datetime.strptime(s_iso, "%Y-%m-%d").date()
                _ka_dt = datetime.strptime(ann["announce_date"], "%Y-%m-%d").date()
                if (_ks_dt - _ka_dt).days > 35:
                    if not e_iso:
                        e_iso = s_iso
                        e_disp = s_iso
                    s_iso = ""
                    s_disp = ""
            except ValueError:
                pass

        inc_not_matured = any(k in (inc_raw or "") for k in ("未到期", "尚未", "未赎回", "存续"))
        income_wan = None if inc_not_matured else (parse_income_wan(inc_raw, inc_k, amount_wan) if inc_raw else None)
        if kv_is_redeem_card and income_wan is None and amt_k != kv_redeem_k and kv_redeem_wan > amount_wan:
            diff_inc = round(kv_redeem_wan - amount_wan, 4)
            if 0 < diff_inc < amount_wan * 0.5:
                income_wan = diff_inc

        # 赎回卡片/已获实际收益卡片/无固定期限开放式产品绝不用公告日+期限向未来硬推到期日
        if (
            not e_iso
            and term_raw
            and not _has_flexible_clause(term_raw)
            and not (kv_is_redeem_card or (income_wan is not None and not s_iso))
        ):
            base_dt = s_iso or ("" if is_kv_summary else ann.get("announce_date", ""))
            est = estimate_end_date(base_dt, term_raw) if base_dt else ""
            if est:
                e_iso = est
                if not e_disp:
                    e_disp = f"{est}(按{term_raw}推算)" if s_iso else f"约{est}({term_raw})"

        end_cutoff, start_cutoff = _history_cutoffs(ann)
        if is_kv_summary and end_cutoff and e_iso and e_iso < end_cutoff:
            continue

        sec_ctx = clean_text(f"{table.section_heading}{table.context_above[-60:]}")
        kv_buy_override = (
            any(k in sec_ctx for k in ("本次购买", "继续购买", "继续进行", "基本情况", "购买了", "认购了", "产品要素"))
            and not any(k in sec_ctx for k in ("赎回", "收回", "兑付"))
        )
        rec_type = (
            "到期赎回"
            if (
                kv_is_redeem_card
                or income_wan is not None
                or (not inc_not_matured and _has_actual_early_redemption(remark_raw))
                or (
                    not kv_buy_override
                    and (
                        any(re.search(h, clean_text(table.section_heading)) for h in REDEEM_SECTION_HINTS)
                        or _has_actual_early_redemption(sec_ctx)
                    )
                )
            )
            else "本次新购"
        )
        ann_date_str = ann.get("announce_date", "")
        if rec_type == "到期赎回" and not kv_is_redeem_card and (inc_not_matured or (e_iso and ann_date_str and e_iso > ann_date_str)):
            is_early = False
            if not inc_not_matured:
                ctx_kv = f"{ann.get('title', '')} {table.section_heading} {table.context_above} {remark_raw}"
                if _has_actual_early_redemption(ctx_kv):
                    is_early = True
                elif income_wan is not None:
                    held_days = None
                    if s_iso and ann_date_str:
                        try:
                            held_days = (
                                datetime.strptime(ann_date_str, "%Y-%m-%d").date()
                                - datetime.strptime(s_iso, "%Y-%m-%d").date()
                            ).days
                        except ValueError:
                            pass
                    if held_days is not None and held_days >= 15:
                        is_early = True
            if not is_early:
                rec_type = "本次新购"
                if e_iso and ann_date_str and e_iso > ann_date_str:
                    income_wan = None

        # 上交所 2025/2026 新模板首页「重要内容提示」极简摘要卡片（4~6行、缺起息日/到期日/收益率）
        is_minimal_kv_card = (
            ncols == 2
            and len(kv) <= 6
            and not start_raw
            and not end_raw
            and not range_raw
            and not rate_raw
        )

        kv_prod_std = normalize_product_type(prod_name, prod_type_raw)
        kv_fund_src = normalize_fund_source(fund_raw, table.section_heading, ann.get("fund_source_hint", ""))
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
            "_minimal_kv_card": bool(is_minimal_kv_card),
            "amount_wan": amount_wan,
            "amount_raw": amt_raw,
            "currency": currency,
            "yield_rate_raw": y_disp,
            "yield_min": y_min,
            "yield_max": y_max,
            "actual_income_wan": income_wan,
            "actual_yield_pct": None,
            "start_date": s_iso,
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


def _reconstruct_centered_shattered_rows(
    body_rows: List[List[str]], col_map: Dict[str, int]
) -> List[List[str]]:
    """
    通用还原“无横线+金额垂直居中”的碎裂表格（常见于北交所及部分沪深专项报告，如博迅生物、远航精密、合肥高科、雅达股份等）：
    此类 PDF 中单笔理财因列宽窄被拆成 4~8 个微行，金额与收益率垂直居中在中间微行，
    银行名/产品名/起止日期被上下腰斩（如上半截 '上海农村商业银行股' + '2024年3'，中行 '3,000' + '2.38%'，下半截 '份有限公司佘山支行' + '月8日'）。
    本函数仅在检测到明确的垂直碎裂特征时触发，对常规顶对齐表格保持 100% 零改动。
    """
    amt_idx = col_map.get("amount")
    red_idx = col_map.get("redeem_amount")
    if amt_idx is None and red_idx is None:
        return body_rows

    inst_idx = col_map.get("institution")
    pt_idx = col_map.get("product_type")
    pn_idx = col_map.get("product_name")
    s_idx = col_map.get("start_date")
    e_idx = col_map.get("end_date")
    seq_idx = col_map.get("seq")

    def _c(r: List[str], idx: Optional[int]) -> str:
        return clean_text(r[idx]) if (idx is not None and idx < len(r)) else ""

    def _is_banner(r: List[str]) -> bool:
        nes = [clean_text(x) for x in r if clean_text(x)]
        if len(nes) != 1:
            return False
        t = nes[0]
        return bool(
            re.match(r"^(?:[一二三四五六七八九十]+[、.]|（[一二三四五六七八九十]+）|\d+[、.])", t)
            or t.endswith(("情况", "明细表", "汇总表", "明细", "情况如下", "如下："))
        )

    # 预筛有效行，同时保留合计行作为硬分隔（绝不跨合计行拼接）
    work_rows: List[Tuple[str, List[str]]] = []  # ("data"|"total", row)
    for r in body_rows:
        if not clean_text("".join(r)):
            continue
        first_ne = next((clean_text(x) for x in r if clean_text(x)), "")
        if _is_total_row_label(first_ne) or any(_is_total_row_label(x) for x in r[:4]):
            work_rows.append(("total", r))
            continue
        if first_ne.startswith(("注：", "注:", "说明：", "备注：")):
            continue
        if _is_header_like_row(r) or _looks_like_split_header_tail(r):
            continue
        if _is_banner(r):
            continue
        work_rows.append(("data", r))

    if len(work_rows) < 3:
        return body_rows

    def _has_amt(r: List[str]) -> bool:
        v = _c(r, amt_idx) or _c(r, red_idx)
        return bool(v and re.search(r"\d", v))

    data_only = [r for k, r in work_rows if k == "data"]
    amt_positions = [i for i, r in enumerate(data_only) if _has_amt(r)]
    if not amt_positions:
        return body_rows

    _date_top_re = re.compile(r"^20\d{2}(?:年\d{0,2}|[-./]\d{0,2})?$")
    _date_bot_re = re.compile(r"^(?:年\d{1,2}月\d{1,2}日|月\d{1,2}日|\d{1,2}日|日|月|\d{1,2}/\d{1,2})$")
    split_date_hits = 0
    for r in data_only:
        for d_idx in (s_idx, e_idx):
            dv = _c(r, d_idx)
            if dv and (_date_top_re.fullmatch(dv) or _date_bot_re.fullmatch(dv)):
                split_date_hits += 1
                break

    has_pre_first_amt = amt_positions[0] >= 1
    has_centered_subsequent = any(
        (
            (s_idx is not None and not _c(data_only[ai], s_idx) and bool(_date_top_re.fullmatch(_c(data_only[ai - 1], s_idx))))
            or (e_idx is not None and not _c(data_only[ai], e_idx) and bool(_date_top_re.fullmatch(_c(data_only[ai - 1], e_idx))))
        )
        for ai in amt_positions[1:]
        if ai > 0
    )
    avg_rows_per_deal = len(data_only) / max(1, len(amt_positions))
    # 严格触发条件：仅对真正的垂直居中表（首笔金额行前存在上半截微行，或后续金额行缺日期但正上方微行带年份前缀）触发；
    # 对顶对齐多行续行表（如美心翼申、三峡旅游、大禹节水：金额与年份都在每笔第0微行）交由下游 stitched_body 严格顺向缝合！
    if not (
        (has_pre_first_amt and avg_rows_per_deal >= 2.0)
        or (has_centered_subsequent and split_date_hits >= 4 and avg_rows_per_deal >= 2.2)
    ):
        return body_rows

    # 按合计行切分为独立区段，逐段还原
    segments: List[Tuple[str, List[List[str]]]] = []
    cur_seg: List[List[str]] = []
    for kind, r in work_rows:
        if kind == "total":
            if cur_seg:
                segments.append(("data", cur_seg))
                cur_seg = []
            segments.append(("total", [r]))
        else:
            cur_seg.append(r)
    if cur_seg:
        segments.append(("data", cur_seg))

    _fresh_prod_re = re.compile(
        r"^(?:202\d年|（[\u4e00-\u9fa5]{2,4}）|\([\u4e00-\u9fa5]{2,4}\)|中国|招商|兴业|中信|民生|华夏|广发|平安|浙商|上海|江苏|宁波|杭州|北京|南京|苏州|交通|浦发|利多多|共赢|聚赢|点金|蕴通|薪加薪|物华添宝|单位|人民币|对公|公司结构)"
    )
    _fresh_pt_re = re.compile(r"^(?:银行理财|券商理财|结构性|大额存单|协定存款|定期存款|通知存款|收益凭证|保本|非保本|货币基金|国债|固定收益|浮动收益|混合类|现金管理|权益类|资产管理|集合资产|信托)")

    reconstructed: List[List[str]] = []
    for seg_kind, seg_rows in segments:
        if seg_kind == "total":
            reconstructed.extend(seg_rows)
            continue
        a_idxs = [i for i, r in enumerate(seg_rows) if _has_amt(r)]
        if not a_idxs:
            reconstructed.extend(seg_rows)
            continue

        # 为每笔交易分配 [start, end) 行范围
        # 首笔交易接管 [0, a_idxs[0])，末笔交易接管 (a_idxs[-1], len(seg_rows))
        deal_ranges: List[List[int]] = [[0, 0] for _ in a_idxs]
        deal_ranges[0][0] = 0
        deal_ranges[-1][1] = len(seg_rows)

        for k in range(len(a_idxs) - 1):
            ak = a_idxs[k]
            ak_next = a_idxs[k + 1]
            # 先合并交易 k 已知的上半截 + 金额行，追踪其字段完整度
            acc = list(seg_rows[deal_ranges[k][0]])
            for ri in range(deal_ranges[k][0] + 1, ak + 1):
                acc = _concat_rows(acc, seg_rows[ri])

            split_pos = ak_next  # 默认全部归前笔（若未发现下一笔起始信号）
            for idx in range(ak + 1, ak_next):
                r = seg_rows[idx]
                r_seq = _c(r, seq_idx)
                r_inst = _c(r, inst_idx)
                r_pt = _c(r, pt_idx)
                r_pn = _c(r, pn_idx)
                r_s = _c(r, s_idx)
                r_e = _c(r, e_idx)

                acc_s = _c(acc, s_idx)
                acc_e = _c(acc, e_idx)
                acc_inst = _c(acc, inst_idx)
                acc_pt = _c(acc, pt_idx)

                k_s_ok = bool(parse_single_date(acc_s)[1])
                k_e_ok = bool(parse_single_date(acc_e)[1])
                k_has_yr = bool(re.search(r"20\d{2}", f"{acc_s}{acc_e}"))
                k_inst_done = bool(acc_inst and acc_inst.endswith(("支行", "分行", "营业部", "营业室", "分理处", "证券", "信托", "理财", "有限公司", "股份有限公司")))
                k_pt_done = bool(acc_pt and acc_pt.endswith(("产品", "存款", "存单", "收益", "收益型", "凭证", "基金", "计划", "回购")))
                r_inst_is_fresh = bool(
                    r_inst
                    and not r_inst.startswith(("行", "股", "份", "有限", "公司", "司", "支行", "分行", "营业部", "营业室", "村商业", "商业银行"))
                    and (
                        any(k in r_inst for k in ("银行", "证券", "信托", "理财", "资管"))
                        or bool(re.match(r"^(?:中国|招商|兴业|中信|民生|华夏|广发|平安|浙商|交通|上海|江苏|宁波|杭州|北京|南京|苏州|广东|浦发|农业|工商|建设|邮储|渤海|恒丰|光大|东亚|汇丰|渣打|花旗|富滇|宁夏|长沙|成都|重庆|青岛|威海|齐鲁|中原|徽商|浙农|远航)", r_inst))
                    )
                )
                r_inst_is_branch_tail = bool(
                    r_inst
                    and not any(k in r_inst for k in ("银行", "证券", "信托", "理财", "资管"))
                    and (
                        r_inst.startswith(("支行", "分行", "营业部", "营业室", "分理处"))
                        or (
                            acc_inst.endswith(("有限公司", "股份有限公司"))
                            and r_inst.endswith(("支行", "分行", "营业部", "营业室", "分理处"))
                        )
                    )
                )
                r_inst_is_tail = bool(
                    r_inst
                    and (
                        r_inst.startswith(("行", "股", "份", "有限", "公司", "司", "支行", "分行", "营业部", "营业室", "村商业", "商业银行"))
                        or r_inst_is_branch_tail
                        or (not k_inst_done and not r_inst_is_fresh)
                    )
                )

                r_completes_date = bool(
                    (acc_s and not k_s_ok and r_s and _date_bot_re.fullmatch(r_s))
                    or (acc_e and not k_e_ok and r_e and _date_bot_re.fullmatch(r_e))
                )

                is_next_start = False
                # 1. 新序号
                if r_seq and re.fullmatch(r"\d+", r_seq):
                    is_next_start = True
                # 若本行正携带着补全当前笔残缺日期的下半截（如南极光 '2023年11月29' + '日'），绝不误切给下一笔！
                elif r_completes_date:
                    is_next_start = False
                # 2. 日期列出现新的年份 20xx（而当前笔已有年份）
                elif k_has_yr and (
                    (r_s and re.match(r"^20\d{2}", r_s)) or (r_e and re.match(r"^20\d{2}", r_e))
                ):
                    is_next_start = True
                # 3. 当前笔机构已落脚到支行/分行/营业部或完整有限公司，本行又出现新机构文本（非自身分行/支行尾缀）
                elif k_inst_done and r_inst and not r_inst_is_branch_tail:
                    is_next_start = True
                # 4. 当前笔起止日期已补全，且本行出现明确的新机构开头（绝不误切“公司佘”“山支行”等续行尾缀）或新产品类型
                elif (k_s_ok or k_e_ok) and (
                    (r_inst and not r_inst_is_tail)
                    or (r_pt and _fresh_pt_re.match(r_pt))
                ):
                    is_next_start = True
                # 5. 当前笔产品类型已完整，本行又出现新的产品类型开头
                elif k_pt_done and r_pt and _fresh_pt_re.match(r_pt):
                    is_next_start = True
                # 6. 远航精密类：当前笔起止日期已完整，且本行仅含产品名并呈现新产品前缀（如 '2024年挂钩汇率' / '（江苏）对公结构'）
                elif (
                    (k_s_ok and k_e_ok)
                    and r_pn
                    and not r_inst
                    and not r_s
                    and not r_e
                    and _fresh_prod_re.match(r_pn)
                ):
                    is_next_start = True

                if is_next_start:
                    split_pos = idx
                    break
                acc = _concat_rows(acc, r)

            deal_ranges[k][1] = split_pos
            deal_ranges[k + 1][0] = split_pos

        for st, ed in deal_ranges:
            if st >= ed:
                continue
            merged_r = list(seg_rows[st])
            for ri in range(st + 1, ed):
                merged_r = _concat_rows(merged_r, seg_rows[ri])
            reconstructed.append(merged_r)

    return reconstructed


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
    after_total_row = False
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

    # 兼容部分北交所/专项报告误将银行列标题写为“委托方名称”（实为受托银行，如合肥高科、格利尔）：
    # 当无受托方列但“委托方”列的数据里明确含银行/券商/信托/理财机构名时，自动提升为受托机构列
    if "institution" not in col_map and "entrusting_party" in col_map:
        ent_ci = col_map["entrusting_party"]
        ent_sample = "".join(
            clean_text(r[ent_ci]) for r in body_rows[:40] if ent_ci < len(r)
        )
        if any(k in ent_sample for k in ("银行", "证券", "信托", "理财", "农商行")):
            col_map = dict(col_map)
            col_map["institution"] = ent_ci
            col_map.pop("entrusting_party", None)

    # 0. 通用还原无横线垂直居中碎裂表格（如博迅生物、远航精密、合肥高科等北交所/专项报告）
    body_rows = _reconstruct_centered_shattered_rows(body_rows, col_map)

    # 表内续行缝合（如三羊马/江天科技/华利集团/奥雅股份/一心堂：PDF 分页或换行导致同一笔交易被拆成2行）
    stitched_body: List[List[str]] = []
    for row in body_rows:
        r_joined = clean_text("".join(row))
        if not r_joined:
            continue
        first_ne = next((clean_text(c) for c in row if clean_text(c)), "")
        if (
            stitched_body
            and not _is_total_row_label(first_ne)
            and not first_ne.startswith(("注：", "注:", "说明：", "备注："))
            and not _is_header_like_row(row)
            and not _looks_like_split_header_tail(row)
        ):
            seq_val = clean_text(get_cell(row, "seq"))
            amt_v = clean_text(get_cell(row, "amount") or get_cell(row, "redeem_amount"))
            prev_amt_v = clean_text(get_cell(stitched_body[-1], "amount") or get_cell(stitched_body[-1], "redeem_amount"))
            _cur_s_iso = parse_single_date(get_cell(row, "start_date"))[1]
            _prev_s_iso = parse_single_date(get_cell(stitched_body[-1], "start_date"))[1]
            _cur_e_iso = parse_single_date(get_cell(row, "end_date"))[1]
            _prev_e_iso = parse_single_date(get_cell(stitched_body[-1], "end_date"))[1]
            _both_have_full_date = bool((_cur_s_iso and _prev_s_iso) or (_cur_e_iso and _prev_e_iso))
            is_cont = (
                (not seq_val)
                and (not _both_have_full_date)
                and (
                    (
                        bool(prev_amt_v)
                        and ((not amt_v) or amt_v.startswith("/"))
                        and not any(
                            len(clean_text(c)) <= 12
                            and not any(pk in clean_text(c) for pk in ("挂钩", "国债", "看涨", "看跌", "结构", "存款", "存单", "理财"))
                            and any(hk in clean_text(c) for hk in ("预计年化", "预期年化", "赎回本金", "认购金额", "购买金额", "到期收益", "起息日", "到期日", "产品名称", "产品类型", "资金来源"))
                            for c in row
                        )
                    )
                    or _looks_like_split_data_tail(stitched_body[-1], row, col_map)
                )
            )
            if is_cont:
                stitched_body[-1] = _concat_rows(stitched_body[-1], row)
                continue
        stitched_body.append(row)
    body_rows = stitched_body

    # 0.5 还原多笔交易共享纵向合并单元格被 PyMuPDF 切开的起止日期与受托机构名
    # （如汉邦高科：seq=2/3 共享 '2024年6' + '月7日'；中船汉光/宏裕包材/迅安科技：共享 '中国银行股份' + '有限公司邯郸分行'）
    _v_date_top_re = re.compile(r"^20\d{2}(?:年\d{1,2}|[-./]\d{1,2})?$")
    _v_date_bot_re = re.compile(r"^(?:年\d{1,2}月\d{1,2}日|月\d{1,2}日|\d{1,2}日|日)$")
    _amt_ci = col_map.get("amount")
    _red_ci = col_map.get("redeem_amount")
    _pn_ci = col_map.get("product_name")
    _pt_ci = col_map.get("product_type")
    for _di in (col_map.get("start_date"), col_map.get("end_date")):
        if _di is None:
            continue
        for _ri in range(len(body_rows) - 1):
            r_cur = body_rows[_ri]
            r_nxt = body_rows[_ri + 1]
            if _di >= len(r_cur) or _di >= len(r_nxt):
                continue
            c1 = clean_text(r_cur[_di])
            c2 = clean_text(r_nxt[_di])
            if c1 and c2 and _v_date_top_re.fullmatch(c1) and _v_date_bot_re.fullmatch(c2):
                _, comb_iso = parse_single_date(c1 + c2)
                if comb_iso:
                    r_cur[_di] = comb_iso
                    nxt_is_child = (
                        _amt_ci is not None
                        and _red_ci is not None
                        and not clean_text(r_nxt[_amt_ci] if _amt_ci < len(r_nxt) else "")
                        and bool(clean_text(r_nxt[_red_ci] if _red_ci < len(r_nxt) else ""))
                    )
                    r_nxt[_di] = comb_iso if nxt_is_child else ""
                    if nxt_is_child:
                        for _pci in (_pn_ci, _pt_ci):
                            if _pci is not None and _pci < len(r_cur) and _pci < len(r_nxt):
                                p1 = clean_text(r_cur[_pci])
                                p2 = clean_text(r_nxt[_pci])
                                if p1 and p2 and len(p1) <= 6 and len(p2) <= 6 and p1 != p2:
                                    r_cur[_pci] = p1 + p2
                                    r_nxt[_pci] = p1 + p2

    _inst_ci = col_map.get("institution")
    if _inst_ci is not None:
        _inst_tail_prefix = (
            "行", "支行", "分行", "有限公司", "份有限公司", "股份有限公司", "份有限", "股份有限",
            "司", "营业部", "营业室", "分理处", "城支行", "开发区支行", "经济开发区", "开发支行", "中心支行",
        )
        _inst_fresh_bank_re = re.compile(
            r"^(?:中国|招商|兴业|中信|民生|华夏|广发|平安|浙商|交通|上海|江苏|宁波|杭州|北京|南京|苏州|广东|浦发|农业|工商|建设|邮储|渤海|恒丰|光大|东亚|汇丰|渣打|花旗|申万|国泰|华泰|海通|中金|银河|国信|东吴|方正|长江|西南|华安|申港|国投|厦门|华商|青岛|成都|长沙|重庆|徽商|齐鲁|威海|中原|宁夏|富滇|余姚|上饶)"
        )
        _inst_grp_rows: List[int] = []
        _inst_grp_txt = ""
        for _ri, _r in enumerate(body_rows):
            _first_ne = next((clean_text(c) for c in _r if clean_text(c)), "")
            if _is_total_row_label(_first_ne) or any(_is_total_row_label(c) for c in _r[:4]) or _is_header_like_row(_r):
                _inst_grp_rows = []
                _inst_grp_txt = ""
                continue
            _ic = clean_text(_r[_inst_ci]) if _inst_ci < len(_r) else ""
            if not _ic:
                if _inst_grp_txt:
                    _inst_grp_rows.append(_ri)
                continue
            _grp_done_branch = _inst_grp_txt.endswith(("支行", "分行", "营业部", "营业室", "分理处"))
            _is_inst_tail = bool(_inst_grp_txt) and not _grp_done_branch and (
                _ic.startswith(_inst_tail_prefix)
                or (
                    bool(re.search(r"(?:银|股|股份|有限|有限公|股份有限公|分|支|商业|经济|开发|北京|上海|深圳|广州|杭州|南京|苏州|武汉|成都|重庆|天津|西安|宁波|无锡|常州|宜昌|邯郸|合肥)$", _inst_grp_txt))
                    and not _inst_fresh_bank_re.match(_ic)
                )
            )
            if _is_inst_tail and len(_inst_grp_txt) + len(_ic) <= 45:
                _inst_grp_txt = _inst_grp_txt + _ic
                _inst_grp_rows.append(_ri)
                for _gi in _inst_grp_rows:
                    if _inst_ci < len(body_rows[_gi]):
                        body_rows[_gi][_inst_ci] = _inst_grp_txt
            else:
                _inst_grp_rows = [_ri]
                _inst_grp_txt = _ic

    # 表级“元”计价检测：
    # 1) 未显式声明万/亿/千单位的明细行存在 >= 1,000,000（元）时，整表按“元”换算；
    # 2) 表头虽误标“万元”，但明细行出现人民币单笔 >= 1,000,000（按万元算 >= 100亿元/笔，如新洁能 50,000,000.00、世运电路等）且单元格不含万/亿/外币时，
    #    判定为“误标万元实为元”表（table_misheaded_wan），确保同表内较小行（如 500,000.00 元）也统一按“元”换算！
    table_force_yuan = False
    table_misheaded_wan = False
    for r_chk in body_rows:
        chk_joined = clean_text("".join(r_chk))
        if not chk_joined:
            continue
        chk_first = next((clean_text(c) for c in r_chk if clean_text(c)), "")
        if _is_total_row_label(chk_first) or any(_is_total_row_label(c) for c in r_chk[:4]):
            continue
        if chk_first.startswith(("注：", "注:", "说明：", "备注：")):
            continue
        if _is_header_like_row(r_chk) or _looks_like_split_header_tail(r_chk):
            continue
        chk_inst = clean_text(get_cell(r_chk, "institution") + get_cell(r_chk, "entrusting_party"))
        if any(fc in chk_inst for fc in ("印尼", "雅加达", "越南", "胡志明", "河内")):
            continue
        chk_amt_cell = get_cell(r_chk, "amount")
        chk_red_cell = get_cell(r_chk, "redeem_amount")
        if chk_amt_cell:
            c_amt = clean_text(chk_amt_cell)
            chk_hdr = get_hdr("amount")
        else:
            c_amt = clean_text(chk_red_cell)
            chk_hdr = get_hdr("redeem_amount")
        if not c_amt or re.search(r"[万亿]|印尼|越南|泰铢|韩元|日元|IDR|VND|KRW|JPY", c_amt, re.I):
            continue
        # 跳过产品代码/说明书长文本误入金额列
        if any(k in c_amt for k in ("结构性存款", "大额存单", "理财产品", "收益凭证", "定期存款")):
            continue
        hdr_has_wan = bool(re.search(r"[万亿千]", f"{chk_hdr or ''}|{unit_hint or ''}"))
        m_num = re.search(r"(\d{1,3}(?:,\d{2,3}){2,}(?:\.\d+)?|\d{7,}(?:\.\d+)?)", c_amt)
        if m_num:
            try:
                if float(m_num.group(1).replace(",", "")) >= 1_000_000:
                    table_force_yuan = True
                    if hdr_has_wan:
                        table_misheaded_wan = True
                    break
            except ValueError:
                pass

    for row in body_rows:
        row_joined = clean_text("".join(row))
        if not row_joined:
            continue
        first_non_empty = next((clean_text(c) for c in row if clean_text(c)), "")
        if _is_total_row_label(first_non_empty) or any(_is_total_row_label(c) for c in row[:4]):
            after_total_row = True
            last_institution = ""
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
        red_has_num = bool(red_cell and re.search(r"\d", red_cell))
        amt_has_num = bool(amt_cell and re.search(r"\d", amt_cell))
        # 到期赎回表优先用含数值的赎回本金列（排除“正在履行中/未到期”等非数字状态词）；
        # 若该列是“赎回本金及利息（元）”等本息合计数且已存在本金列，则保留本金列；
        # 无论选中哪一列，amt_hdr 必须严格对应同一列的表头，杜绝把“元”列错配给“万元”表头！
        use_redeem_col = (
            (not amt_has_num and red_has_num)
            or (
                record_type == "到期赎回"
                and red_has_num
                and not (amt_has_num and any(k in red_hdr for k in ("利息", "收益", "本息")))
            )
        )
        if use_redeem_col:
            amt_raw = red_cell
            amt_hdr = red_hdr
        elif amt_has_num:
            amt_raw = amt_cell
            amt_hdr = get_hdr("amount")
        else:
            # 兜底：若“本期投入/赎回金额”均空但“期末余额/未到期金额”有值（如晶华微跨期存续行），使用未到期余额作为本金
            unr_fb = get_cell(row, "unredeemed")
            if unr_fb and re.search(r"\d", unr_fb):
                amt_raw = unr_fb
                amt_hdr = get_hdr("unredeemed")
            else:
                amt_raw = amt_cell or red_cell
                amt_hdr = get_hdr("amount") if amt_cell else red_hdr
        income_raw = get_cell(row, "actual_income")
        income_hdr = get_hdr("actual_income")
        yield_raw = get_cell(row, "yield_rate")
        actual_yield_raw = get_cell(row, "actual_yield")
        trade_dir_raw = get_cell(row, "trade_dir")

        # 兼容合并列：“金额（元）（本金/收益）”（如三羊马：'50,000,000.00/271,232.88'）
        if "/" in amt_raw and "本金" in amt_hdr and "收益" in amt_hdr:
            p_parts = [p.strip() for p in amt_raw.split("/", 1)]
            amt_raw = p_parts[0]
            if not income_raw and len(p_parts) > 1 and p_parts[1] and re.search(r"\d", p_parts[1]):
                income_raw = p_parts[1]
                income_hdr = amt_hdr

        # 兼容合并列：“年化收益率预计/实际”（如三羊马：'1.00%-2.20%/2.20%'）
        y_hdr_txt = get_hdr("yield_rate")
        if "/" in yield_raw and "预计" in y_hdr_txt and "实际" in y_hdr_txt:
            y_parts = [p.strip() for p in yield_raw.split("/", 1)]
            yield_raw = y_parts[0]
            if not actual_yield_raw and len(y_parts) > 1 and y_parts[1]:
                actual_yield_raw = y_parts[1]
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
        # 紧跟在“合计”行之后的纯数字尾行（如宗申动力：上一行写“合计”，下一行仅带“117,000”无机构无产品无日期）直接跳过
        if after_total_row and not (inst_raw or prod_name or start_raw or end_raw or range_raw):
            continue
        after_total_row = False

        if not entrusting and last_entrusting and (prod_name or amt_raw):
            entrusting = last_entrusting
        elif entrusting:
            last_entrusting = entrusting

        if inst_raw in ("行", "支行", "分行", "有限公司", "股份有限公司"):
            inst_raw = ""
        elif re.match(r"^(?:行|支行|分行|有限公司|份有限公司|股份有限公司|司)", inst_raw) and not last_institution:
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

        # 海外分行地名币种提示（如浙江恒威“中国银行（香港）胡志明市分行”未写币种但金额为千亿越南盾）
        loc_curr_hint = ""
        inst_ent_ctx = f"{inst_raw}{entrusting}"
        if not re.search(r"人民币|美元|港元|港币|欧元|日元|英镑|印尼|越南|USD|HKD|EUR|RMB|CNY", f"{amt_raw}|{amt_hdr}|{unit_hint}", re.I):
            if any(k in inst_ent_ctx for k in ("胡志明", "河内", "越南")):
                loc_curr_hint = "越南盾"
            elif any(k in inst_ent_ctx for k in ("雅加达", "印尼")):
                loc_curr_hint = "印尼盾"

        apply_force_yuan = table_force_yuan and (
            (table_misheaded_wan and not re.search(r"[万亿千]", amt_raw or ""))
            or (not re.search(r"[万亿千]", f"{amt_raw or ''}|{amt_hdr or ''}|{unit_hint or ''}"))
        ) and not loc_curr_hint
        if apply_force_yuan:
            eff_unit_hint = "元"
            eff_amt_hdr = "金额（元）"
        else:
            eff_unit_hint = f"{unit_hint} {loc_curr_hint}".strip() if loc_curr_hint else unit_hint
            eff_amt_hdr = amt_hdr
        amount_wan, currency = parse_amount_wan(amt_raw, eff_amt_hdr, eff_unit_hint)
        # 纠偏极少数公告填表串列：把“实际收益”填进“赎回金额”、把“本息合计”填进“实际收益金额”（如新洁能 1225388814）
        swapped_redeem_income = None
        if use_redeem_col and amt_cell and income_raw and amount_wan is not None:
            p_cand, p_curr = parse_amount_wan(amt_cell, get_hdr("amount"), eff_unit_hint)
            i_cand, _ = parse_amount_wan(income_raw, income_hdr, eff_unit_hint)
            if (
                p_cand is not None
                and p_cand > 0
                and amount_wan < p_cand * 0.1
                and i_cand is not None
                and i_cand >= p_cand * 0.99
            ):
                swapped_redeem_income = amount_wan
                amount_wan, currency = p_cand, p_curr
                amt_raw = amt_cell
        # 严控碎片行、0元错位行，以及额度计划表中的“不超过XX亿元/最高余额上限”计划行
        if amount_wan is None or amount_wan <= 0:
            continue
        if any(k in amt_raw for k in ("不超过", "最高余额", "余额上限")):
            continue
        if any(k in inst_raw for k in ("大型商业银行", "股份制商业银行", "及其他金融机构", "合格专业机构")):
            continue

        _placeholder_vals = ("-", "--", "—", "——", "－", "/", "\\", "无", "不适用")
        if (not prod_name) or (clean_text(prod_name) in _placeholder_vals):
            if prod_type_raw and clean_text(prod_type_raw) not in _placeholder_vals:
                prod_name = prod_type_raw
            else:
                prod_name = ""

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
        if not start_iso and start_disp:
            if _has_flexible_clause(start_disp):
                term_raw = start_disp
                if not end_disp:
                    end_disp = start_disp
            start_disp = ""
        if range_raw:
            r_s, r_e, r_e_iso, r_term = parse_date_range(range_raw)
            if not start_iso and r_s:
                start_disp = r_s
                start_iso = r_s
            if not end_disp and r_e:
                end_disp = r_e
                end_iso = r_e_iso
            if r_term and not term_raw:
                term_raw = r_term
                # 若表头写了“产品期限（天/工作日/交易日）”或“产品期限/理财期限”而单元格是纯数字（如拓普集团 '89'、'95'），补上对应单位
                if re.fullmatch(r"\d{1,4}", term_raw):
                    n_term = int(term_raw)
                    hdr_rng = get_hdr("date_range")
                    if "工作日" in hdr_rng:
                        term_raw = f"{term_raw}个工作日"
                    elif "交易日" in hdr_rng:
                        term_raw = f"{term_raw}个交易日"
                    elif "月" in hdr_rng and 1 <= n_term <= 60:
                        term_raw = f"{term_raw}个月"
                    elif "天" in hdr_rng or (1 <= n_term <= 1825 and not (2020 <= n_term <= 2030)):
                        term_raw = f"{term_raw}天"

        # 兼容将期限（如 '一个月'/'三个月'/'持有182个自然日'/'365天持有'/'不超过12个月'）直接写在到期日列的情形（巨能股份/康美特/永新股份/中兰环保）
        # 仅在有明确起息日、或属于当期新购公告时按期限推算到期日；历史汇总表/专项报告/到期赎回表缺起息日时绝不用公告日盲推未来到期日！
        est_term_src = term_raw
        if not est_term_src and not end_iso and end_disp and not _has_flexible_clause(end_disp):
            est_term_src = end_disp
        if not end_iso and est_term_src and not _has_flexible_clause(est_term_src):
            base_dt = start_iso or (
                ""
                if (only_recent_window or special_report or record_type == "到期赎回")
                else ann.get("announce_date", "")
            )
            est_iso = estimate_end_date(base_dt, est_term_src) if base_dt else ""
            if est_iso:
                end_iso = est_iso
                if not end_disp or end_disp == est_term_src:
                    tag = f"按{est_term_src}推算" if start_iso else f"约{est_iso}({est_term_src})"
                    end_disp = f"{est_iso}({tag})" if start_iso else tag

        # 日期先后一致性护栏：纠偏起息日年份 +1 年笔误（如威海广泰 2026-01-01~2025-01-31、海融科技 2027-09-29~2026-11-30）或起止列颠倒（如欧晶科技）
        if start_iso and end_iso and start_iso > end_iso:
            try:
                s_dt_obj = datetime.strptime(start_iso, "%Y-%m-%d").date()
                e_dt_obj = datetime.strptime(end_iso, "%Y-%m-%d").date()
                fixed_dt = False
                if s_dt_obj.year == e_dt_obj.year + 1:
                    try:
                        s_prev_yr = date(s_dt_obj.year - 1, s_dt_obj.month, s_dt_obj.day)
                    except ValueError:
                        s_prev_yr = date(s_dt_obj.year - 1, s_dt_obj.month, 28)
                    if 0 <= (e_dt_obj - s_prev_yr).days <= 120:
                        start_iso = s_prev_yr.strftime("%Y-%m-%d")
                        start_disp = start_iso
                        fixed_dt = True
                if not fixed_dt and 0 < (s_dt_obj - e_dt_obj).days <= 550:
                    start_disp, end_disp = end_disp, start_disp
                    start_iso, end_iso = end_iso, start_iso
            except ValueError:
                pass

        # 护栏：起息日绝不可能晚于公告日 35 天以上（如 2056 年开放式预计到期日、2028/2027 存单到期日误入起息列或公告年份笔误）
        ann_dt_guard = ann.get("announce_date", "")
        if start_iso and ann_dt_guard:
            try:
                _s_dt_g = datetime.strptime(start_iso, "%Y-%m-%d").date()
                _a_dt_g = datetime.strptime(ann_dt_guard, "%Y-%m-%d").date()
                if (_s_dt_g - _a_dt_g).days > 35:
                    if not end_iso:
                        end_iso = start_iso
                        end_disp = start_iso
                    start_iso = ""
                    start_disp = ""
            except ValueError:
                pass

        y_disp, y_min, y_max = parse_yield_rate(yield_raw)
        _, ay_min, ay_max = parse_yield_rate(actual_yield_raw)
        actual_yield_pct = ay_max if ay_max is not None else ay_min
        if not y_disp and actual_yield_raw:
            y_disp, y_min, y_max = parse_yield_rate(actual_yield_raw)

        unredeemed_raw = get_cell(row, "unredeemed")
        unredeemed_wan = None
        if unredeemed_raw and not re.fullmatch(r"[\s\-—/－无不适用]+", unredeemed_raw):
            u_val, _ = parse_amount_wan(unredeemed_raw, get_hdr("unredeemed"), eff_unit_hint)
            if u_val is not None:
                unredeemed_wan = u_val

        return_raw = get_cell(row, "return_date")
        return_dates_iso: List[str] = []
        if return_raw:
            for _dm in re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", clean_text(return_raw)):
                _, _ri_iso = parse_single_date(_dm)
                if _ri_iso:
                    return_dates_iso.append(_ri_iso)
            if not return_dates_iso:
                _, _ri_iso = parse_single_date(return_raw)
                if _ri_iso:
                    return_dates_iso.append(_ri_iso)
        return_iso = return_dates_iso[-1] if return_dates_iso else ""
        ann_date_str = ann.get("announce_date", "")
        has_past_return = bool(return_iso and (not ann_date_str or return_iso <= ann_date_str))
        is_partial_return = bool(
            unredeemed_wan is not None
            and unredeemed_wan > 0
            and amount_wan is not None
            and unredeemed_wan < amount_wan * 0.99
            and not end_iso
        )

        row_not_matured = (
            any(k in (income_raw or "") for k in ("未到期", "尚未到期", "未赎回", "尚未收回", "尚未赎回", "存续", "正在履行", "履行中"))
            or any(k in (red_cell or "") for k in ("未到期", "尚未到期", "未赎回", "正在履行", "履行中"))
            or any(k in (redeemed_flag or "") for k in ("未到期", "尚未到期", "未赎回", "否", "正在履行", "履行中"))
        )
        income_unit_hint = (
            "元"
            if (
                table_force_yuan
                and (
                    (table_misheaded_wan and not re.search(r"[万亿千]", income_raw or ""))
                    or not re.search(r"[万亿千]", f"{income_raw or ''}|{income_hdr or ''}|{unit_hint or ''}")
                )
            )
            else (f"{unit_hint} {loc_curr_hint}".strip() if loc_curr_hint else unit_hint)
        )
        if swapped_redeem_income is not None:
            actual_income_wan = swapped_redeem_income
        else:
            eff_inc_hdr = "收益（元）" if (table_force_yuan and table_misheaded_wan and not re.search(r"[万亿千]", income_raw or "")) else income_hdr
            actual_income_wan = (
                None
                if row_not_matured
                else (parse_income_wan(income_raw, eff_inc_hdr, amount_wan, income_unit_hint) if income_raw else None)
            )
        # 上交所 13 列进展表及专项报告明细表：未到期/尚未归还金额 > 0 时默认为未到期新购；
        # 但上交所专项报告中“期末(如6/30)尚未归还、而在公告日(如8月)前已实际归还”的全额归还行，按已到期赎回处理
        if unredeemed_wan is not None and unredeemed_wan > 0:
            if special_report and has_past_return and not is_partial_return:
                pass
            elif actual_income_wan is None or (special_report and (not has_past_return or is_partial_return)):
                row_not_matured = True
                if special_report and end_iso and ann_date_str and end_iso > ann_date_str:
                    actual_income_wan = None

        end_cutoff, start_cutoff = _history_cutoffs(ann)
        if special_report:
            # 专项报告整期全量提取：按公告日期动态剔除早于前一年（无到期日则早于前两年）的纯历史旧交易，其余按行判定是否已赎回
            if end_cutoff and end_iso and end_iso < end_cutoff:
                continue
            if start_cutoff and not end_iso and start_iso and start_iso < start_cutoff:
                continue
            if (
                not row_not_matured
                and (
                    has_past_return
                    or any(k in redeemed_flag for k in ("是", "已到期", "已赎回", "全部收回", "已收回", "收回", "到期"))
                    or actual_income_wan is not None
                )
            ):
                row_rec_type = "到期赎回"
                if not end_iso and has_past_return:
                    end_iso = return_iso
                    end_disp = return_iso
            else:
                row_rec_type = "本次新购"
        elif only_recent_window:
            # 12个月/尚未到期/已到期滚动汇总表全量提取（按公告日期动态剔除更早纯历史旧交易及年度滚动累计汇总行，
            # 跨公告重复由同公告回填 + db.py 跨公告智能去重兜底，绝不因35天窗口漏录前期未单独披露的真实交易！）
            if end_cutoff and end_iso and end_iso < end_cutoff:
                continue
            if start_cutoff and not end_iso and start_iso and start_iso < start_cutoff:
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
            if (
                row_rec_type == "本次新购"
                and not row_not_matured
                and (
                    (
                        trade_dir_raw
                        and "赎回" in trade_dir_raw
                        and (actual_income_wan is not None or (end_iso and ann.get("announce_date", "") and end_iso <= ann.get("announce_date", "")))
                    )
                    or (("unredeemed" in col_map) and actual_income_wan is not None)
                    or _has_actual_early_redemption(f"{redeemed_flag} {trade_dir_raw} {get_cell(row, 'remark')}")
                )
            ):
                row_rec_type = "到期赎回"

        # 通用行级日期一致性护栏：
        # 1) 原文明确标注“未到期/未赎回”的行绝不能归类为到期赎回
        # 2) 到期日严格晚于公告日的行，除非是明确的提前赎回（有实际收益且持有>=15天或明确含“提前”字样，或赎回类公告缺起息日但披露了实际收益），否则纠偏为“本次新购”
        ann_date_str = ann.get("announce_date", "")
        if row_rec_type == "到期赎回":
            if row_not_matured:
                row_rec_type = "本次新购"
            elif end_iso and ann_date_str and end_iso > ann_date_str:
                is_early_redeem = False
                ctx_all = f"{ann.get('title', '')} {table.section_heading} {table.context_above} {redeemed_flag} {trade_dir_raw} {get_cell(row, 'remark')}"
                if has_past_return or _has_actual_early_redemption(ctx_all):
                    is_early_redeem = True
                elif actual_income_wan is not None:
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
                        (held_days is not None and held_days >= 15)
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
                ("薪加薪", ("银行", "中国民生银行", "未披露")),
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

        # 若表格无受托方列但紧邻正文明确写明同一交易对手（如中兴通讯 H股公告“认购8笔杭州银行理财产品”），精确回填该银行
        if not inst_main or inst_main == "未披露":
            ctx_bank_m = re.search(
                r"(?:认购|购买)\d+笔([\u4e00-\u9fa5]{2,12}(?:银行|农商行|证券|信托))",
                clean_text(f"{table.context_above} {full_text[:2600]}"),
            )
            if ctx_bank_m:
                bt, bm, bb = normalize_institution(ctx_bank_m.group(1), full_text)
                if bt != "其他" and bm and bm != "未披露":
                    inst_type, inst_main, branch_name = bt, bm, bb

        # 国债逆回购/国债回购无受托银行列（如海川智能、大众公用）：自动归属沪深交易所，避免显示“未披露”
        if (not inst_main or inst_main == "未披露") and any(
            k in f"{prod_name}{prod_type_raw}{ann.get('title', '')}" for k in ("国债逆回购", "债券逆回购", "逆回购", "国债回购", "债券回购")
        ):
            inst_type, inst_main, branch_name = "其他", "沪深交易所", "未披露"

        prod_type_std = normalize_product_type(prod_name, prod_type_raw)
        if not end_disp and not end_iso and not term_raw and prod_type_std in ("通知存款", "协定存款"):
            term_raw = prod_type_std
        if special_report:
            # 专项报告二次清洗：过滤空产品名且无起止日期的汇总/专户余额行，及纯活期/利息/募投项目/补流行
            no_dates = (start_iso == "") and (end_disp in ("", "-", "--", "——", "/"))
            if prod_name in ("", "-", "--", "——", "/") and prod_type_std == "其他" and no_dates:
                continue
            if prod_name in ("利息", "利息收入", "银行利息", "手续费") and no_dates:
                continue
            if any(bad in prod_name for bad in ("活期存款", "活期账户", "已注销", "建设项目", "补充流动资金")) and prod_type_std == "其他":
                continue
        maturity_status = compute_maturity_status(row_rec_type, end_disp, end_iso, term_raw)
        fund_source = normalize_fund_source(fund_raw, table.section_heading, ann.get("fund_source_hint", ""))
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
            "start_date": start_iso,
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
            pairs = []
            if len(row) >= 2:
                pairs.append((row[0], row[1]))
            if ncols == 4 and len(row) >= 4:
                pairs.append((row[2], row[3]))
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
    兜底解析：针对没有画表格、仅用文字段落披露单笔购买/赎回的公告（如 600713 南京医药、纳思达、泉阳泉、深高速、神驰机电、常润股份、华丰股份、蔚蓝锂芯、妙可蓝多等）
    """
    # 先剥离 PDF 独立页码行（如 "\n2\n"、"\n- 2 -\n"、"\n第2页\n"），防止跨页断句拼出 "28,800万2元"（如新世界）
    _page_num_line_re = re.compile(r"^\s*(?:[-—–·]?\s*\d{1,3}\s*[-—–·]?|第\s*\d+\s*页(?:\s*/\s*共\s*\d+\s*页)?)\s*$")
    clean_lines = [ln for ln in (full_text or "").splitlines() if not _page_num_line_re.match(ln)]
    clean_body = re.sub(r"\s+", "", "\n".join(clean_lines))
    # 保留换行边界的文本，防止正文键值对“（二）签约银行：... \n（三）产品类型：...”跨行粘连；
    # 同时合并 HKEX/H股无框三列冒号对齐排版（“发行银行\n:\n江苏银行” -> “发行银行:江苏银行”）
    # 以及 HKEX 多行编号订约方（“订约方：\n(i)本公司作为认购人\n(ii)工商银行作为发行人” -> 合并至同行）
    line_body = "\n".join(re.sub(r"\s+", "", ln) for ln in (full_text or "").splitlines() if ln.strip())
    line_body = re.sub(r"\n[:：]\n", ":", line_body)
    line_body = re.sub(
        r"(订约方|产品名称|理财产品名称|购买金额|认购本金金额|认购金额|认购本金|投资金额|委托金额|投资期|投资期限|产品期限|认购日期|产品成立日期|起息日|到期日|预计年化收益率范围|预计年化收益率|预期年化收益率|产品风险水平[^：\n]{0,20}|投资收益类型|收益类型)[：:]\n",
        r"\1:",
        line_body,
    )
    line_body = re.sub(r"([（(](?:[ivxIVX]{1,4}|[一二三四])[）)]|[1-4][.、])\n", r"\1", line_body)
    line_body = re.sub(r"\n([（(](?:ii|iii|iv|II|III|IV|二|三)[）)]|[234][.、])([^\n]{1,50})", r" \1\2", line_body)
    line_body = re.sub(r"(20\d{2}年\d{1,2}月\d{1,2})\n(日)", r"\1\2", line_body)
    line_body = line_body.replace("╱", "/")
    records: List[Dict[str, Any]] = []

    _INST_PAT = (
        r"("
        r"(?:招银|工银|建信|农银|中银|交银|中邮|兴银|信银|光大|浦银|平安|民生|华夏|广银|杭银|宁银|苏银|南银|上银|青银|徽银|渝农商|北银|汇华)理财(?:有限责任公司|有限公司)?"
        r"|[\u4e00-\u9fa5A-Za-z]{2,12}理财(?:有限责任公司|有限公司)"
        r"|[\u4e00-\u9fa5A-Za-z]{2,26}(?:银行|农商行|商行|信用社|证券|信托)(?:股份有限公司|有限责任公司|有限公司)?(?:[\u4e00-\u9fa5]{2,14}(?:分行|支行|营业部))?"
        r")"
    )

    # 1. 键值对正文（含“1、产品名称：...”及无框冒号三列 KV，支持多笔顺序 KV 块）
    _KV_CURR_PAT = r"(?:人民币|美元|港元|港币|欧元|日元|英镑|新加坡元|新币|澳元|韩元|泰铢|新台币|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR|RMB|CNY|\$|￥|¥)"
    _KV_AMT_VAL_PAT = (
        rf"((?:{_KV_CURR_PAT}\s*)?[\d,.]+\s*(?:百万|[万亿千])?\s*(?:{_KV_CURR_PAT}|元)?(?:\s*[（(][^）)\n]{{1,36}}(?:人民币|元)[^）)\n]{{0,12}}[）)])?)"
    )
    kv_field_patterns = [
        ("inst", re.compile(r"(?:受托方|受托人|签约方名称|签约单位|签订单位|协议方|订约方|参与方|发行主体|发行机构|发行银行|签约银行|受托银行|开户银行|合作银行)[：:]([^\n。]{2,90})")),
        ("prod", re.compile(r"(?:产品名称|理财产品名称|投资产品)[：:]([^\n。；;，,]{2,55})")),
        ("amt", re.compile(rf"(?:认购理财产品(?:资金)?总?金额|理财(?:产品)?(?:资金)?总?金额|认购总金额|认购本金(?:金额)?|认购金额|购买金额|投资金额|委托金额|产品金额|本金|赎回金额)[：:]{_KV_AMT_VAL_PAT}", re.I)),
        ("rate", re.compile(r"(?:产品预期年化收益率|预期年化收益率|预计年化收益率范围|预计年化收益率|预计年收益率|年化收益率|年收益率|预期收益率|收益率区间|收益区间)[：:]([^\n。；;，,]{1,40})")),
        ("start", re.compile(r"(?:起息日|起算日|起始日|认购日期|认购日|购买日|成立日|投资起始日)[：:]\n?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)")),
        ("end", re.compile(r"(?:到期日|终止日|赎回日|投资到期日)[：:]\n?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?|随时[^。；;，,\n]{1,10}|无固定期限)")),
        ("range", re.compile(r"(?:交易日期|起止日期|起止时间|存续期间)[：:]([^\n。；;]{4,50})")),
        ("term", re.compile(r"(?:产品期限|存款期限|理财期限|投资期限|投资期|存续期)[：:]([^\n。；;]{1,50})")),
        ("income", re.compile(rf"(?:(?:实际收益|获得收益|投资收益|理财收益|利息收入)[：:]|(?:收到|获得|取得|实现)(?:相应|理财|投资)?收益){_KV_AMT_VAL_PAT}", re.I)),
        ("risk", re.compile(r"(?:产品风险等级|产品风险评级|内部风险评级|风险评定等级|风险等级|风险评级|风险水平|风险级别|产品风险)(?:评定为|评级为|为|[：:])([^\n。；;，,]{1,28})")),
    ]

    raw_events: List[Tuple[int, int, str, str]] = []
    for fname, pat in kv_field_patterns:
        for m in pat.finditer(line_body):
            raw_events.append((m.start(), m.end(), fname, m.group(1)))
    raw_events.sort(key=lambda x: (x[0], -(x[1] - x[0])))

    kv_events: List[Tuple[int, int, str, str]] = []
    last_ev_end = -1
    for ev in raw_events:
        if ev[0] >= last_ev_end:
            kv_events.append(ev)
            last_ev_end = ev[1]

    kv_blocks: List[Dict[str, Any]] = []
    cur_blk: Dict[str, Any] = {}
    for ev_s, ev_e, fname, fval in kv_events:
        if cur_blk:
            gap_text = line_body[cur_blk["_end"] : ev_s]
            ev_raw = line_body[ev_s:ev_e]
            crosses_section = bool(re.search(r"(?:^|\n)[一二三四五六七八九十]+[、.]", gap_text))
            is_prose_income_detached = (
                fname == "income"
                and (":" not in ev_raw and "：" not in ev_raw)
                and (
                    "。" in gap_text
                    or any(k in gap_text for k in ("前期", "另一", "此外", "另外", "赎回", "收回本金"))
                    or bool(re.search(_INST_PAT, gap_text))
                )
                and not any(k in gap_text for k in ("上述", "该产品", "该笔", "本产品"))
            )
            should_split = (
                (fname in cur_blk and (fname in ("inst", "prod", "amt") or "amt" in cur_blk))
                or ("amt" in cur_blk and ev_s - cur_blk["_end"] > 600)
                or crosses_section
                or is_prose_income_detached
            )
            if should_split:
                kv_blocks.append(cur_blk)
                cur_blk = {}
        if not cur_blk:
            cur_blk = {"_start": ev_s, "_end": ev_e}
        if fname not in cur_blk:
            cur_blk[fname] = fval
            cur_blk[f"_{fname}_start"] = ev_s
        cur_blk["_end"] = max(cur_blk["_end"], ev_e)
    if cur_blk:
        kv_blocks.append(cur_blk)

    kv_dup_counter: Dict[str, int] = {}
    last_inst_raw_kv = ""
    for blk in kv_blocks:
        if "amt" not in blk:
            continue
        inst_raw_kv = ""
        if "inst" in blk:
            inst_val = blk["inst"]
            inst_raw_kv = re.split(r"[（(][一二三四五六七八九十\d]+[）)]", inst_val)[0].strip()
            if "作为发行" in inst_val or "作为管理人" in inst_val or "作为受托" in inst_val:
                m_mgr_kv = re.search(
                    r"(?:[（(][ivxIVX\d]+[）)])?\s*([^（(）)作为，,；;]{2,26}?)\s*作为(?:发行人|发行银行|管理人|受托人|受托方|托管人)",
                    inst_val,
                )
                if m_mgr_kv:
                    inst_raw_kv = m_mgr_kv.group(1).strip()
            elif any(tok in inst_val for tok in ("(i)", "（i）", "1.", "2.", "本公司", ";", "；")):
                m_fi = re.search(_INST_PAT, inst_val)
                if m_fi:
                    inst_raw_kv = m_fi.group(1).strip()
        elif "prod" in blk:
            # 若正文 KV 块未单独列“发行机构”行，但紧邻上文或产品名本身含具体银行（如泉阳泉），自动提取受托机构
            prod_pos = blk.get("_prod_start", blk["_start"])
            pre_win = line_body[max(0, prod_pos - 420) : prod_pos]
            m_pre_inst = re.search(rf"(?:向|与|在|通过|利用){_INST_PAT}", pre_win) or re.search(_INST_PAT, pre_win)
            if m_pre_inst:
                inst_raw_kv = re.sub(r"^(?:本公司|公司|子公司|全资子公司|控股子公司)?(?:向|与|在|通过|利用)", "", m_pre_inst.group(1)).strip()
            else:
                m_pn_inst = re.match(_INST_PAT, blk["prod"])
                if m_pn_inst:
                    inst_raw_kv = m_pn_inst.group(1).strip()
                elif last_inst_raw_kv:
                    inst_raw_kv = last_inst_raw_kv

        if not inst_raw_kv:
            continue
        last_inst_raw_kv = inst_raw_kv

        inst_raw = inst_raw_kv
        prod_name = re.split(r"[（(][一二三四五六七八九十\d]+[）)]", blk["prod"])[0].strip() if "prod" in blk else ""
        amt_raw = blk["amt"]
        amount_wan, currency = parse_amount_wan(amt_raw)
        if amount_wan is None:
            continue

        inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
        y_disp, y_min, y_max = parse_yield_rate(blk.get("rate", ""))
        s_disp, s_iso = parse_single_date(blk.get("start", ""))
        e_disp, e_iso = parse_single_date(blk.get("end", ""))
        term_raw = blk.get("term", "")
        # 优先解析显式起止日期区间（如 泉阳泉“交易日期：2026年7月6日起至2026年8月20日止”）及“起息日：...，到期日：...”
        if blk.get("range") and (not s_iso or not e_iso):
            r_s, r_e, r_e_iso, r_t = parse_date_range(blk["range"])
            if r_s:
                s_disp = s_disp or r_s
                s_iso = s_iso or r_s
            if r_e_iso:
                e_disp = e_disp or r_e
                e_iso = e_iso or r_e_iso
            elif r_t and not term_raw:
                term_raw = r_t
        if term_raw and (not s_iso or not e_iso):
            r_s, r_e, r_e_iso, r_t = parse_date_range(term_raw)
            if r_s and r_e_iso:
                s_disp = s_disp or r_s
                s_iso = s_iso or r_s
                e_disp = e_disp or r_e
                e_iso = e_iso or r_e_iso
                term_raw = r_t
            elif r_s and r_t:
                # 如深高速“自2026年7月24日起计188天”
                s_disp = r_s
                s_iso = r_s
                term_raw = r_t
        if not e_iso and s_iso and term_raw:
            e_iso = estimate_end_date(s_iso, term_raw)
            if e_iso and not e_disp:
                e_disp = f"{e_iso}(按{term_raw}推算)"
        kv_inc_val = blk.get("income", "")
        rec_type = "到期赎回" if (ann.get("ann_category") == "到期赎回" or kv_inc_val) else "本次新购"
        income_wan = parse_income_wan(kv_inc_val, "", amount_wan) if kv_inc_val else None
        prose_pt = normalize_product_type(prod_name, "")
        prose_fs = normalize_fund_source(full_text[:1500], ann.get("fund_source_hint", ""))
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
                blk.get("risk", ""), prose_pt, "", prod_name, inst_type, prose_fs
            ),
            "amount_wan": amount_wan,
            "amount_raw": amt_raw,
            "currency": currency,
            "yield_rate_raw": y_disp,
            "yield_min": y_min,
            "yield_max": y_max,
            "actual_income_wan": income_wan,
            "actual_yield_pct": None,
            "start_date": s_iso,
            "end_date": e_disp or term_raw,
            "end_date_iso": e_iso,
            "term_raw": term_raw,
            "fund_source": prose_fs,
            "section_title": "正文键值对提取",
            "pdf_url": ann["pdf_url"],
            "ann_title": ann["title"],
            "parse_method": "prose_regex",
        }
        rec.pop("_dup_seq", None)
        base_k = make_fingerprint(rec)
        kv_dup_counter[base_k] = kv_dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = kv_dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
        records.append(rec)

    if records:
        return records

    # 2. 句式A：“向/在/与/利用XX银行(XX支行)购买/认购/赎回...金额XX万元”（如神驰机电）
    # 3. 句式B：“使用...资金XX万元购买/认购/存入XX银行(XX支行)单位大额存单...”（如南京医药、蔚蓝锂芯）
    # 4. 句式C：“购买/认购了XX银行(XX支行)...合计人民币XX万元”（如常润股份）
    # 5. 句式D：“使用...资金XX万元向XX银行(XX支行)购买了...”（如华丰股份）
    _PROSE_UNIT = r"(?:万元|亿元|百万元|元|美元|欧元|港元|港币|日元|英镑)"
    pat_a = re.compile(
        rf"(?:向|在|与|通过|利用){_INST_PAT}"
        r"[^。；]{0,45}?(?:购买|认购|办理|存入|赎回|收回)[^。；]{0,45}?"
        rf"(?:合计|金额|本金|人民币)?(?:为)?([\d,.]+)\s*({_PROSE_UNIT})"
    )
    pat_b = re.compile(
        rf"(?:使用|以|利用|出资)[^。；]{{0,28}}?(?:人民币)?([\d,.]+)\s*({_PROSE_UNIT})(?:人民币|本金)?[^。；]{{0,18}}?(?:通过[^。；]{{2,24}})?(?:购买|认购|办理|存入)了?"
        rf"{_INST_PAT}"
        r"([^。；，,]{0,45})"
    )
    pat_c = re.compile(
        rf"(?:购买|认购|办理|存入)了?{_INST_PAT}"
        r"[^。；]{0,55}?(?:合计|金额|本金|人民币)(?:为)?(?:人民币)?"
        rf"([\d,.]+)\s*({_PROSE_UNIT})"
    )
    pat_d = re.compile(
        rf"(?:使用|以|利用|出资)[^。；]{{0,28}}?(?:人民币)?([\d,.]+)\s*({_PROSE_UNIT})(?:人民币|本金)?[^。；]{{0,10}}?(?:向|在|于|通过)"
        rf"{_INST_PAT}"
        r"[^。；]{0,16}?(?:购买|认购|办理|存入)了?([^。；，,]{0,45})"
    )

    quota_block_kws = (
        "不超过", "额度", "拟使用", "授权董事长", "授权管理层", "授权经营", "授权期限",
        "授权财务", "授权有效期", "授权额度", "审议通过", "最高额",
        "十二个月", "12个月", "尚未到期", "未到期余额", "单日最高", "前次", "合并计算",
        "仍未偿还", "未偿还", "先前认购", "总金额", "本金总额", "上市规则", "紧接", "统称为", "未到期结余", "最高适用百分比率",
    )
    bad_inst_kws = (
        "累计", "个月", "募集资金", "自有资金", "购买理财", "闲置", "网上银行",
        "委托理财", "投资理财", "银行理财", "结构性理财", "券商理财", "现金管理",
    )

    def _pass_sentence_filter(ms_pos: int, inst_cand: str) -> bool:
        sl = max(clean_body.rfind("。", 0, ms_pos), clean_body.rfind("；", 0, ms_pos))
        sr_cands = [p for p in (clean_body.find("。", ms_pos), clean_body.find("；", ms_pos)) if p != -1]
        sr = min(sr_cands) if sr_cands else len(clean_body)
        sent = clean_body[sl + 1 : sr]
        if any(q in sent for q in quota_block_kws):
            return False
        has_act = any(a in sent for a in ("购买了", "认购了", "已赎回", "到期赎回", "收回本金", "办理了"))
        if (not has_act) and any(q in sent for q in ("累计", "截至本公告")):
            return False
        if any(bad in inst_cand for bad in bad_inst_kws):
            return False
        return True

    matches: List[Tuple[int, int, str, str, str]] = []

    def _add_if_valid(ms_pos: int, me_pos: int, inst_cand: str, amt_cand: str, tail_cand: str) -> None:
        inst_cand = re.sub(r"^(?:由|为|向|自|于|与|在|通过|经由)", "", inst_cand).strip()
        if any(not (me_pos <= ems or ms_pos >= eme) for ems, eme, _, _, _ in matches):
            return
        if not _pass_sentence_filter(ms_pos, inst_cand):
            return
        matches.append((ms_pos, me_pos, inst_cand, amt_cand, tail_cand))

    for m in pat_a.finditer(clean_body):
        _add_if_valid(m.start(), m.end(), m.group(1), f"{m.group(2)}{m.group(3)}", "")
    for m in pat_d.finditer(clean_body):
        _add_if_valid(m.start(), m.end(), m.group(3), f"{m.group(1)}{m.group(2)}", m.group(4))
    for m in pat_b.finditer(clean_body):
        _add_if_valid(m.start(), m.end(), m.group(3), f"{m.group(1)}{m.group(2)}", m.group(4))
    for m in pat_c.finditer(clean_body):
        _add_if_valid(m.start(), m.end(), m.group(1), f"{m.group(2)}{m.group(3)}", "")

    matches.sort(key=lambda x: x[0])
    sent_dup_counter: Dict[str, int] = {}
    for idx, (ms, me, inst_raw, amt_raw, tail_prod) in enumerate(matches):
        prev_bound = matches[idx - 1][1] if idx > 0 else 0
        next_bound = matches[idx + 1][0] if idx + 1 < len(matches) else len(clean_body)
        span_start = max(prev_bound, ms - 45)
        span_end = min(next_bound, me + 280)
        snippet = clean_body[span_start:span_end]
        # 仅在当前句（以句号/分号为界）内检查额度/授权拦截词，避免上一段“上述额度可滚动使用。”或“根据上述决议授权，”误杀真实交易！
        rel_pos = ms - span_start
        sent_l = max(snippet.rfind("。", 0, rel_pos), snippet.rfind("；", 0, rel_pos))
        sent_r_cand = [p for p in (snippet.find("。", rel_pos), snippet.find("；", rel_pos)) if p != -1]
        sent_r = min(sent_r_cand) if sent_r_cand else len(snippet)
        cur_sent = snippet[sent_l + 1 : sent_r]
        # 严控单笔交易属性提取边界：默认限于当前句；仅当紧随下一句显式指代“上述/该产品/该笔/本产品”且不含新交易/新机构时才纳入
        tx_snippet = cur_sent
        if sent_r < len(snippet):
            after_cur = snippet[sent_r + 1 :]
            ns_r_cand = [p for p in (after_cur.find("。"), after_cur.find("；")) if p != -1]
            next_sent = after_cur[: min(ns_r_cand)] if ns_r_cand else after_cur
            if (
                next_sent
                and any(ref in next_sent for ref in ("上述", "该产品", "该笔", "本产品", "该理财", "该存款"))
                and not any(k in next_sent for k in ("此外", "另外", "另公司", "另一", "前期", "二、", "三、", "四、"))
                and not re.search(_INST_PAT, next_sent)
            ):
                tx_snippet = f"{cur_sent}。{next_sent}"
        has_real_action = any(a in cur_sent for a in ("购买了", "认购了", "已赎回", "到期赎回", "收回本金", "办理了"))
        if any(q in cur_sent for q in quota_block_kws):
            continue
        if (not has_real_action) and any(q in cur_sent for q in ("累计", "截至本公告")):
            continue
        if any(bad in inst_raw for bad in bad_inst_kws):
            continue
        amount_wan, currency = parse_amount_wan(amt_raw)
        if amount_wan is None or amount_wan < 1.0:
            continue

        # 优先使用紧跟受托方之后的产品描述（避免误抓“以下简称‘XX子公司’”的引号）
        prod_name = ""
        tail_clean = tail_prod.strip("的 ，,。")
        if tail_clean and any(kw in tail_clean for kw in ("存单", "存款", "理财", "凭证", "计划", "基金", "回购", "信托", "期")):
            prod_name = re.split(r"[（(](?:到期不赎回|具体内容|详见)", tail_clean)[0].strip("“”\"《》 ")
        if not prod_name:
            for qm in re.finditer(r"(?<!简称)[“《\"]([^”》\"]{2,45})[”》\"]", tx_snippet):
                cand = qm.group(1)
                if cand != "公司" and not cand.endswith(("公司", "有限", "公告", "议案", "证券报", "时报", "日报")):
                    prod_name = cand
                    break
        if not prod_name or len(prod_name) < 2:
            for kw in ("结构性存款", "大额存单", "通知存款", "定期存款", "协定存款", "收益凭证", "国债逆回购", "理财产品"):
                if kw in tx_snippet:
                    prod_name = kw
                    break

        rate_m = re.search(r"(?:收益率|年化|利率)(?:（年化）|\(年化\))?[^\d]{0,8}([\d.]+%?(?:\s*[-~至—/或]\s*[\d.]+%?)?)", tx_snippet)
        y_disp, y_min, y_max = parse_yield_rate(rate_m.group(1) if rate_m else "")

        # 剔除“具体内容详见公司2024年12月17日...公告”中的索引公告日期，防止误当到期日
        snippet_dates = re.sub(r"(?:具体内容)?详见公司(?:于)?20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?[^。；]{0,60}", "", tx_snippet)
        rel_pos_tx = max(0, ms - (span_start + sent_l + 1))
        s_m = re.search(r"(?:起息日|起始日|购买日|认购日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)", snippet_dates)
        e_m = re.search(
            r"(?:(?:到期日|终止日|赎回日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)|(?:已于|于)(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)(?:到期)?赎回)",
            snippet_dates,
        )
        e_m_val = (e_m.group(1) or e_m.group(2)) if e_m else ""
        if s_m or e_m_val:
            s_disp, s_iso = parse_single_date(s_m.group(1)) if s_m else ("", "")
            e_disp, e_iso = parse_single_date(e_m_val) if e_m_val else ("", "")
            if not s_disp:
                d_before = re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", snippet_dates[: max(0, rel_pos_tx + 30)])
                if d_before:
                    s_disp, s_iso = parse_single_date(d_before[-1])
        else:
            dates = re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", snippet_dates)
            s_disp, s_iso = parse_single_date(dates[0]) if len(dates) >= 1 else ("", "")
            e_disp, e_iso = parse_single_date(dates[1]) if len(dates) >= 2 else ("", "")

        if s_iso and e_iso and e_iso < s_iso:
            if e_m_val:
                s_disp, s_iso = "", ""
            else:
                e_disp, e_iso = "", ""
        if s_iso and ann.get("announce_date", ""):
            try:
                if (datetime.strptime(s_iso, "%Y-%m-%d").date() - datetime.strptime(ann["announce_date"], "%Y-%m-%d").date()).days > 35:
                    s_disp, s_iso = "", ""
            except ValueError:
                pass

        term_m = re.search(r"(?:期限(?:为)?|本期（|本期\(|共)[^\d]{0,4}(\d+[天日个年]+月?)", snippet_dates)
        term_raw = term_m.group(1) if term_m else ""
        if not e_iso and s_iso and term_raw:
            e_iso = estimate_end_date(s_iso, term_raw)

        inc_m = re.search(
            r"(?:实际收益|获得收益|获得理财收益|取得理财收益|实现收益|实现投资收益|收到相应收益|并获得收益|理财收益|投资收益|利息)[^\d]{0,10}([\d,.]+)\s*(万元|元|美元|欧元|港元|港币|日元|英镑)",
            tx_snippet,
        )
        income_wan = parse_income_wan(f"{inc_m.group(1)}{inc_m.group(2)}", "", amount_wan) if inc_m else None

        is_redeem = any(k in tx_snippet for k in ("已赎回", "到期赎回", "到期收回", "到期兑付", "已收回本金", "收回本金", "赎回，收回", "赎回上述")) or (income_wan is not None) or (ann.get("ann_category") == "到期赎回")
        rec_type = "到期赎回" if is_redeem else "本次新购"
        inst_type, inst_main, branch_name = normalize_institution(inst_raw, full_text)
        sn_pt = normalize_product_type(prod_name, "")
        sn_fs = normalize_fund_source(tx_snippet, ann.get("fund_source_hint", ""))
        sn_risk_m = re.search(
            r"(?:产品风险等级|产品风险评级|内部风险评级|风险评定等级|风险等级|风险评级|风险水平|风险级别|产品风险)(?:评定为|评级为|为|[：:])([^\n。；;，,]{1,28})",
            tx_snippet,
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
            "start_date": s_iso,
            "end_date": e_disp or term_raw,
            "end_date_iso": e_iso,
            "term_raw": term_raw,
            "fund_source": sn_fs,
            "section_title": "正文语义提取",
            "pdf_url": ann["pdf_url"],
            "ann_title": ann["title"],
            "parse_method": "prose_regex",
        }
        rec.pop("_dup_seq", None)
        base_k = make_fingerprint(rec)
        sent_dup_counter[base_k] = sent_dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = sent_dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
        records.append(rec)

    # 3. 缺银行名但具名单产品到期赎回兜底（如妙可蓝多：“购买了‘2025年挂钩汇率对公结构性存款...’，金额5,000万元...已赎回本金5,000万元，并获得收益52,000元”）
    if not records and (
        ann.get("ann_category") == "到期赎回" or any(k in ann.get("title", "") for k in ("赎回", "收回", "到期"))
    ):
        pat_e = re.compile(
            r"(?:购买|认购)了?[“《\"]([^”》\"]{4,48})[”》\"][^。]{0,65}?(?:金额|本金)(?:为)?(?:人民币)?([\d,.]+)\s*(万元|亿元|元)"
        )
        e_matches = list(pat_e.finditer(clean_body))
        fallback_dup_counter: Dict[str, int] = {}
        for idx, m in enumerate(e_matches):
            prod_name = m.group(1).strip()
            if prod_name.endswith(("公司", "有限", "公告", "议案")):
                continue
            amt_raw = f"{m.group(2)}{m.group(3)}"
            amount_wan, currency = parse_amount_wan(amt_raw)
            if amount_wan is None or amount_wan < 1.0:
                continue
            prev_e_end = e_matches[idx - 1].end() if idx > 0 else 0
            next_e_start = e_matches[idx + 1].start() if idx + 1 < len(e_matches) else len(clean_body)
            sent_l_e = max(clean_body.rfind("。", prev_e_end, m.start()), clean_body.rfind("；", prev_e_end, m.start()))
            span_start = max(prev_e_end, sent_l_e + 1 if sent_l_e != -1 else m.start() - 45)
            span_end = min(next_e_start, m.end() + 340)
            snippet = clean_body[span_start:span_end]
            snippet_dates = re.sub(r"(?:具体内容)?详见公司(?:于)?20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?[^。；]{0,70}", "", snippet)
            s_m = re.search(r"(?:起息日|起始日|购买日|认购日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)", snippet_dates)
            e_m = re.search(
                r"(?:(?:到期日|终止日|赎回日)(?:为)?(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)|已于(20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?)到期)",
                snippet_dates,
            )
            s_disp, s_iso = parse_single_date(s_m.group(1)) if s_m else ("", "")
            e_m_val = (e_m.group(1) or e_m.group(2)) if e_m else ""
            e_disp, e_iso = parse_single_date(e_m_val) if e_m_val else ("", "")
            term_m = re.search(r"(?:产品期限|期限)(?:为)?(\d+[天日个年]+月?)", snippet_dates)
            term_raw = term_m.group(1) if term_m else ""
            inc_m = re.search(
                r"(?:实际收益|并获得收益|获得收益|获得理财收益|取得理财收益|实现收益|理财收益|投资收益|利息)[^\d]{0,10}([\d,.]+)\s*(万元|元)",
                snippet,
            )
            income_wan = parse_income_wan(f"{inc_m.group(1)}{inc_m.group(2)}", "", amount_wan) if inc_m else None
            if not (income_wan is not None or e_iso or "赎回" in snippet):
                continue
            cand_type, cand_main, cand_br = normalize_institution(prod_name, full_text)
            if cand_type != "其他" and cand_main and cand_main != "未披露" and len(cand_main) <= 14:
                inst_type, inst_main, branch_name = cand_type, cand_main, cand_br
            else:
                inst_type, inst_main, branch_name = "其他", "未披露", "未披露"
            e_pt = normalize_product_type(prod_name, "")
            e_fs = normalize_fund_source(snippet, ann.get("fund_source_hint", ""))
            rec = {
                "announcement_id": ann["announcement_id"],
                "sec_code": ann["sec_code"],
                "sec_name": ann["sec_name"],
                "company_name": company_name,
                "market": ann["market"],
                "announce_date": ann["announce_date"],
                "entrusting_party": company_name,
                "record_type": "到期赎回",
                "maturity_status": compute_maturity_status("到期赎回", e_disp, e_iso, term_raw),
                "institution_raw": inst_main if inst_main != "未披露" else "",
                "institution_type": inst_type,
                "institution_main": inst_main,
                "branch_name": branch_name,
                "product_name": prod_name,
                "product_type": e_pt,
                "product_type_raw": "",
                "risk_level": normalize_risk_level("", e_pt, "", prod_name, inst_type, e_fs),
                "amount_wan": amount_wan,
                "amount_raw": amt_raw,
                "currency": currency,
                "yield_rate_raw": "",
                "yield_min": None,
                "yield_max": None,
                "actual_income_wan": income_wan,
                "actual_yield_pct": None,
                "start_date": s_iso,
                "end_date": e_disp or term_raw,
                "end_date_iso": e_iso,
                "term_raw": term_raw,
                "fund_source": e_fs,
                "section_title": "正文赎回明细提取",
                "pdf_url": ann["pdf_url"],
                "ann_title": ann["title"],
                "parse_method": "prose_regex",
            }
            rec.pop("_dup_seq", None)
            base_k = make_fingerprint(rec)
            fallback_dup_counter[base_k] = fallback_dup_counter.get(base_k, 0) + 1
            rec["_dup_seq"] = fallback_dup_counter[base_k] - 1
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
            "理财额度", "授权额度内", "理财范围",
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

    generic_prod_names = {
        "", "未披露", "理财产品", "银行理财", "结构性存款", "大额存单", "通知存款",
        "定期存款", "协定存款", "收益凭证", "国债逆回购", "货币基金", "现金管理产品", "存款",
    }

    code_token_re = re.compile(r"[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)*|[一二三四五六七八九十]+(?:期|号|款)")

    def _products_compatible(p_prod: str, s_prod: str) -> bool:
        np = normalize_product_key(p_prod)
        ns = normalize_product_key(s_prod)
        if np in generic_prod_names or ns in generic_prod_names:
            return True
        if np == ns:
            return True
        if products_conflict_explicit_codes(p_prod, s_prod):
            return False
        if np in ns or ns in np:
            return True
        # 若双方不含冲突产品编码，允许按同机构+同金额+同起止日归并（防止同一产品简写/截断导致重复）
        return True

    for srec in summary_records:
        s_amt = srec.get("amount_wan")
        s_curr = (srec.get("currency") or "人民币").strip() or "人民币"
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
            p_curr = (prec.get("currency") or "人民币").strip() or "人民币"
            if p_curr != s_curr:
                continue
            p_amt = prec.get("amount_wan")
            if p_amt is None or s_amt is None or abs(float(p_amt) - float(s_amt)) > 0.05:
                continue
            p_inst = clean_text(prec.get("institution_main") or "")
            if p_inst and s_inst and p_inst != "未披露" and s_inst != "未披露" and p_inst != s_inst:
                continue
            p_prod = clean_text(prec.get("product_name") or "")
            if not _products_compatible(p_prod, s_prod):
                continue
            if not _dates_compatible(prec, srec):
                continue

            score = 10
            if p_prod and s_prod:
                if p_prod == s_prod:
                    score += 50
                elif (p_prod in s_prod) or (s_prod in p_prod):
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
    return _deduplicate_intra_announcement(combined)


def _deduplicate_intra_announcement(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    公告内硬去重（定死规则）：
      同公司 + 同机构 + 同金额 + 同起止日 + 同公告日，若产品名无明确冲突的独立产品编码/期号，只保留信息最完整的一条！
      - 若同公告内对同一笔交易同时出现“本次新购”与“到期赎回”（如月报同时列当月买入与当月赎回，或主表与12个月汇总表方向冲突），
        合并为 1 条“到期赎回”并继承支行/收益率/风险级别等完整字段。
      - 若同公告内仅明确标出不同产品代码/期号（如 CSDVY202624049 与 CSDVY202624187、910012288 与 910012289），予以保留。
    """
    if len(records) <= 1:
        return records

    def _pm_prio(pm: str) -> int:
        s = str(pm or "")
        if s == "prose_regex":
            return 3
        if s.endswith("_summary12m"):
            return 2
        if s.endswith("_special"):
            return 1
        return 0

    def _richness(r: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
        is_redeem = 1 if r.get("record_type") == "到期赎回" else 0
        pm_rank = -_pm_prio(r.get("parse_method") or "")
        has_inc = 1 if r.get("actual_income_wan") is not None else 0
        has_br = 1 if (r.get("branch_name") and r.get("branch_name") != "未披露") else 0
        has_y = 1 if (r.get("yield_rate_raw") or "").strip() else 0
        return (is_redeem, pm_rank, has_inc + has_br + has_y, len(r.get("product_name") or ""), 1 if (r.get("end_date_iso") or "") else 0)

    def _merge_fields(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
        if not (dst.get("start_date") or "").strip() and (src.get("start_date") or "").strip():
            dst["start_date"] = src["start_date"]
        d_ed = (dst.get("end_date") or "").strip()
        s_ed = (src.get("end_date") or "").strip()
        s_ei = (src.get("end_date_iso") or "").strip()
        if s_ei and not (s_ed.startswith("约") or "推算" in s_ed) and ((not d_ed) or d_ed.startswith("约") or "推算" in d_ed):
            dst["end_date"] = s_ei
            dst["end_date_iso"] = s_ei
        if (not dst.get("branch_name") or dst["branch_name"] == "未披露") and src.get("branch_name") and src["branch_name"] != "未披露":
            dst["branch_name"] = src["branch_name"]
        if (not dst.get("institution_main") or dst["institution_main"] == "未披露") and src.get("institution_main") and src["institution_main"] != "未披露":
            dst["institution_main"] = src["institution_main"]
            dst["institution_type"] = src.get("institution_type") or dst.get("institution_type")
        if not (dst.get("yield_rate_raw") or "").strip() and (src.get("yield_rate_raw") or "").strip():
            dst["yield_rate_raw"] = src["yield_rate_raw"]
            dst["yield_min"] = src.get("yield_min")
            dst["yield_max"] = src.get("yield_max")
        if dst.get("actual_income_wan") is None and src.get("actual_income_wan") is not None and dst.get("record_type") == "到期赎回":
            dst["actual_income_wan"] = src["actual_income_wan"]
        if (not dst.get("risk_level") or dst["risk_level"] == "未披露") and src.get("risk_level") and src["risk_level"] != "未披露":
            dst["risk_level"] = src["risk_level"]
        if len(src.get("product_name") or "") > len(dst.get("product_name") or "") and normalize_product_key(dst.get("product_name")) in ("", "未披露", "结构性存款", "大额存单", "理财产品", "定期存款"):
            dst["product_name"] = src["product_name"]
        dst["maturity_status"] = compute_maturity_status(
            dst.get("record_type") or "本次新购",
            dst.get("end_date") or "",
            dst.get("end_date_iso") or "",
            dst.get("term_raw") or "",
        )

    kept: List[Dict[str, Any]] = []
    # 按 (sec_code, inst_norm, round_amt, currency, start_date, end_eff, announce_date) 分桶
    buckets: Dict[Tuple[Any, ...], List[int]] = {}
    for rec in records:
        s_dt = (rec.get("start_date") or "").strip()
        e_eff = (rec.get("end_date_iso") or rec.get("end_date") or "").strip()
        inst_k = clean_text(rec.get("institution_main") or "")
        amt_k = round(float(rec.get("amount_wan") or 0.0), 2)
        curr_k = (rec.get("currency") or "人民币").strip() or "人民币"
        ann_dt = (rec.get("announce_date") or "").strip()
        bkey = (rec.get("sec_code") or "", inst_k, amt_k, curr_k, s_dt, e_eff, ann_dt)

        merged_idx = -1
        for ki in buckets.get(bkey, []):
            existing = kept[ki]
            # 若双方都完全无起止日期，仅当产品名归一化后完全一致（且实际收益一致或任一为空）才视作同条重复
            if not s_dt and not e_eff:
                if normalize_product_key(existing.get("product_name")) != normalize_product_key(rec.get("product_name")):
                    continue
                if existing.get("actual_income_wan") is not None and rec.get("actual_income_wan") is not None and abs(float(existing["actual_income_wan"]) - float(rec["actual_income_wan"])) > 0.05:
                    continue
            else:
                if products_conflict_explicit_codes(existing.get("product_name"), rec.get("product_name")):
                    continue
            merged_idx = ki
            break

        if merged_idx >= 0:
            existing = kept[merged_idx]
            if _richness(rec) > _richness(existing):
                winner = dict(rec)
                _merge_fields(winner, existing)
                kept[merged_idx] = winner
            else:
                _merge_fields(existing, rec)
        else:
            buckets.setdefault(bkey, []).append(len(kept))
            kept.append(rec)

    # 统一刷新指纹
    dup_counter: Dict[str, int] = {}
    for rec in kept:
        base_k = f"{rec['record_type']}|{rec['institution_main']}|{rec['product_name']}|{rec['amount_wan']}|{rec['start_date']}|{rec['end_date']}"
        dup_counter[base_k] = dup_counter.get(base_k, 0) + 1
        rec["_dup_seq"] = dup_counter[base_k] - 1
        rec["fingerprint"] = make_fingerprint(rec)
        rec.pop("_dup_seq", None)
    return kept


def _normalize_tables_t2s(tables: List[ExtractedTable]) -> List[ExtractedTable]:
    for tb in tables:
        tb.rows = [[_t2s_finance(c) for c in row] for row in tb.rows]
        tb.section_heading = _t2s_finance(tb.section_heading)
        tb.context_above = _t2s_finance(tb.context_above)
    return tables


def _looks_like_no_detail_progress(full_text: str) -> Optional[str]:
    """
    识别确无逐笔理财明细的进展/归还公告（如华翔股份当期零交易、西菱动力补流/现金管理归还概况、青鸟智控/江瀚新材仅披露总额汇总），
    避免把此类确无明细的公告误积压进人工复核列表。
    """
    body = clean_text(full_text)
    if not body:
        return None
    # 1. 当期明确零新购 + 零赎回（如华翔股份月度进展公告）
    if re.search(r"(?:未购买新?理财产品|未购买现金管理产品|未进行现金管理|未开展现金管理|无新购理财|无新增理财)", body):
        if re.search(r"(?:本统计区间内)?无赎回|未赎回|无到期赎回|赎回情况(?:如下)?[：:]?无", body) or ("赎回" not in body[:1200]):
            return "当期无新增逐笔理财交易明细"
    # 2. 募集资金临时补流/现金管理到期归还概况、或专用结算账户注销/信托实物资产抵债处置进展（无银行/产品明细表）
    if (
        "补充流动资金" in body
        and "归还" in body
        and not any(k in body for k in ("结构性存款", "大额存单", "收益凭证", "起息日", "年化收益率", "受托方"))
    ):
        return "募集资金补流/现金管理归还概况，无逐笔产品明细"
    if (
        re.search(r"注销了?[^。]{0,24}(?:专用结算账户|现金管理专户|理财专户)", body)
        and not any(k in body for k in ("本次购买", "本次认购", "本次到期赎回", "起息日", "认购金额"))
    ):
        return "现金管理专用结算账户注销公告，无新增交易明细"
    if "实物资产分配" in body and any(k in body for k in ("交付标的房产", "抵债", "违约", "逾期")):
        return "信托违约/实物资产抵债处置进展，无新增现金管理明细"
    # 3. 仅披露合计购买/到期归还总额，不含具体受托银行与逐笔产品明细（如青鸟智控、江瀚新材、百大集团）
    if re.search(r"累计赎回理财产品[\d,.]+万元.*上述理财产品受托方[：:][^。]{4,60}、", body):
        return "仅披露多机构合并赎回总额，无逐笔产品明细"
    has_named_bank_deal = bool(
        re.search(r"(?:购买|认购)了?[\u4e00-\u9fa5]{2,18}(?:银行|农商行|商行|证券|信托)", body)
        or re.search(r"(?:向|与|在)[\u4e00-\u9fa5]{2,18}(?:银行|农商行|商行|证券|信托)[^。]{0,30}(?:购买|认购)", body)
    )
    if not has_named_bank_deal:
        if re.search(r"购买了?(?:委托理财|现金管理|理财)产品[，,]?合计金额为[\d,.]+", body):
            return "仅披露理财合计总额，无逐笔产品明细"
        if re.search(r"(?:持有的)?[一两二三四五六七八九十\d]+笔[^。]{0,24}(?:产品到期|理财到期).{0,55}(?:本金[\d,.]+[万亿]元|归还至募集资金专户)", body):
            return "仅披露汇总到期归还总额，无逐笔产品明细"
    return None


def parse_pdf_announcement(
    ann: Dict[str, Any], pdf_bytes: bytes, llm_fallback_fn=None
) -> Tuple[str, str, str, List[Dict[str, Any]]]:
    full_text, raw_tables = _extract_tables_pymupdf(pdf_bytes)
    clean_len = len(clean_text(full_text))
    if clean_len < 60:
        return (ann["sec_name"], "needs_review", "扫描件或无可用文字层", [])

    # 繁体 H股/港股同步公告（如海信家电、深高速、龙蟠科技）轻量化转简体后再进入统一解析引擎
    is_trad = any(ch in full_text for ch in _TRAD_MARKERS)
    if is_trad:
        full_text = _t2s_finance(full_text)
        raw_tables = _normalize_tables_t2s(raw_tables)

    company_name = _extract_company_full_name(full_text[:2200], ann["sec_name"])
    is_special_report = ann.get("ann_category") == "专项报告"
    if ann.get("fund_source_hint") in ("", "未注明"):
        ann = dict(ann)
        ann["fund_source_hint"] = normalize_fund_source(full_text[:1500])

    # 专项报告极速预检：先去空白换行（防止窄列折行“大额存\n单”漏匹配），若全文不含任何现金管理/理财线索则跳过
    clean_full_text = clean_text(full_text)
    if is_special_report and not any(
        k in clean_full_text
        for k in (
            "结构性存款", "大额存单", "定期存单", "收益凭证", "理财产品", "通知存款", "协定存款",
            "定期存款", "国债逆回购", "货币基金", "收益型", "保本浮动", "固定收益", "银行理财", "券商理财",
            "现金管理产品", "募集资金现金管理明细表", "受托银行", "受托金融机构",
        )
    ):
        return (company_name, "skipped", "专项报告无现金管理具体产品明细", [])

    def run_table_pipeline(tables: List[ExtractedTable]) -> List[Dict[str, Any]]:
        merged = _merge_cross_page_tables(tables)
        extracted: List[Dict[str, Any]] = []
        summary_tables: List[Tuple[ExtractedTable, List[str], List[List[str]], Dict[str, int]]] = []
        kv_summary_recs: List[Dict[str, Any]] = []
        minimal_kv_recs: List[Dict[str, Any]] = []

        for tb in merged:
            # 优先识别 2..8 列竖排键值对/多产品对照表（如森霸传感、中鼎股份、设研院）；专项报告跳过防误匹配对照表
            if not is_special_report and tb.rows and 2 <= len(tb.rows[0]) <= 8:
                kv_recs = _try_parse_kv_table(ann, company_name, full_text, tb)
                if kv_recs:
                    for kr in kv_recs:
                        if kr.get("_minimal_kv_card"):
                            minimal_kv_recs.append(kr)
                        elif str(kr.get("parse_method") or "").endswith("_summary12m"):
                            kv_summary_recs.append(kr)
                        else:
                            extracted.append(kr)
                    continue

            header, body_rows = _prepare_table_header_and_body(tb.rows)
            if not header or not body_rows:
                continue
            col_map = _map_header_columns(header)
            t_kind = _classify_table(
                header, col_map, tb.section_heading, tb.context_above, ann.get("ann_category", "")
            )
            if t_kind == "ignore":
                inferred = _infer_headerless_table(
                    tb.rows, tb.section_heading, tb.context_above, ann.get("ann_category", "")
                )
                if inferred:
                    header, col_map, t_kind = inferred
                    body_rows = list(tb.rows)
                else:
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

        # 处理首页「重要内容提示」极简摘要卡片：
        # 若正文完整明细表已覆盖该产品（同受托机构 + 产品名相容或金额一致），直接丢弃冗余摘要框，防止造假/重复；
        # 仅当正文完全无该笔明细表记录时，才保留兜底。
        if minimal_kv_recs:
            if not extracted:
                extracted = list(minimal_kv_recs)
            else:
                def _covered_by_detail(mk: Dict[str, Any]) -> bool:
                    m_inst = clean_text(mk.get("institution_main") or "")
                    m_prod = clean_text(mk.get("product_name") or "")
                    m_amt = mk.get("amount_wan")
                    for dr in extracted:
                        d_inst = clean_text(dr.get("institution_main") or "")
                        d_prod = clean_text(dr.get("product_name") or "")
                        d_amt = dr.get("amount_wan")
                        exact_prod = len(m_prod) >= 6 and m_prod == d_prod
                        inst_compat = (
                            not m_inst
                            or not d_inst
                            or m_inst == "未披露"
                            or d_inst == "未披露"
                            or m_inst == d_inst
                            or (len(m_inst) >= 4 and len(d_inst) >= 4 and (m_inst in d_inst or d_inst in m_inst))
                        )
                        if not inst_compat and not exact_prod:
                            continue
                        prod_hit = bool(m_prod and d_prod and (m_prod == d_prod or m_prod in d_prod or d_prod in m_prod))
                        amt_hit = (
                            m_amt is not None
                            and d_amt is not None
                            and abs(float(m_amt) - float(d_amt)) <= 0.05
                        )
                        if prod_hit or amt_hit:
                            return True
                    return False

                for mk in minimal_kv_recs:
                    if not _covered_by_detail(mk):
                        extracted.append(mk)

        # 若常规新购记录缺少起息日或到期日为推算值，尝试用同公告「合同主要条款」竖表/正文回填精确日期与风险级别
        if extracted and not is_special_report:
            _enrich_records_from_contract_clauses(extracted, merged, full_text)

        return _deduplicate_intra_announcement(extracted)

    records = run_table_pipeline(raw_tables)

    if is_special_report:
        if not records and any(
            k in clean_full_text
            for k in (
                "起息日", "到期日", "起始日期", "截止日期", "截至日期", "认购金额", "购买金额",
                "委托理财金额", "受托方", "受托人", "受托银行", "受托金融机构", "预期年化", "预计年化", "现金管理明细表",
            )
        ):
            try:
                pb_tables = _extract_tables_pdfplumber(pdf_bytes)
                if pb_tables:
                    if is_trad:
                        pb_tables = _normalize_tables_t2s(pb_tables)
                    records = run_table_pipeline(pb_tables)
            except Exception:
                pass
        if records:
            for r in records:
                r.pop("_risk_explicit", None)
                r.pop("_minimal_kv_card", None)
            return (company_name, "parsed", f"专项报告提取{len(records)}条记录", records)
        return (company_name, "skipped", "专项报告无逐笔现金管理明细表", [])

    # 提前识别纯额度授权公告，避免在无任何交易明细表的PDF上浪费慢速 pdfplumber 解析；
    # 但必须先尝试正文提取，防止“授权背景 + 正文具体认购”的无表公告被误判为 quota_only
    if (
        not records
        and _looks_like_quota_only(ann["title"], full_text)
        and not any(
            k in full_text
            for k in ("认购金额", "购买金额", "受托方", "受托人", "产品名称", "理财产品名称", "起息日", "到期日")
        )
    ):
        prose_recs = _extract_from_prose(ann, company_name, full_text)
        if prose_recs:
            records = prose_recs
        else:
            return (company_name, "quota_only", "额度授权/审议类公告，无具体购买明细", [])

    if not records:
        try:
            pb_tables = _extract_tables_pdfplumber(pdf_bytes)
            if pb_tables:
                if is_trad:
                    pb_tables = _normalize_tables_t2s(pb_tables)
                records = run_table_pipeline(pb_tables)
            if not records and (
                "香港联合交易所有限公司" in full_text
                or "须予披露交易" in full_text
                or "H股公告" in ann.get("title", "")
            ):
                pb_borderless = _extract_tables_pdfplumber(
                    pdf_bytes,
                    table_settings={"vertical_strategy": "text", "horizontal_strategy": "lines"},
                )
                if pb_borderless:
                    if is_trad:
                        pb_borderless = _normalize_tables_t2s(pb_borderless)
                    records = run_table_pipeline(pb_borderless)
        except Exception:
            pass

    if not records:
        records = _extract_from_prose(ann, company_name, full_text)
    else:
        # 组合公告补提：若表内仅提取到单一交易方向（仅新购或仅赎回），尝试从正文补充另一方向的交易，并避免与表内已有记录重复
        primary_types = {
            r.get("record_type")
            for r in records
            if not str(r.get("parse_method") or "").endswith("_summary12m")
        }
        want_redeem = ("到期赎回" not in primary_types) and any(
            k in full_text for k in ("赎回", "收回本金", "到期收回", "到期兑付")
        )
        want_buy = ("本次新购" not in primary_types) and any(
            k in full_text for k in ("本次购买", "继续购买", "新购", "本次认购", "继续进行", "购买了", "认购了")
        )
        if want_redeem or want_buy:
            prose_extra = _extract_from_prose(ann, company_name, full_text)
            table_records = list(records)
            used_table_idx = set()
            generic_prods = {
                "", "未披露", "理财产品", "银行理财", "结构性存款", "大额存单", "通知存款",
                "定期存款", "协定存款", "收益凭证", "国债逆回购", "货币基金", "现金管理产品", "存款",
            }
            for pr in prose_extra:
                prt = pr.get("record_type")
                if prt in primary_types:
                    continue
                if prt == "到期赎回" and not want_redeem:
                    continue
                if prt == "本次新购" and not want_buy:
                    continue
                p_curr = (pr.get("currency") or "人民币").strip() or "人民币"
                p_inst = clean_text(pr.get("institution_main") or "")
                p_amt = pr.get("amount_wan")
                p_prod = clean_text(pr.get("product_name") or "")
                p_inc = pr.get("actual_income_wan")
                is_dup = False
                for idx, er in enumerate(table_records):
                    if idx in used_table_idx:
                        continue
                    if er.get("record_type") != prt:
                        continue
                    e_curr = (er.get("currency") or "人民币").strip() or "人民币"
                    if e_curr != p_curr:
                        continue
                    e_inst = clean_text(er.get("institution_main") or "")
                    if e_inst and p_inst and e_inst != "未披露" and p_inst != "未披露" and e_inst != p_inst:
                        continue
                    e_amt = er.get("amount_wan")
                    if e_amt is None or p_amt is None or abs(float(e_amt) - float(p_amt)) > 0.05:
                        continue
                    e_prod = clean_text(er.get("product_name") or "")
                    if (
                        e_prod not in generic_prods
                        and p_prod not in generic_prods
                        and e_prod != p_prod
                    ):
                        continue
                    e_inc = er.get("actual_income_wan")
                    if e_inc is not None and p_inc is not None and abs(float(e_inc) - float(p_inc)) > 0.05:
                        continue
                    is_dup = True
                    used_table_idx.add(idx)
                    break
                if not is_dup:
                    records.append(pr)

    if not records and _looks_like_quota_only(ann["title"], full_text):
        return (company_name, "quota_only", "额度授权/审议类公告，无具体购买明细", [])

    if not records and llm_fallback_fn is not None:
        try:
            llm_recs = llm_fallback_fn(ann, company_name, full_text)
            if llm_recs:
                records = llm_recs
        except Exception:
            pass

    if records:
        records = _deduplicate_intra_announcement(records)
        for r in records:
            r.pop("_risk_explicit", None)
            r.pop("_minimal_kv_card", None)
        return (company_name, "parsed", f"提取{len(records)}条记录", records)

    if ann.get("ann_category") in ("待识别", "额度授权") and any(
        k in clean_text(full_text[:2500]) for k in ("拟使用", "拟利用", "额度", "授权", "议案", "预计委托理财")
    ):
        return (company_name, "quota_only", "额度授权类公告（未含单笔产品明细）", [])

    no_detail_msg = _looks_like_no_detail_progress(full_text)
    if no_detail_msg:
        return (company_name, "skipped", no_detail_msg, [])

    return (company_name, "needs_review", "未识别到标准理财明细表（可能为复杂/无框排版）", [])
