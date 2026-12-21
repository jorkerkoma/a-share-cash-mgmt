import hashlib
import re
from datetime import date, datetime, timedelta
from typing import Dict, Optional, Tuple


# 常见银行简称 -> 标准全称映射
BANK_ALIAS_MAP = {
    "工行": "中国工商银行",
    "工商银行": "中国工商银行",
    "农行": "中国农业银行",
    "农业银行": "中国农业银行",
    "建行": "中国建设银行",
    "建设银行": "中国建设银行",
    "中行": "中国银行",
    "交行": "交通银行",
    "邮储": "中国邮政储蓄银行",
    "邮储银行": "中国邮政储蓄银行",
    "邮政储蓄银行": "中国邮政储蓄银行",
    "招行": "招商银行",
    "浦发": "上海浦东发展银行",
    "浦发银行": "上海浦东发展银行",
    "浦东发展银行": "上海浦东发展银行",
    "兴业": "兴业银行",
    "中信": "中信银行",
    "光大": "中国光大银行",
    "光大银行": "中国光大银行",
    "民生": "中国民生银行",
    "民生银行": "中国民生银行",
    "华夏": "华夏银行",
    "广发": "广发银行",
    "平安": "平安银行",
    "浙商": "浙商银行",
    "渤海": "渤海银行",
    "恒丰": "恒丰银行",
    "汇丰": "汇丰银行",
    "渣打": "渣打银行",
    "花旗": "花旗银行",
    "东亚": "东亚银行",
    "星展": "星展银行",
    "国开行": "国家开发银行",
    "农发行": "中国农业发展银行",
    "进出口银行": "中国进出口银行",
    "沪农商行": "上海农村商业银行",
    "苏农银行": "江苏苏州农村商业银行",
    "常熟银行": "江苏常熟农村商业银行",
    "张家港行": "江苏张家港农村商业银行",
    "江阴银行": "江苏江阴农村商业银行",
    "无锡银行": "无锡农村商业银行",
    "紫金银行": "江苏紫金农村商业银行",
    "瑞丰银行": "浙江绍兴瑞丰农村商业银行",
    "青农商行": "青岛农村商业银行",
    "渝农商行": "重庆农村商业银行",
    "重庆农商行": "重庆农村商业银行",
}

BROKER_KEYWORDS = (
    "证券", "中金公司", "中国国际金融", "东方财富", "申万宏源", "国泰君安", "国泰海通",
    "海通证券", "广发证券", "华泰证券", "招商证券", "国信证券", "银河证券", "中信建投",
    "中泰证券", "光大证券", "兴业证券", "方正证券", "长江证券", "安信证券", "国投证券",
    "财通证券", "浙商证券", "东吴证券", "东兴证券", "东北证券", "西南证券", "西部证券",
    "华西证券", "国元证券", "国海证券", "国金证券", "国联证券", "国联民生", "南京证券",
    "华安证券", "第一创业", "太平洋证券", "长城证券", "山西证券", "红塔证券", "中原证券",
    "财达证券", "首创证券", "华创证券", "华福证券", "财信证券", "万联证券", "中航证券",
    "信达证券", "华鑫证券", "东莞证券", "开源证券", "世纪证券", "中邮证券", "中银国际",
    "瑞银证券", "高盛高华", "摩根士丹利",
)

WEALTH_SUB_KEYWORDS = (
    "理财有限责任公司", "理财有限公司", "招银理财", "工银理财", "建信理财", "农银理财",
    "中银理财", "交银理财", "中邮理财", "兴银理财", "信银理财", "光大理财", "浦银理财",
    "平安理财", "民生理财", "华夏理财", "广银理财", "杭银理财", "宁银理财", "苏银理财",
    "南银理财", "上银理财", "青银理财", "徽银理财", "渝农商理财", "北银理财", "汇华理财",
    "贝莱德建信理财", "施罗德交银理财", "法巴农银理财", "高盛工银理财",
)

FLEXIBLE_KEYWORDS = (
    "随时", "无固定", "开放式", "开放", "活期", "T+0", "T+1", "t+0", "t+1", "T+7", "t+7",
    "工作日可赎", "每日可赎", "可转让", "按日", "滚动", "滚存", "不定期", "通知存款",
    "协定存款", "无期限", "永久", "长期", "视情况",
    "随存随取", "随时支取", "通知支取", "随取随用", "随买随卖", "到期日不确定", "按需赎回",
    "以认购方的赎回时间为准", "以委托人的赎回时间为准", "以具体赎回日期为准", "以实际赎回",
)

_NEGATED_FLEX_RE = re.compile(
    r"(?:不[可得能允许支持接受]|不得|无法|禁止|无权|非|不)\s*(?:可|能|得|允许|支持|接受)?\s*(?:提前|随时|自由|任意|按日|每日|工作日)?\s*"
    r"(?:随时(?:可?赎回|可?支取|可?转让)?|可?转让|可?赎回|开放式?|滚动)"
    r"|(?:封闭期内?|锁定期内?|存续期内?)\s*(?:不[可得能允许支持接受]|不得|禁止|无法)[^，,。；;）)]{0,12}"
)


def _has_flexible_clause(text: str) -> bool:
    if not text:
        return False
    stripped = _NEGATED_FLEX_RE.sub("", text)
    return any(k in stripped for k in FLEXIBLE_KEYWORDS)


_ILLEGAL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def clean_text(s: Optional[str]) -> str:
    if not s:
        return ""
    s = _ILLEGAL_CTRL_RE.sub("", str(s))
    s = s.replace("\u3000", " ").replace("\xa0", " ").replace("\r", "")
    s = re.sub(r"\s+", "", s)
    return s.strip()


def clean_keep_spaces(s: Optional[str]) -> str:
    """
    清理 PDF 换行带来的中文词间断行空格，同时保留纯英文/数字词之间的单个空格。
    例：'人民 币结 构性 存款' -> '人民币结构性存款'，'2026219 期单位大 额存单' -> '2026219期单位大额存单'
    """
    if not s:
        return ""
    s = _ILLEGAL_CTRL_RE.sub("", str(s))
    s = s.replace("\u3000", " ").replace("\xa0", " ").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    # 去掉与中文或中文标点相邻的多余空格
    s = re.sub(r"(?<=[\u4e00-\u9fff（）()、，。：；《》“”\-/])\s+", "", s)
    s = re.sub(r"\s+(?=[\u4e00-\u9fff（）()、，。：；《》“”\-/%])", "", s)
    # 去掉连续单个数字间的异常空格（如 '3 6 6 号' -> '366号'）
    s = re.sub(r"(?<=\d)\s+(?=\d)", "", s)
    return s.strip()


def infer_market(sec_code: str) -> str:
    code = (sec_code or "").strip()
    if code.startswith(("60", "68", "90")):
        return "沪市"
    if code.startswith(("00", "30", "20")):
        return "深市"
    if code.startswith(("4", "8", "92")):
        return "北交所"
    return "A股"


def normalize_institution(raw: str, body_text: str = "") -> Tuple[str, str, str]:
    """
    返回 (institution_type, institution_main, branch_name)
    """
    text = clean_text(raw)
    if not text or text in ("-", "--", "—", "——", "－", "–", "/", "无", "不适用", "N/A", "暂无", "未披露"):
        return ("其他", "", "未披露")

    # 去掉前缀序号或括号备注
    text_clean = re.sub(r"^[\d一二三四五六七八九十]+[、.．)]", "", text)
    # 去掉“（以下简称...）”
    text_clean = re.sub(r"[（(]以下简称[^）)]*[）)]", "", text_clean)

    # 修正公告原文常见银行笔误及列粘连脏字符
    text_clean = text_clean.replace("中国建行股份股份有限公司", "中国建设银行股份有限公司")
    text_clean = text_clean.replace("中国建行股份有限公司", "中国建设银行股份有限公司")
    text_clean = text_clean.replace("中国农行股份有限公司", "中国农业银行股份有限公司")
    text_clean = text_clean.replace("中国农业银河股份有限公司", "中国农业银行股份有限公司")
    text_clean = re.sub(r"^单(?=中国(?:建设|工商|农业|邮政储蓄)?银行)", "", text_clean)
    text_clean = text_clean.replace("股结份有限公司", "股份有限公司")

    # 规整常见外资/中英文混排银行名称
    raw_sp = clean_keep_spaces(raw)
    upper_raw = raw_sp.upper()
    en_bank_norm = [
        (r"CHINA\s*MERCHANTS\s*BANK", "招商银行"),
        (r"J\.?\s*P\.?\s*MORGAN\s*CHASE\s*BANK|JPMORGAN\s*CHASE\s*BANK", "摩根大通银行"),
        (r"THE\s*HONG\s*KONG\s*AND\s*SHANGHAI\s*BANKING|THEHONGKONGANDSHANGHAIBANKING|HK\s+AND\s+SHANGHAI\s+BANKING", "汇丰银行"),
        (r"CHINA\s*CIT[IL]C\s*BANK\s*INTERNATION\s*AL", "中信银行（国际）"),
    ]
    for pat_eb, std_eb in en_bank_norm:
        if re.search(pat_eb, upper_raw):
            return ("银行", std_eb, "未披露")
    if "华泰国际金融产品" in text_clean:
        return ("券商", "华泰国际", "未披露")

    # 1. 判断机构类型（兼容中文及常见外资银行英文名）
    inst_type = "其他"
    if any(k in text_clean for k in WEALTH_SUB_KEYWORDS) or (
        "理财" in text_clean
        and "银行" not in text_clean
        and not any(p in text_clean for p in ("理财产品", "理财计划", "理财A款", "理财B款", "理财C款"))
    ):
        inst_type = "银行理财子"
    elif any(k in text_clean for k in ("资本管理", "私募基金", "私募证券", "资产管理", "资管", "期货")) or (
        "基金" in text_clean and "银行" not in text_clean
    ):
        inst_type = "基金/资管"
    elif "证券" in text_clean or "SECURITIES" in upper_raw:
        inst_type = "券商"
    elif "信托" in text_clean or "TRUST" in upper_raw:
        inst_type = "信托"
    elif (
        any(k in text_clean for k in ("银行", "农商行", "商行", "信用社", "信用联社", "农信"))
        or any(eb in upper_raw for eb in ("BANK", "BNP PARIBAS", "HSBC", "CITIBANK", "JPMORGAN", "STANDARD CHARTERED", "DBS", "OCBC", "UOB"))
    ):
        inst_type = "银行"
    elif any(k in text_clean for k in BROKER_KEYWORDS):
        inst_type = "券商"
    elif any(text_clean.startswith(a) for a in BANK_ALIAS_MAP):
        inst_type = "银行"
    elif text_clean == "海通" or text_clean.startswith("海通"):
        inst_type = "券商"

    # 若是英文外资银行名称，保留英文单词空格便于阅读并规整常见断词/分行
    if inst_type == "银行" and re.search(r"[A-Za-z]{4,}", upper_raw) and not re.search(r"[\u4e00-\u9fff]{2,}", text_clean):
        en_name = clean_keep_spaces(raw)
        en_name = re.sub(r"Internation\s+al", "International", en_name, flags=re.I)
        en_name = re.sub(r"HongKong", "Hong Kong", en_name, flags=re.I)
        en_name = re.sub(r"\(Wealth Management\)", "", en_name, flags=re.I).strip()
        br = "未披露"
        m_en = re.search(r"([A-Za-z\s]+BRANCH|HONG KONG|HONG|SINGAPORE|NEW YORK)$", en_name, re.I)
        if m_en and len(en_name) > len(m_en.group(1)) + 4:
            br = m_en.group(1).strip(" ,-")
            if br.upper() == "HONG":
                br = "Hong Kong"
            en_name = en_name[: m_en.start()].strip(" ,-")
        return ("银行", en_name, br)

    # 2. 提取主机构 + 分支行/营业部
    main = text_clean
    branch = "未披露"

    if inst_type == "银行":
        # 优先匹配：...银行(股份有限公司|有限责任公司|有限公司)? + (XXX分行/支行/营业部/营业室/总行营业部)
        m = re.match(
            r"^(.*?(?:农村商业银行|城市商业银行|村镇银行|商业银行|发展银行|储蓄银行|农业银行|工商银行|建设银行|中国银行|交通银行|招商银行|兴业银行|中信银行|光大银行|民生银行|华夏银行|广发银行|平安银行|浙商银行|渤海银行|恒丰银行|农商行|银行|信用合作联社|信用联社|信用社))(?:股份有限公司|有限责任公司|有限公司)?(?:（中国）|\(中国\))?(?:有限公司)?(.*)$",
            text_clean,
        )
        if m:
            main_part = m.group(1)
            rest = m.group(2).strip(" -—、，,（）()")
            # 有时候银行名后紧跟“（中国）有限公司XX分行”
            rest = re.sub(r"^(?:股份有限公司|有限责任公司|有限公司|（中国）|\(中国\))+", "", rest)
            main = main_part
            if rest:
                # 仅提取真实分支行/营业部片段，严防银行名后紧跟产品名称（如“苏州分行单位人民币定制型结构性存款”或“企业金融人民币结构性存款产品”）混入分行字段
                m_br = re.match(
                    r"^([\u4e00-\u9fa5A-Za-z0-9·()（）]{1,28}?(?:分行营业部|支行营业部|分行|支行|营业部|营业室|营业厅|分理处|储蓄所|网点|中心))",
                    rest,
                )
                if m_br:
                    cand_br = m_br.group(1).strip(" -—、，,（）()")
                    if not any(
                        bad in cand_br
                        for bad in ("存款", "理财", "存单", "产品", "收益", "结构", "系列", "财富", "计划", "基金", "信托")
                    ):
                        branch = cand_br
                elif (
                    len(rest) >= 2
                    and len(rest) <= 14
                    and not any(
                        bad in rest
                        for bad in (
                            "股份", "有限", "公司", "存款", "理财", "存单", "产品", "结构", "收益",
                            "系列", "挂钩", "财富", "添利", "智信", "金芙蓉", "保本", "浮动", "通知",
                            "协定", "定期", "对公", "企业金融", "单位", "人民币", "看涨", "看跌",
                            "区间", "凭证", "计划", "基金", "信托", "代码", "编号", "类型", "金额",
                            "期限", "利率", "金融机构", "其他", "/", "：", ":", "“", "”",
                        )
                    )
                    and not rest.startswith(("及", "/"))
                    and not re.search(r"\d{2,}|[（(][一二三四五六七八九十\d]+[）)]", rest)
                ):
                    branch = rest
                    if branch.endswith(("支", "分")) and len(branch) >= 3:
                        branch = branch + "行"
        else:
            # 可能是简称开头，例如 “工行苏州分行” / “农行XX支行”
            for alias, full_name in sorted(BANK_ALIAS_MAP.items(), key=lambda x: -len(x[0])):
                if text_clean.startswith(alias):
                    main = full_name
                    rest = text_clean[len(alias):].strip(" -—、（）()")
                    if rest and re.search(r"(?:分行营业部|支行营业部|分行|支行|营业部|营业室|分理处|网点|中心)$", rest):
                        branch = rest
                    break

        # 标准化主银行名称
        main = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)$", "", main)
        main = re.sub(r"[（(]中国[）)]$", "", main)
        if main in BANK_ALIAS_MAP:
            main = BANK_ALIAS_MAP[main]
        else:
            # 去掉城市前缀外的多余词，保持干净
            for alias, full_name in BANK_ALIAS_MAP.items():
                if main == alias:
                    main = full_name
                    break
            if main.endswith("农商行") and len(main) >= 4:
                main = main[:-3] + "农村商业银行"

    elif inst_type == "券商":
        m = re.match(
            r"^(.*?(?:证券|中金公司|中国国际金融))(?:股份有限公司|有限责任公司|有限公司)?(.*)$",
            text_clean,
        )
        if m:
            main = m.group(1)
            rest = re.sub(r"^(?:股份有限公司|有限责任公司|有限公司)+", "", m.group(2)).strip(" -—（）()")
            if rest and any(k in rest for k in ("营业部", "分公司", "分支机构", "中心")):
                branch = rest
        else:
            # 可能是产品名里带券商简称（如“中信建投臻享财富2003号...”、“中信建投收益凭证...”）
            for bk in sorted(BROKER_KEYWORDS, key=lambda x: -len(x)):
                if bk in text_clean:
                    main = bk if bk.endswith(("证券", "公司", "金融")) else f"{bk}证券"
                    break
            else:
                if text_clean == "海通" or text_clean.startswith("海通"):
                    main = "海通证券"
                    rest = text_clean[2:].strip(" -—（）()")
                    if rest and any(k in rest for k in ("营业部", "分公司", "分支机构", "中心")):
                        branch = rest
        if main in ("中金公司", "中国国际金融"):
            main = "中金公司"
        main = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)$", "", main)
        if main == "中国国际金融":
            main = "中金公司"

    elif inst_type == "银行理财子":
        m = re.search(r"([\u4e00-\u9fa5]{2,10}理财)", text_clean)
        main = m.group(1) if m else re.sub(r"(?:有限责任公司|股份有限公司|有限公司)$", "", text_clean)

    elif inst_type == "信托":
        # 避免把“中信信托启元1号财富管理服务信托”整串产品名当机构名
        m = re.search(r"([\u4e00-\u9fa5]{2,10}信托)", text_clean)
        cand = m.group(1) if m else re.sub(r"(?:有限责任公司|股份有限公司|有限公司)$", "", text_clean)
        main = "" if cand.startswith("号") else cand

    elif inst_type == "基金/资管":
        m = re.search(r"([\u4e00-\u9fa5]{2,10}(?:基金|资管|资产管理|资本管理|期货))", text_clean)
        cand = m.group(1) if m else re.sub(r"(?:有限责任公司|股份有限公司|有限公司)$", "", text_clean)
        main = "" if cand.startswith("号") else cand

    else:
        main = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)$", "", text_clean)

    # 拦截明显非机构的脏值（纯数字、百分比、过短泛称、通用类目、产品类型错入受托方）
    if (
        not main
        or re.search(r"^\d|%", main)
        or main.startswith(("号", "——", "--"))
        or any(
            bad in main
            for bad in (
                "大额存单", "固定收益类", "结构性存款", "累计购买", "十二个月", "募集资金", "自有资金", "网上银行",
                "委托理财", "投资理财", "银行理财", "结构性理财", "券商理财", "现金管理", "办理了", "购买了", "认购了",
            )
        )
        or main in (
            "银行", "商业银行", "托商业银行", "大型商业银行", "国内大型商业银行", "国有大型商业银行", "股份制商业银行",
            "证券", "理财", "信托", "基金", "资管", "机构", "金融机构", "金融机构理财", "合格专业机构",
            "公司", "交易所产品", "人民币结构性存款",
        )
    ):
        return ("其他", "未披露", "未披露")

    # 3. 如果表格中未披露分行，尝试从公告正文中反查该银行的唯一分支行
    if branch == "未披露" and body_text and main and inst_type in ("银行", "券商"):
        branch_found = _find_branch_in_body(main, inst_type, body_text)
        if branch_found:
            branch = branch_found

    if branch and branch != "未披露":
        branch = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)", "", branch).strip(" -—、，,（）()")
    if not branch or branch in ("总行", "公司", "有限公司", "股份有限公司"):
        branch = "未披露"

    return (inst_type, main, branch)


def _find_branch_in_body(main: str, inst_type: str, body_text: str) -> str:
    clean_body = clean_text(body_text)
    escaped = re.escape(main)
    if inst_type == "银行":
        pat = rf"{escaped}(?:股份有限公司|有限责任公司|有限公司)?(?:（中国）|\(中国\))?(?:有限公司)?([\u4e00-\u9fa5A-Za-z0-9]{{2,18}}(?:分行营业部|分行|支行|营业部))"
    else:
        pat = rf"{escaped}(?:股份有限公司|有限责任公司|有限公司)?([\u4e00-\u9fa5A-Za-z0-9]{{2,18}}(?:证券营业部|营业部|分公司))"
    matches = set(re.findall(pat, clean_body))
    # 过滤掉像“账户开立在XX支行”但出现多个不同支行时的歧义（只保留唯一或最多提取第一个清晰分支行？为严谨，仅当唯一时自动补全！）
    filtered = [
        m for m in matches
        if not any(
            bad in m
            for bad in (
                "募集资金", "专用", "专户", "监管", "协议", "公司", "签署", "购买", "开展", "办理",
                "银行", "存款", "理财", "产品", "存单", "结构", "收益", "通知", "定期", "协定",
                "证券", "信托", "基金", "公告", "闲置", "资金", "理财产品",
            )
        )
    ]
    if len(filtered) == 1:
        return filtered[0]
    return ""


def normalize_product_type(product_name: str, product_type_raw: str = "") -> str:
    combined = f"{product_name or ''} {product_type_raw or ''}"
    if "结构性存款" in combined or "挂钩型" in combined or "共赢智信" in combined or "蕴通财富" in combined or "点金看涨" in combined or "点金看跌" in combined or "聚赢" in combined:
        return "结构性存款"
    if "大额存单" in combined:
        return "大额存单"
    if "通知存款" in combined:
        return "通知存款"
    if "协定存款" in combined:
        return "协定存款"
    if "定期存款" in combined or "定存" in combined or "整存整取" in combined or "定期储蓄" in combined or "定期存单" in combined:
        return "定期存款"
    if "收益凭证" in combined or "本金保障" in combined or "质押式报价回购" in combined or "报价回购" in combined:
        return "券商收益凭证"
    if "逆回购" in combined or "国债回购" in combined:
        return "国债逆回购"
    if "货币基金" in combined or "货币市场基金" in combined:
        return "货币基金"
    if "信托" in combined:
        return "信托产品"
    if "资管" in combined or "资产管理计划" in combined or "集合资产" in combined:
        return "资管计划"
    if "存款" in combined or "存单" in combined:
        return "其他存款"
    if any(k in combined for k in ("理财", "固定收益", "保本", "浮动收益", "现金管理", "封闭式", "开放式", "净值型")):
        return "银行/机构理财"
    return "其他"


RISK_LEVEL_ORDER = (
    "R1(低风险)",
    "R2(中低风险)",
    "R3(中风险)",
    "R4(中高风险)",
    "R5(高风险)",
    "未披露",
)


def parse_explicit_risk_level(text: str, allow_bare_words: bool = False) -> str:
    """
    从明确的风险评级字段或带锚点的文本中解析标准 R1-R5 风险级别。
    严格带词边界校验，避免产品编号（如 JR1901 / SRYR39 / ARFR2507）误触发。
    """
    if not text:
        return ""
    s = clean_keep_spaces(text)
    if not s or s in ("-", "--", "/", "无", "不适用", "未披露"):
        return ""
    u = s.upper()

    # 1. 明确的 R1-R5 / PR1-PR5 / SR1-SR5（严防字母数字编码粘连）
    m = re.search(r"(?<![A-Za-z0-9])(?:PR|SR|P|R)\s*([1-5])(?![A-Za-z0-9])", u)
    if m:
        return RISK_LEVEL_ORDER[int(m.group(1)) - 1]

    # 2. 中文/罗马数字风险级别（必须处于专门风险字段，或含“风险/评级/等级”锚点）
    if allow_bare_words or any(k in s for k in ("风险", "评级", "等级")):
        # ASCII 罗马数字先按边界最长匹配（III/II/IV/I/V），避免 III级 被子串 II级 误判为 R2
        m_roman = re.search(r"(?<![A-Za-z])(III|II|IV|I|V)\s*级", u)
        if m_roman:
            return {
                "I": "R1(低风险)",
                "II": "R2(中低风险)",
                "III": "R3(中风险)",
                "IV": "R4(中高风险)",
                "V": "R5(高风险)",
            }[m_roman.group(1)]
        # 先匹配复合词（中低/较低/中高/较高），再匹配单字（低/中/高）
        if any(k in s for k in ("中低风险", "较低风险", "中等偏低", "稳健型", "二级", "2级", "Ⅱ级")) or (
            allow_bare_words and u in ("中低", "较低", "稳健", "2", "II", "Ⅱ")
        ):
            return "R2(中低风险)"
        if any(k in s for k in ("中高风险", "较高风险", "中等偏高", "进取型", "四级", "4级", "Ⅳ级")) or (
            allow_bare_words and u in ("中高", "较高", "进取", "4", "IV", "Ⅳ")
        ):
            return "R4(中高风险)"
        if any(k in s for k in ("极低风险", "低风险", "基本无风险", "谨慎型", "保守型", "一级", "1级", "Ⅰ级")) or (
            allow_bare_words and u in ("极低", "低", "谨慎", "保守", "1", "I", "Ⅰ")
        ):
            return "R1(低风险)"
        if any(k in s for k in ("中风险", "中等风险", "平衡型", "三级", "3级", "Ⅲ级")) or (
            allow_bare_words and u in ("中", "中等", "平衡", "3", "III", "Ⅲ")
        ):
            return "R3(中风险)"
        if any(k in s for k in ("高风险", "激进型", "五级", "5级", "Ⅴ级")) or (
            allow_bare_words and u in ("高", "激进", "5", "V", "Ⅴ")
        ):
            return "R5(高风险)"

    # 3. 兼容产品类型原始列中直接写“低风险/稳健型”等完整短标签
    if s in ("低风险", "极低风险", "谨慎型", "保守型"):
        return "R1(低风险)"
    if s in ("中低风险", "较低风险", "稳健型"):
        return "R2(中低风险)"
    if s in ("中风险", "中等风险", "平衡型"):
        return "R3(中风险)"
    if s in ("中高风险", "较高风险", "进取型"):
        return "R4(中高风险)"
    if s in ("高风险", "激进型"):
        return "R5(高风险)"
    return ""


def normalize_risk_level(
    risk_raw: str = "",
    product_type: str = "",
    product_type_raw: str = "",
    product_name: str = "",
    institution_type: str = "",
    fund_source: str = "",
) -> str:
    """
    依据银行/理财子/券商通行的 R1-R5 风险等级体系归类产品风险级别：
      1) 优先采纳公告明确披露的风险评级（表格风险列 / 合同主要条款 / 正文风险评级字段）；
      2) 若公告未直接标注 R1-R5，按金融产品法定属性与合规分类规则推导（存款/国债/货基/现金管理类/保本 -> R1，
         固收类银行理财/非保本固收资管/浮动收益凭证 -> R2，混合/FOF/信托/私募 -> R3，权益/股票 -> R4，衍生品 -> R5）；
      3) 信息严重缺失无法判断时返回“未披露”。
    """
    # 1. 显式风险评级字段优先
    explicit = parse_explicit_risk_level(risk_raw, allow_bare_words=True)
    if explicit:
        return explicit

    # 2. 产品类型原值中携带的显式风险评级（如 "固定收益类R2"、"PR1"、"中低风险浮动收益型"）
    explicit = parse_explicit_risk_level(product_type_raw, allow_bare_words=False)
    if explicit:
        return explicit

    # 3. 产品名称中括号标注的 R1-R5 或含“风险”显式评级
    if product_name:
        m_pn = re.search(r"[（(\[【]\s*(?:PR|SR|R)\s*([1-5])\s*[）)\]】]", str(product_name).upper())
        if m_pn:
            return RISK_LEVEL_ORDER[int(m_pn.group(1)) - 1]
        if "风险" in product_name:
            explicit = parse_explicit_risk_level(product_name, allow_bare_words=False)
            if explicit:
                return explicit

    pt = (product_type or "").strip()
    raw = (product_type_raw or "").strip()
    name = (product_name or "").strip()
    comb = f"{name} {raw}"

    is_non_guar = "非保本" in comb
    is_guar = (not is_non_guar) and any(
        k in comb for k in ("保本", "本金保障", "按约定还本付息", "固定利率")
    )
    has_explicit_guar_in_name = any(k in name for k in ("保本", "本金保障"))

    # 4. 银行存款类、国债/逆回购、货币基金 -> R1(低风险)
    if pt in ("大额存单", "定期存款", "通知存款", "协定存款", "国债逆回购", "货币基金"):
        return "R1(低风险)"
    if pt == "结构性存款":
        # 结构性存款受存款保险保障本金，仅在明确标注非保本且产品名不含“保本”时归为 R2
        return "R2(中低风险)" if (is_non_guar and not has_explicit_guar_in_name) else "R1(低风险)"
    if pt == "其他存款":
        # 剔除理财子发行的“同业存单及存款增强/固收类理财产品”（非保本净值型 -> R2）
        if is_non_guar or any(k in comb for k in ("同业存单及存款", "理财产品", "固收类", "固定收益类")):
            return "R2(中低风险)"
        return "R1(低风险)"
    if any(
        k in comb
        for k in (
            "定期存单", "可转让存单", "单位定期", "七天通知", "7天通知",
            "国债", "GC001", "R-001", "质押式报价回购", "报价回购", "债券通用回购",
        )
    ):
        return "R1(低风险)"

    # 5. 银行/理财子现金管理类理财（排除纯债/中短债/进取系列及信托计划）-> R1(低风险)
    is_bond = any(k in comb for k in ("中短债", "短债", "纯债", "债券型", "债基"))
    is_progressive_series = "进取" in name
    if (
        pt != "信托产品"
        and not is_bond
        and not is_progressive_series
        and any(
            k in comb
            for k in (
                "现金管理类", "现金管理型", "现金管理产品", "零钱宝", "添利宝", "添利快线",
                "时时付", "天天利", "天添利", "天添金", "天添盈", "乐享天天", "安享天添",
                "天天增利", "朝朝宝", "日日鑫", "日日盈", "日日享", "活期宝", "活期理财",
                "稳添利日盈", "活钱", "T+0", "t+0",
            )
        )
    ):
        return "R1(低风险)"

    # 6. 明确保本/本金保障型产品 -> R1(低风险)
    if is_guar:
        return "R1(低风险)"

    # 7. 衍生品类 -> R5；权益/股票类 -> R4
    if any(k in comb for k in ("衍生品类", "商品及金融衍生品")):
        return "R5(高风险)"
    if any(k in comb for k in ("权益类", "股票型", "偏股", "股票基金")):
        return "R4(中高风险)"

    # 8. 信托产品 / 混合类 / FOF / 多资产 / 私募基金 / 真雪球期权 -> R3(中风险)
    if pt == "信托产品":
        if "现金管理" in comb:
            return "R2(中低风险)"
        return "R3(中风险)"
    has_true_snowball = ("雪球" in comb) and ("金雪球" not in comb)
    if has_true_snowball or any(
        k in comb
        for k in (
            "混合类", "FOF", "fof", "多资产", "股债混合", "固收+", "可转债",
            "量化", "私募投资基金", "私募基金", "私募证券", "全球资产配置",
        )
    ):
        return "R3(中风险)"

    # 9. 券商收益凭证（保本/固定收益凭证/募集资金合规保本 -> R1；非保本/浮动收益 -> R2）
    if pt == "券商收益凭证" or "收益凭证" in comb or "收益类凭证" in comb:
        if is_non_guar or "浮动收益" in comb or "挂钩" in comb:
            return "R2(中低风险)"
        if any(k in comb for k in ("固定收益凭证", "节节升利", "收益宝", "稳健宝")) or fund_source in ("募集资金", "闲置募集资金"):
            return "R1(低风险)"
        return "R2(中低风险)"

    # 10. 固定收益类银行理财 / 净值型银行理财 / 固收资管计划 / 公募债基 -> R2(中低风险)
    if pt in ("银行/机构理财", "资管计划"):
        return "R2(中低风险)"
    if is_non_guar or is_bond or any(
        k in comb for k in ("固定收益", "净值型", "封闭式", "开放式", "理财产品", "理财计划", "资产管理", "公募", "债券")
    ):
        return "R2(中低风险)"

    # 11. 其他类别中仍明确含“存单/存款”的兜底 -> R1(低风险)
    if "存单" in comb or "存款" in comb:
        return "R1(低风险)"

    return "未披露"


_CN_UPPER_DIGITS = {
    "零": 0, "〇": 0, "壹": 1, "一": 1, "贰": 2, "二": 2, "两": 2, "叁": 3, "三": 3,
    "肆": 4, "四": 4, "伍": 5, "五": 5, "陆": 6, "六": 6, "柒": 7, "七": 7,
    "捌": 8, "八": 8, "玖": 9, "九": 9,
}
_CN_SMALL_UNITS = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}


def parse_cn_upper_amount_wan(val_raw: str) -> Optional[float]:
    """
    解析纯中文大写/汉字金额并转换为“万元”（如 '贰仟万元' -> 2000.0, '柒仟伍佰万元' -> 7500.0,
    '壹亿伍仟万元整' -> 15000.0, '贰仟肆佰伍拾万元' -> 2450.0, '玖拾伍万元' -> 95.0）。
    """
    raw = clean_text(val_raw)
    if not raw or not any(ch in raw for ch in "壹贰叁肆伍陆柒捌玖拾佰仟万亿"):
        return None
    # 剥离常见币种前缀与“整/正”尾缀
    s = re.sub(r"^(?:人民币|约|合计|共计|本金|金额)?", "", raw)
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = re.sub(r"(?:人民币)?(?:元)?(?:整|正)?$", "", s)
    if not s or not re.fullmatch(r"[零〇壹一贰二两叁三肆四伍五陆六柒七捌八玖九拾十佰百仟千万亿点]+", s):
        return None
    # 至少必须含一个数字或单位（且含“万/亿/仟/佰/拾”，防止把普通汉字误解析）
    if not any(u in s for u in "万亿仟千佰百拾十"):
        return None

    def _parse_sec(sec: str) -> float:
        total = 0
        num = 0
        has_any = False
        for ch in sec:
            if ch in _CN_UPPER_DIGITS:
                num = _CN_UPPER_DIGITS[ch]
                has_any = True
            elif ch in _CN_SMALL_UNITS:
                unit = _CN_SMALL_UNITS[ch]
                if num == 0 and not has_any:
                    num = 1
                total += num * unit
                num = 0
                has_any = True
        return float(total + num)

    yi_part = 0.0
    wan_part = 0.0
    rem_part = 0.0
    rest = s
    if "亿" in rest:
        left, rest = rest.split("亿", 1)
        yi_part = _parse_sec(left) if left else 1.0
    if "万" in rest:
        left, rest = rest.split("万", 1)
        wan_part = _parse_sec(left) if left else 1.0
    if rest:
        # 处理“壹亿伍”或“贰万伍”省写（暂保守按原位解析）
        rem_part = _parse_sec(rest)

    val_wan = yi_part * 10000.0 + wan_part + rem_part / 10000.0
    if val_wan <= 0:
        return None
    return round(val_wan, 4)


def parse_amount_wan(val_raw: str, header_raw: str = "", table_unit_hint: str = "") -> Tuple[Optional[float], str]:
    """
    解析金额并统一转换为“万元”，返回 (amount_wan, currency)。
    若原文为外币并附带人民币折算（如 '1,100亿印尼盾（约4,157.01万人民币）'），自动提取人民币折算值！
    """
    raw = clean_text(val_raw)
    if not raw or raw in ("-", "--", "—", "——", "－", "/", "无", "不适用"):
        return (None, "人民币")

    # 拒绝产品说明书公式/起点条款（如博闻科技、天佑德酒）以及串列误落入金额列的产品全称（如格利尔 CSDVY202403953）
    if len(raw) > 36 and any(
        k in raw for k in ("起点金额", "认购起点", "份额面值", "四舍五入", "整数倍", "计算公式", "到期兑付金额=")
    ):
        return (None, "人民币")
    if any(
        k in raw for k in ("结构性存款", "大额存单", "理财产品", "收益凭证", "资产管理计划", "集合资金信托", "定期存款", "通知存款", "协定存款")
    ) and not any(k in raw for k in ("人民币", "万元", "亿元", "基本存款额度", "起存金额", "基本额度")):
        return (None, "人民币")

    # 优先检查括号内是否已折算为人民币（常见于海外子公司印尼盾/越南盾/美元存款公告，兼容跨行截断缺右括号）
    rmb_eq = re.search(
        r"[（(][^）)]*?(?:约|折合|合)?(?:人民币)?\s*([\d,]+(?:\.\d+)?)\s*(万|亿)?\s*(人民币元|元|人民币)(?:[^）)]*[）)]|$)",
        raw,
    )
    if rmb_eq and any(fc in raw for fc in ("印尼", "越南", "泰铢", "美元", "港元", "港币", "欧元", "日元", "英镑", "台币", "韩元", "林吉特")):
        num = float(rmb_eq.group(1).replace(",", ""))
        u = rmb_eq.group(2) or ""
        tail_u = rmb_eq.group(3) or ""
        if u == "亿":
            return (round(num * 10000.0, 4), "人民币")
        if u == "万":
            return (round(num, 4), "人民币")
        if "元" in tail_u:
            return (round(num / 10000.0, 4), "人民币")
        return (round(num / 10000.0 if num >= 100000 else num, 4), "人民币")

    # 中文大写金额后附括号阿拉伯数字（如“壹亿伍仟万元整（￥150,000,000）”或“伍仟壹佰万元整（￥51,000,000）”）：
    # 括号内 ￥/¥/RMB 数字单位必为“元”，绝不可再乘以括号外的中文大写“亿/万”！
    cny_paren = re.search(r"[（(]\s*(?:￥|¥|RMB|人民币)\s*([\d,]+(?:\.\d+)?)\s*(?:元)?\s*(?:[）)]|$)", raw, re.I)
    if cny_paren and any(ch in raw for ch in "壹贰叁肆伍陆柒捌玖拾佰仟"):
        num = float(cny_paren.group(1).replace(",", ""))
        return (round(num / 10000.0, 4), "人民币")

    combined_unit = f"{raw}|{header_raw or ''}|{table_unit_hint or ''}"
    upper_u = combined_unit.upper()
    currency = "人民币"
    if "印尼" in combined_unit or "卢比" in combined_unit or "IDR" in upper_u or re.search(r"[万亿]\s*印(?:$|[^\u4e00-\u9fa5])", raw):
        currency = "印尼盾"
    elif "越南" in combined_unit or "VND" in upper_u:
        currency = "越南盾"
    elif "泰铢" in combined_unit or "THB" in upper_u:
        currency = "泰铢"
    elif "新台币" in combined_unit or "台币" in combined_unit or "TWD" in upper_u:
        currency = "新台币"
    elif "美元" in combined_unit or "USD" in upper_u or "$" in raw:
        currency = "美元"
    elif "港元" in combined_unit or "港币" in combined_unit or "HKD" in upper_u:
        currency = "港币"
    elif "欧元" in combined_unit or "EUR" in upper_u:
        currency = "欧元"
    elif "日元" in combined_unit or "JPY" in upper_u:
        currency = "日元"
    elif "英镑" in combined_unit or "GBP" in upper_u:
        currency = "英镑"
    elif "新加坡元" in combined_unit or "新币" in combined_unit or "SGD" in upper_u:
        currency = "新加坡元"
    elif "澳元" in combined_unit or "AUD" in upper_u:
        currency = "澳元"
    elif "韩元" in combined_unit or "KRW" in upper_u:
        currency = "韩元"
    elif "林吉特" in combined_unit or "马币" in combined_unit or "MYR" in upper_u:
        currency = "林吉特"

    # 纠偏公告原文偶发笔误千分位：
    # 1) 全角逗号 '10，000' -> '10,000'（世运电路）
    # 2) 末尾小数点误打成逗号 '8,000,00' -> '8,000.00'（永和股份）
    # 3) 中间两位错位千分位 '50,00,000.00' -> '5,000,000.00'（协昌科技）
    # 4) 千分位误打成句点 '15.000.00' -> '15,000.00'（斯达半导）
    raw_num_scan = raw.replace("，", ",")
    raw_num_scan = re.sub(r"(\d{1,3}(?:,\d{3})+),(\d{2})(?!\d)", r"\1.\2", raw_num_scan)
    raw_num_scan = re.sub(r"(\d{1,3}),(\d{2}),(\d{3})", r"\1\2,\3", raw_num_scan)
    raw_num_scan = re.sub(r"(\d{1,3})\.(\d{3})(?=\.\d{1,2}(?:\D|$))", r"\1,\2", raw_num_scan)
    # 抽取数值（注意：带千分位逗号的分支必须至少包含一个逗号，避免 1000 被截断成 100！）
    m = re.search(r"([+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[+-]?\d+(?:\.\d+)?)", raw_num_scan)
    if not m:
        cn_val = parse_cn_upper_amount_wan(raw)
        if cn_val is not None:
            return (cn_val, currency)
        return (None, currency)
    num_str = m.group(1).replace(",", "")
    try:
        num = float(num_str)
    except ValueError:
        return (None, currency)

    # 若表头/表前已明确为“万元”，单元格仅在括号中补充外币币种（如 '9.60（美元）'）表示 9.60 万美元，不得误降级为“元”
    raw_for_yuan_chk = re.sub(
        r"[（(]\s*(?:美元|港元|港币|欧元|日元|英镑|澳元|新币|新加坡元|台币|新台币|泰铢|韩元|林吉特|USD|HKD|EUR|JPY|GBP|AUD|SGD|TWD|THB|KRW|MYR)\s*[）)]",
        "",
        raw,
        flags=re.I,
    )
    has_tbl_wan = bool(re.search(r"[万亿千]", f"{header_raw or ''}|{table_unit_hint or ''}"))

    # 判定单位优先级：单元格自带 > 表头 > 表前提示 > 数量级启发式
    unit = None
    if re.search(r"亿", raw):
        unit = "yi"
    elif re.search(r"百万", raw):
        unit = "baiwan"
    elif re.search(r"万", raw):
        unit = "wan"
    elif re.search(r"千元", raw):
        unit = "qian"
    elif re.search(r"(?:元|美元|港元|港币|欧元)", raw_for_yuan_chk) and not (has_tbl_wan and raw_for_yuan_chk != raw):
        unit = "yuan"
    elif re.search(r"亿", header_raw or ""):
        unit = "yi"
    elif re.search(r"百万", header_raw or ""):
        unit = "baiwan"
    elif re.search(r"万", header_raw or ""):
        unit = "wan"
    elif re.search(r"千", header_raw or ""):
        unit = "qian"
    elif re.search(
        r"[（(]\s*(?:人民币[：:]?\s*)?(?:元|美元|港元|港币|欧元|日元|英镑|新加坡元|新币|澳元|韩元|泰铢|新台币|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR)\s*[）)]"
        r"|单位[：:]\s*(?:人民币)?(?:元|美元|港元|港币|欧元|日元|英镑|新加坡元|新币|澳元|韩元|泰铢|新台币|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR)"
        r"|金额[（(](?:元|美元|港元|港币|欧元|日元|英镑|USD|HKD|EUR|JPY|GBP)[）)]",
        header_raw or "",
        re.I,
    ):
        unit = "yuan"
    elif re.search(r"亿", table_unit_hint or ""):
        unit = "yi"
    elif re.search(r"百万", table_unit_hint or ""):
        unit = "baiwan"
    elif re.search(r"万", table_unit_hint or ""):
        unit = "wan"
    elif re.search(r"千", table_unit_hint or ""):
        unit = "qian"
    elif re.search(r"元|港币|英镑|新币|泰铢|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR", table_unit_hint or "", re.I):
        unit = "yuan"
    elif re.match(r"^[￥¥]", raw) and abs(num) >= 100_000:
        unit = "yuan"

    if unit == "yi":
        val_wan = num * 10000.0
    elif unit == "baiwan":
        val_wan = num * 100.0
    elif unit == "qian":
        val_wan = num / 10.0
    elif unit == "yuan":
        val_wan = num / 10000.0
    elif unit == "wan":
        # 纠偏专项报告/公告表头误标“万元”而正文单元格实际填“元”的极端放大（如新洁能 50,000,000.00）：
        # 单笔人民币理财若在“万元”列写出 >= 1,000,000（即 >= 100亿元/笔）且单元格自身未写“万/亿”，实为“元”
        if currency == "人民币" and abs(num) >= 1_000_000 and not re.search(r"[万亿]", raw):
            val_wan = num / 10000.0
        else:
            val_wan = num
    else:
        # 未标注单位时：单笔理财如果数值 >= 1,000,000（即若按万元算>=100亿），极大概率原单位是“元”
        if abs(num) >= 1_000_000:
            val_wan = num / 10000.0
        else:
            val_wan = num

    # 超大面额小币种（印尼盾/越南盾）若公告未附折合人民币，按参考汇率折算为万元人民币，避免将亿级印尼盾/越南盾直接计入人民币总额或收益
    if currency == "印尼盾" and abs(val_wan) >= 10:
        val_wan = val_wan / 2250.0
        currency = "人民币"
    elif currency == "越南盾" and abs(val_wan) >= 10:
        val_wan = val_wan / 3500.0
        currency = "人民币"

    return (round(val_wan, 4), currency)


def parse_income_wan(
    val_raw: str,
    header_raw: str = "",
    principal_wan: Optional[float] = None,
    table_unit_hint: str = "",
) -> Optional[float]:
    raw_c = clean_text(val_raw)
    if not raw_c:
        return None
    # 拦截“部分赎回，剩余500万元”/“尚未赎回”等把剩余本金写在收益列的描述（如久其软件）
    if any(k in raw_c for k in ("剩余", "尚未赎回", "未赎回", "未到期", "余额", "部分赎回")):
        m_inc_only = re.search(r"(?:实际收益|收益|利息)[：:为]?([+-]?[\d,]+(?:\.\d+)?\s*[万亿千]?元?)", raw_c)
        if m_inc_only:
            val_raw = m_inc_only.group(1)
        else:
            return None

    val_wan, _ = parse_amount_wan(val_raw, header_raw, table_unit_hint)
    if val_wan is None:
        return None
    # 针对很多公告表头漏写“实际收益(元)”导致把 133698.63 元误当万元的纠偏：
    # 现金管理产品年化一般 < 10%，单笔收益不可能超过本金的 30%（且值 > 100）
    # 若单元格、表头或表前已显式注明单位（万/亿/千/元或外币基本单位），则 parse_amount_wan 已按该单位换算，禁止二次缩放
    has_explicit_unit = bool(
        re.search(r"[万亿千]", f"{val_raw or ''}|{header_raw or ''}|{table_unit_hint or ''}")
        or re.search(r"元|港币|英镑|新币|泰铢|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR", f"{val_raw or ''}|{table_unit_hint or ''}", re.I)
        or re.search(
            r"[（(]\s*(?:人民币[：:]?\s*)?(?:元|美元|港元|港币|欧元|日元|英镑|新加坡元|新币|澳元|韩元|泰铢|新台币|台币|印尼盾|越南盾|林吉特|USD|HKD|EUR|JPY|GBP|SGD|AUD|KRW|THB|TWD|IDR|VND|MYR)\s*[）)]|单位[：:]\s*(?:人民币)?元",
            header_raw or "",
            re.I,
        )
    )
    if not has_explicit_unit:
        if principal_wan and principal_wan > 0 and val_wan > principal_wan * 0.25 and val_wan > 50:
            val_wan = round(val_wan / 10000.0, 4)
    elif (
        principal_wan
        and principal_wan > 0
        and val_wan > principal_wan * 0.5
        and val_wan > 100
        and not re.search(r"[万亿]", val_raw or "")
        and (val_wan / 10000.0) <= principal_wan * 0.2
    ):
        # 兼容表头误标“万元”但实际收益单元格填“元”导致收益超过本金50%的情形
        val_wan = round(val_wan / 10000.0, 4)
    return val_wan


def parse_yield_rate(raw: str) -> Tuple[str, Optional[float], Optional[float]]:
    """
    解析预期年化收益率/收益率区间，返回 (display_str, yield_min, yield_max)。
    自动把冗长的“保底+浮动”“固定+n/N”“高/中/低档”条款规整为简洁准确的收益率区间（如 '0.7%-1.75%'），
    并把基准指数/加点公式保留为文本且不误解析权重或点差数值。
    """
    if not raw:
        return ("", None, None)
    text = clean_keep_spaces(raw).replace("％", "%")
    if text in ("-", "--", "/", "无", "不适用", "N/A"):
        return ("", None, None)

    def _fmt_range(lo: float, hi: float) -> str:
        lo_r, hi_r = round(lo, 4), round(hi, 4)
        if abs(lo_r - hi_r) < 1e-6:
            return f"{lo_r:g}%"
        return f"{lo_r:g}%-{hi_r:g}%"

    # 1. 区间累计叠加公式 “年化收益率=0.95%+0.72%*n/N” -> [0.95%, 1.67%]（放在基准权重规则之前！）
    m_accrual = re.search(
        r"(\d+(?:\.\d+)?)\s*%\s*\+\s*(\d+(?:\.\d+)?)\s*%\s*[*×xX]\s*[nN]\s*/\s*[nN]",
        text,
    )
    if m_accrual:
        base_v = float(m_accrual.group(1))
        add_v = float(m_accrual.group(2))
        if 0.0 < base_v <= 12.0 and 0.0 < base_v + add_v <= 12.0:
            ymin = round(base_v, 4)
            ymax = round(base_v + add_v, 4)
            return (_fmt_range(ymin, ymax), ymin, ymax)

    # 2. 复杂基准指数权重 / 利率加减点公式（如“活期基准利率*80%+中债指数*20%”“定存利率+0.05%”“协定存款利率+25BP”“LPR减0.5个百分点”）
    if re.search(
        r"(?:[*×xX]\s*\d+(?:\.\d+)?%|\d+(?:\.\d+)?%\s*[*×xX]|指数(?:收益率|（|\(|代码)|基准利率\s*[*×xX]|"
        r"(?:利率|指数|LPR|SHIBOR|DR007|SOFR|HIBOR|LIBOR)[^%\n]{0,18}(?:(?:\+|加|减|上浮|下浮)|(?<![\d.])[\-－])\s*\d+(?:\.\d+)?\s*(?:BP|bps|个?基点|个?百分点|%))",
        text,
        re.I,
    ):
        return (text, None, None)

    # 3. 浦发利多多等“保底收益率 X%，浮动收益率为 0% 或 Y% 或 Z%”叠加结构 -> 总收益区间 [X, X + max(float)]
    m_base_float = re.search(
        r"(?:保底|固定|最低)(?:年化)?收益率(?:（年化）|\(年化\))?[：:为]?\s*(\d+(?:\.\d+)?)\s*%.*?浮动(?:年化)?收益率(?:（年化）|\(年化\))?[：:为]?\s*([^。；\n]{1,90})",
        text,
    )
    if m_base_float:
        base_v = float(m_base_float.group(1))
        tail = m_base_float.group(2)
        # 截断同句重申的总收益区间及费率子句，避免把总区间上限二次累加到保底收益率上
        tail = re.split(
            r"(?:[，,（(]\s*(?:即|合计|总|综合|综上|共|对应|预计|预期|实际|产品|到期|年化)|(?:管理|托管|销售|服务|手续|超额|业绩报酬)费)",
            tail,
        )[0]
        # 若浮动收益是复杂期权公式（含 Max / 期初价格），仅保留保底起点，避免误算
        if not any(k in tail for k in ("Max", "期初价格", "期末价格", "收盘价格")):
            tail_norm = re.sub(
                r"(?<![\d.%])(\d+(?:\.\d+)?)\s*([-~—–至到/或])\s*(?=\d+(?:\.\d+)?\s*[】\]]?\s*%)",
                r"\1%\2",
                tail,
            )
            flts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", tail_norm) if 0.0 <= float(x) <= 10.0]
            if 0.0 <= base_v <= 12.0 and flts:
                ymin = round(base_v + min(flts), 4)
                ymax = round(base_v + max(flts), 4)
                if 0.0 <= ymax <= 12.0:
                    return (_fmt_range(ymin, ymax), ymin, ymax)

    # 4. 常规收益率解析：先剥离完整日期、汇率/价格阈值条件（如 '*【95%】' '>108%'）、费率及期限数字
    sanitized = re.sub(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", "", text)
    # 剥离被正文粘连的后续条目（如 '1.67%7、产品期限：...'）
    sanitized = re.split(r"\d+[、.]\s*(?:产品期限|投资期限|起息日|到期日)", sanitized)[0]
    # 剥离管理费/托管费/服务费等费率子句，防止把费率误提取为收益率下限
    sanitized = re.sub(
        r"(?:固定|浮动|年)?(?:管理|托管|销售服务|销售|服务|认购|申购|赎回|手续|运作|超额)?费(?:率)?(?:为|约|按|不超过|不高于|[：:])?\s*\d+(?:\.\d+)?\s*%(?:/年|每年)?",
        "",
        sanitized,
    )
    sanitized = re.sub(
        r"(?:扣除|另收|收取)[^，,。；;）)]{0,16}?(?:费(?:率)?|报酬)[^，,。；;）)]{0,8}?\d+(?:\.\d+)?\s*%",
        "",
        sanitized,
    )
    # 剥离条件价格比率（如 '*【95.0000】%'、'>108%'、'100%'、'Max[0%, 18%...'）
    sanitized = re.sub(r"[*×<>≥≤]\s*[【\[]?\s*\d+(?:\.\d+)?\s*[】\]]?\s*%", "", sanitized)
    sanitized = re.sub(r"Max\[[^\]]*\]", "", sanitized, flags=re.I)
    sanitized = re.sub(r"\d+(?:天|个月|年|期|号|点)", "", sanitized)

    # 统一中文“负”和全角负号，并将紧跟在 % 或数字后的区间连字符转为 ~，以区分区间连字符与一元负号
    sanitized = re.sub(r"负\s*(\d+(?:\.\d+)?)", r"-\1", sanitized)
    sanitized = sanitized.replace("－", "-")
    sanitized = re.sub(r"(?<=[%\d])\s*-\s*(?=-?\d)", "~", sanitized)

    # 补全共用百分号区间的左端点（如 '1.05-2.35%' -> '1.05%~2.35%'，'-0.5-1.2%' -> '-0.5%~1.2%'）
    sanitized = re.sub(
        r"(?<![\d.%])(-?\d+(?:\.\d+)?)\s*([~—–至到/或])\s*(?=-?\d+(?:\.\d+)?\s*[】\]]?\s*%)",
        r"\1%\2",
        sanitized,
    )

    pct_nums = re.findall(r"(-?\d+(?:\.\d+)?)\s*[】\]]?\s*%", sanitized)
    if not pct_nums and len(sanitized) <= 20:
        cand = sanitized.strip()
        if re.fullmatch(
            r"(?:约|年化|预期|预计|实际|最高|最低|固定|保底)?\s*-?(?:0|[1-9]\d?)(?:\.\d+)?(?:\s*[~—–至到/或]\s*-?(?:0|[1-9]\d?)(?:\.\d+)?)?",
            cand,
        ):
            pct_nums = re.findall(r"(?<![\d.])(-?(?:0|[1-9]\d?)(?:\.\d+)?)(?![\d.])", cand)

    vals = []
    for x in pct_nums:
        try:
            v = float(x)
            # 现金管理/理财年化收益率合理区间：-12% <= v <= 12%（保留负收益符号及 0% 下限）
            if -12.0 <= v <= 12.0:
                vals.append(v)
        except ValueError:
            pass

    if not vals:
        return (text, None, None)

    ymin = round(min(vals), 4)
    ymax = round(max(vals), 4)

    # 若原文已是简洁区间，或原文过长/混入尾注（冗长分档说明/条款/跨行尾注）但已精准提炼出明确 % 收益区间，则统一显示简洁区间
    if re.fullmatch(r"[\d.\s%\-~—–至到/或负－]+", text) or len(text) > 16 or "万元" in text or "。" in text:
        # 特殊：仅固定部分已知而浮动是期权公式（如 惠城环保 “固定1.2% + Max[...]”）保留简洁提示
        if "浮动收益率" in text and any(k in text for k in ("Max", "期初价格", "收盘价格")):
            pretty = f"固定{ymin:g}%+浮动"
        else:
            pretty = _fmt_range(ymin, ymax)
    else:
        pretty = text

    return (pretty, ymin, ymax)


def parse_single_date(raw: str) -> Tuple[str, str]:
    """
    返回 (display_date, iso_date)
    如果是标准日期，display_date == iso_date == 'YYYY-MM-DD'
    如果是非标准文本（如'随时转让'），display_date = 原文, iso_date = ''
    """
    text = clean_text(raw).replace("【", "").replace("】", "").replace("//", "/")
    if (
        not text
        or text in ("-", "--", "—", "——", "－", "/", "\\", "无", "不适用", "（年月日）", "(年月日)", "年月日")
        or re.fullmatch(r"[\-—–－/\\·.\s]+", text)
        or re.fullmatch(r"注\d*", text)
    ):
        return ("", "")

    # 匹配 YYYY年M月D日 / YYYY-M-D / YYYY.M.D / YYYY/M/D
    m = re.search(r"(20\d{2})[年./\-](\d{1,2})[月./\-](\d{1,2})日?", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            try:
                dt = date(y, mo, d)
                s = dt.strftime("%Y-%m-%d")
                return (s, s)
            except ValueError:
                pass

    # 匹配 8位紧凑数字 YYYYMMDD
    m2 = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", text)
    if m2:
        y, mo, d = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        try:
            dt = date(y, mo, d)
            s = dt.strftime("%Y-%m-%d")
            return (s, s)
        except ValueError:
            pass

    # 匹配 PDF 逆序断行日期片段（如云意电气：'月20日2024年11' -> '2024-11-20'）
    m3 = re.fullmatch(r"月(\d{1,2})日(20\d{2})年(\d{1,2})", text)
    if m3:
        d, y, mo = int(m3.group(1)), int(m3.group(2)), int(m3.group(3))
        try:
            dt = date(y, mo, d)
            s = dt.strftime("%Y-%m-%d")
            return (s, s)
        except ValueError:
            pass

    # 匹配 PDF 窄列切掉首位 '2' 的日期片段（如金道科技：'025年1月7日' -> '2025-01-07'）
    m4 = re.fullmatch(r"0(2\d)[年./\-](\d{1,2})[月./\-](\d{1,2})日?", text)
    if m4:
        y, mo, d = int("20" + m4.group(1)), int(m4.group(2)), int(m4.group(3))
        try:
            dt = date(y, mo, d)
            s = dt.strftime("%Y-%m-%d")
            return (s, s)
        except ValueError:
            pass

    # 匹配 DD/MM/YYYY 或 DD.MM.YYYY 格式（如青岛食品/永顺泰 Excel 导出：'28/11/2024', '11/03/2025'）
    m5 = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](20\d{2})", text)
    if m5:
        p1, p2, y = int(m5.group(1)), int(m5.group(2)), int(m5.group(3))
        for mo, d in ((p2, p1), (p1, p2)):
            if 1 <= mo <= 12 and 1 <= d <= 31:
                try:
                    dt = date(y, mo, d)
                    s = dt.strftime("%Y-%m-%d")
                    return (s, s)
                except ValueError:
                    pass

    # 匹配偶发缺失首个分隔符的日期笔误（如南凌科技：'20263/9' -> '2026-03-09'）
    m6 = re.fullmatch(r"(20\d{2})(\d{1,2})[/.\-](\d{1,2})日?", text)
    if m6:
        y, mo, d = int(m6.group(1)), int(m6.group(2)), int(m6.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            try:
                dt = date(y, mo, d)
                s = dt.strftime("%Y-%m-%d")
                return (s, s)
            except ValueError:
                pass

    return (text, "")


def parse_date_range(raw: str) -> Tuple[str, str, str, str]:
    """
    处理把起息日和到期日合在一列的格式，例如 '2026.08.20-2026.11.20' 或 '2026年8月20日至2026年11月20日'
    返回 (start_disp, end_disp, end_iso, term_raw)
    """
    text = clean_text(raw).replace("【", "").replace("】", "").replace("//", "/")
    if (
        not text
        or text in ("-", "--", "—", "——", "－", "/", "\\", "无", "不适用", "（年月日）", "(年月日)", "年月日")
        or re.fullmatch(r"[\-—–－/\\·.\s]+", text)
        or re.fullmatch(r"注\d*", text)
    ):
        return ("", "", "", "")
    dates = re.findall(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", text)
    if len(dates) < 2:
        dates_8 = re.findall(r"(?<!\d)20\d{6}(?!\d)", text)
        if len(dates_8) >= 2:
            dates = dates_8
    if len(dates) < 2:
        dates_dmy = re.findall(r"(?<!\d)\d{1,2}[/.\-]\d{1,2}[/.\-]20\d{2}(?!\d)", text)
        if len(dates_dmy) >= 2:
            dates = dates_dmy
    if len(dates) >= 2:
        _, s_iso = parse_single_date(dates[0])
        e_disp, e_iso = parse_single_date(dates[-1])
        return (s_iso, e_disp, e_iso, "")
    if len(dates) == 1:
        # 可能是 "至2026年12月31日"（仅终止日）、"预计到期日为2056年6月23日"、"2026年8月20日至11月25日"（省略年份到期日）、"2026-11-20起随时转让" 或 "自2026年7月24日起计188天"
        d_tok = dates[0]
        d_disp, d_iso = parse_single_date(d_tok)
        # 兼容紧邻期限数字粘连在日位后（如联德股份 '2024/5/83年（可转让）' -> '2024-05-08' + '3年（可转让）'）
        if not d_iso and len(d_tok) >= 8 and d_tok[-1].isdigit() and d_tok[-2].isdigit():
            t_disp, t_iso = parse_single_date(d_tok[:-1])
            if t_iso:
                d_tok = d_tok[:-1]
                d_disp, d_iso = t_disp, t_iso
        if not d_iso:
            return ("", "", "", text)
        d_pos = text.find(d_tok)
        prefix = text[:d_pos].strip()
        suffix = text[d_pos + len(d_tok):].strip()
        if (
            re.search(r"(?:截至|截止至?|(?:预计|预期)?(?:到期|终止|赎回)日?[：:为]?|[至到\-~—–])$", prefix)
            or (
                re.match(r"^(?:为止|止|到期|终止)", suffix)
                and not re.search(r"[自起]$", prefix)
                and not suffix.startswith("起")
            )
        ):
            return ("", d_iso, d_iso, "")
        s_iso = d_iso
        rest = re.sub(r"^[自起计至到\-~—–/\\]+", "", text.replace(d_tok, "").strip("-~—–至到起自 /\\"))
        if rest and (
            re.fullmatch(r"[\-—–－/\\·.\s]+", rest)
            or re.fullmatch(r"[\[\(（]?注\d*[\]\)）]?", rest)
        ):
            rest = ""
        if rest:
            m_md = re.fullmatch(r"(\d{1,2})[月./\-](\d{1,2})日?", rest)
            if m_md and s_iso:
                e_mo, e_d = int(m_md.group(1)), int(m_md.group(2))
                if 1 <= e_mo <= 12 and 1 <= e_d <= 31:
                    try:
                        s_dt = datetime.strptime(s_iso, "%Y-%m-%d").date()
                        e_yr = s_dt.year + (1 if (e_mo, e_d) < (s_dt.month, s_dt.day) else 0)
                        e_iso = date(e_yr, e_mo, e_d).strftime("%Y-%m-%d")
                        return (s_iso, e_iso, e_iso, "")
                    except ValueError:
                        pass
            if re.fullmatch(r"\d+(?:个?(?:自然|交易|工作)?)?[天日]|\d+个?[月年]", rest):
                return (s_iso, "", "", rest)
            return (s_iso, rest, "", rest)
        return (s_iso, "", "", "")
    return ("", "", "", text)


_CN_TERM_NUM_MAP = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}


def _cn_to_int(s: str) -> Optional[int]:
    if not s:
        return None
    if s == "十":
        return 10
    if "百" in s:
        parts = s.split("百", 1)
        h = _CN_TERM_NUM_MAP.get(parts[0], 1 if not parts[0] else 0)
        if h <= 0:
            return None
        rem = parts[1].lstrip("零")
        if not rem:
            return h * 100
        sub = _cn_to_int(rem)
        return (h * 100 + sub) if sub is not None else None
    if "十" in s:
        parts = s.split("十", 1)
        tens = 1 if not parts[0] else _CN_TERM_NUM_MAP.get(parts[0], 0)
        if tens <= 0:
            return None
        ones = 0 if not parts[1] else _CN_TERM_NUM_MAP.get(parts[1], -1)
        return (tens * 10 + ones) if ones >= 0 else None
    if len(s) == 1 and s in _CN_TERM_NUM_MAP:
        return _CN_TERM_NUM_MAP[s]
    return None


def _normalize_cn_term(t: str) -> str:
    """将期限里的中文数字规整为阿拉伯数字（如 '一个月' -> '1个月', '三个月' -> '3个月', '半年' -> '6个月', '七天' -> '7天'）"""
    if not t:
        return t
    t = t.replace("半年", "6个月").replace("半个月", "15天")

    def _rep(m: re.Match) -> str:
        val = _cn_to_int(m.group(1))
        if val is None:
            return m.group(0)
        return f"{val}{m.group(2)}"

    return re.sub(
        r"([一二两三四五六七八九十百零]{1,5})((?:个?(?:自然|交易|工作)?)?[天日]|个?月|年)",
        _rep,
        t,
    )


def estimate_end_date(start_iso: str, term_raw: str) -> str:
    """
    若公告只写了起息日 + 期限（如 30天 / 3个月 / 一个月 / 1年 / 持有182个自然日），推算标准到期日 iso 供内部判断到期状态
    """
    if not start_iso or not term_raw:
        return ""
    try:
        dt = datetime.strptime(start_iso, "%Y-%m-%d").date()
    except ValueError:
        return ""

    t = clean_text(term_raw)
    # 剔除日历日期（如 "2026年11月11日-2027年6月21日" 或省略年份的 "11月25日"），严防把 "11日"/"25日" 误匹配成天数或月数！
    t = re.sub(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", "", t)
    t = re.sub(r"20\d{2}年\d{1,2}月?", "", t)
    t = re.sub(r"(?<!\d)\d{1,2}月\d{1,2}日", "", t)
    t = _normalize_cn_term(t)
    total_days = 0
    work_days = 0
    matched = False
    m_yr = re.search(r"(?<!\d)(\d{1,2})\s*年", t)
    if m_yr:
        yrs = int(m_yr.group(1))
        if 1 <= yrs <= 10:
            total_days += yrs * 365
            matched = True
    m_mon = re.search(r"(?<!\d)(\d{1,3})\s*个?月", t)
    if m_mon:
        months = int(m_mon.group(1))
        if 1 <= months <= 120:
            total_days += months * 30
            matched = True
    m_day = re.search(r"(?<!\d)(\d{1,4})\s*(个?(?:自然|交易|工作)?)?[天日]", t)
    if m_day:
        days = int(m_day.group(1))
        day_kind = m_day.group(2) or ""
        if 1 <= days <= 3650:
            if "工作" in day_kind or "交易" in day_kind:
                work_days += days
            else:
                total_days += days
            matched = True
    if matched and 1 <= (total_days + work_days) <= 3650:
        res_dt = dt + timedelta(days=total_days)
        rem = work_days
        while rem > 0:
            res_dt += timedelta(days=1)
            if res_dt.weekday() < 5:
                rem -= 1
        return res_dt.strftime("%Y-%m-%d")
    return ""


def compute_maturity_status(
    record_type: str,
    end_date_disp: str,
    end_date_iso: str,
    term_raw: str = "",
    today: Optional[date] = None,
) -> str:
    if record_type == "到期赎回":
        return "已到期赎回"

    today = today or date.today()
    end_dt: Optional[date] = None
    if end_date_iso:
        try:
            end_dt = datetime.strptime(end_date_iso, "%Y-%m-%d").date()
        except ValueError:
            end_dt = None

    combined = f"{end_date_disp or ''} {term_raw or ''}"
    if _has_flexible_clause(combined):
        end_disp = (end_date_disp or "").strip()
        is_estimated_end = (
            end_disp.startswith("约")
            or ("推算" in end_disp)
            or bool(re.search(r"[（(\s]约(?!定)", end_disp))
        )
        # 仅当合约有确切到期日（非系统「约/推算」估算）且已届满时转为“已到期”
        if end_dt is not None and end_dt <= today and not is_estimated_end:
            return "已到期"
        return "随时可转让/赎回"

    if end_dt is not None:
        return "已到期" if end_dt <= today else "存续中"

    return "未知"


_HOLDING_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HOLDING_FLEX_EXTRA_RE = re.compile(
    r"通知|最短|封闭|最低持有|锁定期|滚动|滚存|随时|开放|活期|无固定|不固定|"
    r"结息周期|不超过|以内|以上|后可|可提前|自由|每日|T\+|t\+"
)


def compute_holding_days(
    start_date: Optional[str],
    end_date: Optional[str],
    end_date_iso: Optional[str],
    term_raw: Optional[str] = "",
) -> Tuple[Optional[int], bool]:
    """
    计算理财产品持有天数，返回 (holding_days, is_approx)：
      1. 起息日与标准到期日均完整且 end_date_iso > start_date 时，按精确日历日差计算；
      2. 缺失任一日期（或日期差 <= 0）时，从原文期限 term_raw 解析明确固定期限（排除通知存款/最短持有/开放式等无固定期限条款）。
    """
    sd = (start_date or "").strip()
    ed = (end_date or "").strip()
    ei = (end_date_iso or "").strip()
    tr = (term_raw or "").strip()

    if _HOLDING_ISO_RE.match(sd) and _HOLDING_ISO_RE.match(ei):
        try:
            d1 = date.fromisoformat(sd)
            d2 = date.fromisoformat(ei)
            diff = (d2 - d1).days
            if diff >= 1:
                is_est = ed.startswith("约") or ("推算" in ed)
                if is_est:
                    tr_norm = _normalize_cn_term(clean_text(tr))
                    has_mon_yr = bool(re.search(r"\d+\s*(?:个?月|年)", tr_norm))
                    return (diff, has_mon_yr)
                return (diff, False)
        except ValueError:
            pass

    if tr:
        tr_stripped = _NEGATED_FLEX_RE.sub("", tr)
        if _has_flexible_clause(tr) or _HOLDING_FLEX_EXTRA_RE.search(tr_stripped):
            return (None, False)
        t = clean_text(tr)
        t = re.sub(r"[\[\(（]注\d*[\]\)）]", "", t)
        t = re.sub(r"20\d{2}[年./\-]\d{1,2}[月./\-]\d{1,2}日?", "", t)
        t = re.sub(r"20\d{2}年\d{1,2}月?", "", t)
        t = re.sub(r"20\d{2}年", "", t)
        t = re.sub(r"(?<!\d)\d{1,2}月\d{1,2}日", "", t)
        t = t.replace("個月", "个月").replace("個", "个")
        t = _normalize_cn_term(t)

        m_d = re.fullmatch(r"(?:约|共|预计|约计)?(\d{1,4})(?:个?(?:自然|交易|工作)?)?[天日Dd]", t)
        if not m_d:
            m_d = re.match(r"^(?:约|共|预计)?(\d{1,4})(?:个?(?:自然|交易|工作)?)?[天日][，,。；;（(]", t)
        if m_d:
            days = int(m_d.group(1))
            if 1 <= days <= 3650:
                return (days, t.startswith(("约", "预计")))

        m_m = re.fullmatch(r"(?:约|共|预计)?(\d{1,3})(?:个?月|M|m)期?", t)
        if m_m:
            mos = int(m_m.group(1))
            if 1 <= mos <= 120:
                return (mos * 30, True)

        m_y = re.fullmatch(r"(?:约|共|预计)?(\d{1,2})年期?", t)
        if m_y:
            yrs = int(m_y.group(1))
            if 1 <= yrs <= 10:
                return (yrs * 365, True)

        m_ym = re.fullmatch(r"(?:约|共|预计)?(\d{1,2})年(\d{1,2})个?月", t)
        if m_ym:
            yrs, mos = int(m_ym.group(1)), int(m_ym.group(2))
            if 1 <= yrs <= 10 and 1 <= mos <= 11:
                return (yrs * 365 + mos * 30, True)

        t_num = t.replace(",", "")
        if re.fullmatch(r"\d{1,4}", t_num):
            days = int(t_num)
            if 1 <= days <= 3650 and not (2020 <= days <= 2035):
                return (days, False)

    return (None, False)


def normalize_fund_source(raw: str, *fallback_hints: str) -> str:
    """
    将所有资金来源写法严格归一化为 5 个标准值：
      - 自有资金（含 闲置自有资金/自有闲置资金/暂时闲置自有资金/自筹资金）
      - 募集资金（含 闲置募集资金/暂时闲置募集资金/可转债募集资金/定增募集资金/IPO募集资金）
      - 超募资金（含 闲置超募资金）
      - 募集与自有混合（同时含募集与自有）
      - 未注明
    """
    for src in (raw or "", *fallback_hints):
        if not src:
            continue
        s = clean_text(src)
        if not s or s in ("-", "--", "—", "——", "/", "无", "不适用", "未注明"):
            continue
        has_raise = any(k in s for k in ("募集", "募资", "超募", "可转债", "定增", "首发", "IPO"))
        has_own = any(k in s for k in ("自有", "自筹"))
        if has_raise and has_own:
            return "募集与自有混合"
        if "超募" in s:
            return "超募资金"
        if has_raise:
            return "募集资金"
        if has_own:
            return "自有资金"
    return "未注明"


_PROD_PUNCT_TRANS = str.maketrans({
    "（": "(", "）": ")", "【": "[", "】": "]", "：": ":", "，": ",",
    "；": ";", "－": "-", "—": "-", "–": "-", "“": "\"", "”": "\"",
    "‘": "'", "’": "'", "　": "",
})
_GENERIC_PROD_NAMES = frozenset({
    "", "未披露", "理财产品", "银行理财", "银行理财产品", "结构性存款", "人民币结构性存款",
    "大额存单", "单位大额存单", "可转让大额存单", "通知存款", "七天通知存款", "7天通知存款",
    "定期存款", "单位定期存款", "协定存款", "收益凭证", "国债逆回购", "货币基金",
    "现金管理产品", "存款", "保本浮动收益", "保本浮动收益型", "保本固定收益", "保本固定收益型",
})
_PROD_CODE_TOKEN_RE = re.compile(
    r"[A-Za-z]{1,8}\d{3,}[A-Za-z0-9\-_]*|\d{5,}|第?[一二三四五六七八九十\d]{1,6}(?:期|号|款)"
)


def normalize_product_key(prod: Optional[str]) -> str:
    s = clean_text(prod or "").translate(_PROD_PUNCT_TRANS)
    return s.lower()


def extract_product_code_tokens(prod: Optional[str]) -> Tuple[str, ...]:
    s = clean_text(prod or "").translate(_PROD_PUNCT_TRANS)
    if not s or s in _GENERIC_PROD_NAMES:
        return ()
    toks = [t.upper() for t in _PROD_CODE_TOKEN_RE.findall(s)]
    # 剔除纯年份或纯常见期限词（如 2025年/2026年 不会匹配，因正则要求 5位+数字或 期/号/款）
    return tuple(toks)


def products_conflict_explicit_codes(prod_a: Optional[str], prod_b: Optional[str]) -> bool:
    """
    判断两个产品名是否明确携带了互不相同的产品编码/期号（如 CSDVY202624049 vs CSDVY202624187、
    910012288 vs 910012289、A55235期 vs A55233期）。
    若任一方为通用产品名/空/无明确编码，或双方编码一致/为截断前缀关系，返回 False（可归并去重）。
    """
    ka = normalize_product_key(prod_a)
    kb = normalize_product_key(prod_b)
    if not ka or not kb or ka == kb:
        return False
    if ka in _GENERIC_PROD_NAMES or kb in _GENERIC_PROD_NAMES:
        return False
    ca = extract_product_code_tokens(prod_a)
    cb = extract_product_code_tokens(prod_b)
    if not ca or not cb:
        return False
    if ca == cb:
        return False
    # 兼容一方因 PDF 截断而只留前半截编码（如 '20261214' vs '20261214001'）
    if len(ca) == len(cb) and all(a == b or a.startswith(b) or b.startswith(a) for a, b in zip(ca, cb)):
        return False
    return True


def make_fingerprint(rec: Dict) -> str:
    """
    稳定去重指纹：同一公告内允许不同行（用序号或关键字段区分），跨公告同笔同类型自动去重
    """
    amt = f"{rec.get('amount_wan'):.2f}" if rec.get("amount_wan") is not None else ""
    parts = [
        str(rec.get("sec_code") or "").strip(),
        str(rec.get("record_type") or "").strip(),
        str(rec.get("institution_main") or rec.get("institution_raw") or "").strip(),
        clean_text(rec.get("product_name") or ""),
        amt,
        str(rec.get("currency") or "").strip() or "人民币",
        str(rec.get("start_date") or "").strip(),
        str(rec.get("end_date") or "").strip(),
        str(rec.get("term_raw") or "").strip(),
        str(rec.get("yield_rate_raw") or "").strip(),
        # 区分同公司同日同产品买多笔（来自不同委托方或同一公告内明确多行由 _dup_seq 区分）
        clean_text(rec.get("entrusting_party") or ""),
        str(rec.get("_dup_seq") or 0),
    ]
    if not (rec.get("start_date") or rec.get("end_date_iso")):
        parts.append(str(rec.get("announcement_id") or "").strip())
    key = "|".join(parts)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()
