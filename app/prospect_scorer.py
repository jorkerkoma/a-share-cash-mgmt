import concurrent.futures
import json
import math
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pymupdf as fitz
import requests

from app.config import BASE_DIR, CNINFO_QUERY_URL, CNINFO_STATIC_BASE, DB_PATH
from app.normalizer import infer_market

BJ_TZ = timezone(timedelta(hours=8))
TUSHARE_URL = "https://api.tushare.pro"
CNINFO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}

BIG6_BANKS = (
    "中国工商银行", "中国农业银行", "中国银行", "中国建设银行", "交通银行", "中国邮政储蓄银行",
)
BIG6_PAT = re.compile(
    r"工商银行|工行|农业银行|农行|中国银行|中行|建设银行|建行|交通银行|交行|邮储银行|邮政储蓄银行"
)
NINE_SHARE_BANKS = (
    "招商银行", "兴业银行", "中信银行", "上海浦东发展银行", "中国民生银行",
    "中国光大银行", "平安银行", "华夏银行", "广发银行",
)
NINE_SHARE_PAT = re.compile(
    r"招商银行|招行|兴业银行|中信银行|浦东发展银行|浦发银行|民生银行|光大银行|平安银行|华夏银行|广发银行"
)
SMALL_BANK_NAMED_PAT = re.compile(
    r"(?:北京|上海|江苏|宁波|南京|杭州|徽商|成都|重庆|长沙|厦门|青岛|苏州|齐鲁|郑州|西安|兰州|贵阳|哈尔滨|"
    r"盛京|吉林|河北|天津|大连|东莞|广州|珠海华润|广东华兴|广东南粤|浙江稠州商业|浙江泰隆商业|浙江民泰商业|"
    r"温州|台州|绍兴|嘉兴|湖州|金华|福建海峡|海峡|泉州|富滇|汉口|湖北|中原|晋商|宁夏|青海|昆仑|乌鲁木齐|"
    r"威海市商业|日照|临商|潍坊|烟台|齐商|莱商|德州|东营|济宁|泰安|枣庄|沧州|廊坊|唐山|承德|张家口|"
    r"保定|邯郸|邢台|秦皇岛|衡水|锦州|葫芦岛|营口|阜新|辽阳|丹东|朝阳|盘锦|鞍山|抚顺|本溪|铁岭|"
    r"龙江|内蒙古|包商|蒙商|鄂尔多斯|九江|赣州|上饶|江西|桂林|柳州|北部湾|广西北部湾|海南|贵州|"
    r"云南红塔|曲靖|四川天府|乐山|绵阳|泸州|宜宾|长城华西|达州|雅安|自贡|攀枝花|遂宁|凉山|长安|"
    r"甘肃|新疆汇和|华融湘江|湖南|三湘|微众|网商|新网|苏商|苏宁|众邦|富民|亿联|华瑞|蓝海|中关村|金城|振兴|客商|裕民|锡商|"
    r"汇丰|渣打|花旗|东亚|星展|大华|恒生|澳新|瑞穗|三菱日联|三井住友|南洋商业|集友|富邦华一|开泰|友利|韩亚|新韩)银行"
)
RURAL_BANK_PAT = re.compile(
    r"[\u4e00-\u9fff]{2,6}(?:农村商业银行|农商银行|农商行|村镇银行|城市商业银行)"
)
_BAD_BANK_FRAG = re.compile(
    r"向|与|在|为|于|拟|关于|申请|公司|年度|本次|开具|确保|多家|各家|具体|相关|上述|及其|下属|代表|发展|利用|不同|其他|任意|合作|人民|商业银行$|农商行$"
)
EXCLUDED_FIN_INDUSTRIES = {"银行", "证券", "保险", "多元金融", "互联网金融"}
BIG4_AUDIT_PAT = re.compile(r"普华永道|德勤|安永|毕马威|PWC|Deloitte|EY|KPMG", re.I)
SOE_HOLDER_PAT = re.compile(
    r"国有资产|国资委|财政厅|财政局|人民政府|中央汇金|中国证券金融|社保基金|"
    r"国有资本|国投|产投|城投|建投|发展控股|投资控股集团|国有企业|中央企业|省属|市属"
)
MFG_CONSTR_INDUSTRY_PAT = re.compile(
    r"建筑|工程|装修|园林|房产|地产|钢铁|煤炭|化工|机械|设备|汽车|零部件|元器件|电气|光伏|电池|"
    r"制造|建材|水泥|塑料|橡胶|纺织|服饰|造纸|金属|有色|矿|玻璃|陶瓷|家居|农林|养殖|饲料"
)
PREPAID_HIGH_MARGIN_PAT = re.compile(
    r"软件|互联网|游戏|通信|传媒|出版|广告|医药|医疗|生物|白酒|食品|饮料|餐饮|旅游|酒店|教育|零售|商业|电商"
)


def _load_tushare_token() -> str:
    tok = (os.environ.get("TUSHARE_TOKEN") or "").strip()
    if tok:
        return tok
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        for ln in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            ln = ln.strip()
            if ln.startswith("TUSHARE_TOKEN="):
                val = ln.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    return val
    raise RuntimeError("Missing TUSHARE_TOKEN in environment or .env")


def _safe_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (ValueError, TypeError):
        return None


def _to_yi(v: Any) -> Optional[float]:
    f = _safe_float(v)
    return round(f / 1e8, 4) if f is not None else None


def _nz(v: Optional[float]) -> float:
    return v if v is not None else 0.0


def _round_opt(v: Optional[float], nd: int = 2) -> Optional[float]:
    return round(v, nd) if v is not None else None


class TushareClient:
    def __init__(self, token: str):
        self.token = token
        self.sess = requests.Session()
        self.sess.trust_env = False

    def call(self, api_name: str, params: Optional[Dict[str, Any]] = None, fields: str = "", retries: int = 3) -> List[Dict[str, Any]]:
        payload = {
            "api_name": api_name,
            "token": self.token,
            "params": params or {},
            "fields": fields,
        }
        last_err = None
        for attempt in range(retries):
            try:
                resp = self.sess.post(TUSHARE_URL, json=payload, timeout=35)
                resp.raise_for_status()
                j = resp.json()
                code = j.get("code")
                if code != 0:
                    msg = str(j.get("msg") or "")
                    if "每分钟最多访问" in msg or "频繁" in msg:
                        time.sleep(2.5 * (attempt + 1))
                        continue
                    raise RuntimeError(f"Tushare {api_name} error code={code}: {msg}")
                data = j.get("data") or {}
                flds = data.get("fields") or []
                items = data.get("items") or []
                return [dict(zip(flds, row)) for row in items]
            except Exception as e:
                last_err = e
                time.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"Tushare {api_name} failed: {last_err}")

    def call_paginated(
        self,
        api_name: str,
        params: Optional[Dict[str, Any]] = None,
        fields: str = "",
        page_size: int = 5000,
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        offset = 0
        base = dict(params or {})
        while True:
            p = dict(base, limit=page_size, offset=offset)
            chunk = self.call(api_name, p, fields)
            if not chunk:
                break
            out.extend(chunk)
            if len(chunk) < page_size:
                break
            offset += page_size
            time.sleep(0.12)
        return out


def _dedup_by_ts_code(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Prefer latest update_flag='1' and latest f_ann_date/ann_date per ts_code."""
    best: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        tc = r.get("ts_code")
        if not tc:
            continue
        prev = best.get(tc)
        if prev is None:
            best[tc] = r
            continue
        k_new = (str(r.get("update_flag") or "0"), str(r.get("f_ann_date") or r.get("ann_date") or ""))
        k_old = (str(prev.get("update_flag") or "0"), str(prev.get("f_ann_date") or prev.get("ann_date") or ""))
        if k_new >= k_old:
            best[tc] = r
    return best


def _choose_latest_periods(today: date) -> Dict[str, str]:
    """
    Determine latest completed financial reporting periods based on current date.
    On 2026-12-21: Q3=20260930, H1=20260630, Q1=20260331, FY1=20251231, Q3_PREV=20250930, FY2=20241231.
    """
    y, m = today.year, today.month
    if m >= 11:
        return {
            "latest_q": f"{y}0930",
            "latest_q_label": f"{y}Q3",
            "q_prev_yr": f"{y - 1}0930",
            "h1": f"{y}0630",
            "q1": f"{y}0331",
            "fy1": f"{y - 1}1231",
            "fy2": f"{y - 2}1231",
            "q4_list": [f"{y - 1}1231", f"{y}0331", f"{y}0630", f"{y}0930"],
            "q_months": 9,
        }
    if m >= 9:
        return {
            "latest_q": f"{y}0630",
            "latest_q_label": f"{y}H1",
            "q_prev_yr": f"{y - 1}0630",
            "h1": f"{y}0630",
            "q1": f"{y}0331",
            "fy1": f"{y - 1}1231",
            "fy2": f"{y - 2}1231",
            "q4_list": [f"{y - 1}0930", f"{y - 1}1231", f"{y}0331", f"{y}0630"],
            "q_months": 6,
        }
    if m >= 5:
        return {
            "latest_q": f"{y}0331",
            "latest_q_label": f"{y}Q1",
            "q_prev_yr": f"{y - 1}0331",
            "h1": f"{y - 1}0630",
            "q1": f"{y}0331",
            "fy1": f"{y - 1}1231",
            "fy2": f"{y - 2}1231",
            "q4_list": [f"{y - 1}0630", f"{y - 1}0930", f"{y - 1}1231", f"{y}0331"],
            "q_months": 3,
        }
    return {
        "latest_q": f"{y - 1}0930",
        "latest_q_label": f"{y - 1}Q3",
        "q_prev_yr": f"{y - 2}0930",
        "h1": f"{y - 1}0630",
        "q1": f"{y - 1}0331",
        "fy1": f"{y - 2}1231",
        "fy2": f"{y - 3}1231",
        "q4_list": [f"{y - 2}1231", f"{y - 1}0331", f"{y - 1}0630", f"{y - 1}0930"],
        "q_months": 9,
    }


def _classify_ent_category(act_ent_type: str, act_name: str) -> str:
    et = (act_ent_type or "").strip()
    an = (act_name or "").strip()
    if et == "中央国企" or any(k in an for k in ("国务院国资委", "国务院国有资产", "财政部", "中央汇金")):
        return "中央国企"
    if et == "地方国企" or any(k in an for k in ("国资委", "国有资产监督", "人民政府", "财政厅", "财政局")):
        return "地方国企"
    if et in ("自然人", "民营企业"):
        return "民营企业"
    if et in ("外资企业", "集体企业", "校办企业", "工会性质"):
        return et
    if et == "无" or not et:
        return "无实控人"
    return et


def _normalize_province(raw_prov: str, area: str = "") -> str:
    p = (raw_prov or area or "").strip()
    if not p:
        return ""
    for suf in ("省", "市", "维吾尔自治区", "回族自治区", "壮族自治区", "自治区"):
        if p.endswith(suf) and len(p) > len(suf):
            p = p[: -len(suf)]
            break
    if p in ("北京", "上海", "天津", "重庆"):
        return p + "市"
    return p


def _ensure_prospect_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prospect_scores (
            sec_code TEXT PRIMARY KEY,
            ts_code TEXT,
            sec_name TEXT,
            company_name TEXT,
            market TEXT,
            province TEXT,
            city TEXT,
            industry TEXT,
            list_date TEXT,
            act_name TEXT,
            act_ent_type TEXT,
            ent_category TEXT,
            soe_minor_pct REAL,
            fin_period TEXT,
            parent_period TEXT,
            latest_cash_yi REAL,
            trough_cash_yi REAL,
            restricted_proxy_yi REAL,
            hidden_cd_yi REAL,
            q4_spike_ratio REAL,
            short_debt_yi REAL,
            total_interest_debt_yi REAL,
            cash_short_debt_ratio REAL,
            non_interest_liab_pct REAL,
            parent_cash_yi REAL,
            parent_cash_pct REAL,
            parent_net_cash_yi REAL,
            ocf_2yr_pos INTEGER,
            ocf_latest_yi REAL,
            ocf_to_profit REAL,
            fcf_latest_yi REAL,
            cip_ratio_pct REAL,
            ccc_days REAL,
            dpo_days REAL,
            dpo_yoy_chg REAL,
            ccc_type TEXT,
            bill_payable_cash_ratio REAL,
            receiv_financing_yi REAL,
            implied_yield_pct REAL,
            pure_int_net_yi REAL,
            debt_cost_pct REAL,
            dedt_profit_yi REAL,
            net_margin_pct REAL,
            income_elasticity_pct REAL,
            fin_profit_share_pct REAL,
            eff_tax_rate_pct REAL,
            has_loss_carryforward INTEGER,
            pledge_ratio_pct REAL,
            has_buyback INTEGER,
            audit_agency TEXT,
            audit_result TEXT,
            is_big4 INTEGER,
            audit_nonstd INTEGER,
            credit_status TEXT,
            credit_banks TEXT,
            credit_ann_url TEXT,
            guarantee_risk TEXT,
            guarantee_note TEXT,
            refinancing_flag INTEGER,
            has_own_fund INTEGER,
            only_raise_fund INTEGER,
            own_deal_count INTEGER,
            own_median_amt_wan REAL,
            own_bank_count INTEGER,
            own_inst_tiers TEXT,
            own_top_insts TEXT,
            own_recent_yield_pct REAL,
            own_yield_gap_bp INTEGER,
            own_pref_days INTEGER,
            expiring_30d_cnt INTEGER,
            expiring_30d_wan REAL,
            expiring_60d_cnt INTEGER,
            expiring_60d_wan REAL,
            next_expiry_date TEXT,
            behavior_tag TEXT,
            total_score INTEGER,
            grade TEXT,
            s_cash INTEGER,
            s_flow INTEGER,
            s_behavior INTEGER,
            s_yield INTEGER,
            s_gov INTEGER,
            s_window INTEGER,
            red_flags TEXT,
            soft_notes TEXT,
            pitch_points TEXT,
            detail_json TEXT,
            updated_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_grade ON prospect_scores(grade, total_score DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_prov ON prospect_scores(province, city)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_ent ON prospect_scores(ent_category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_exp60 ON prospect_scores(expiring_60d_cnt)")


def _compute_behavioral_aggregates(conn: sqlite3.Connection, today_str: str) -> Dict[str, Dict[str, Any]]:
    """Aggregate real cash-management behavioral features per sec_code from local records table."""
    today_dt = date.fromisoformat(today_str)
    plus30 = (today_dt + timedelta(days=30)).isoformat()
    plus60 = (today_dt + timedelta(days=60)).isoformat()
    six_m_ago = (today_dt - timedelta(days=185)).isoformat()

    rows = conn.execute(
        """
        SELECT sec_code, company_name, sec_name, province, city,
               announce_date, record_type, maturity_status,
               institution_type, institution_main, risk_level,
               amount_wan, currency, COALESCE(yield_max, yield_min) AS yld,
               end_date_iso, holding_days, fund_source
        FROM records
        WHERE sec_code IS NOT NULL AND sec_code != ''
        """
    ).fetchall()

    by_code: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        by_code[r["sec_code"]].append(r)

    agg: Dict[str, Dict[str, Any]] = {}
    for sc, recs in by_code.items():
        own_recs = [r for r in recs if "自有" in (r["fund_source"] or "")]
        raise_recs = [r for r in recs if "募集" in (r["fund_source"] or "") or "超募" in (r["fund_source"] or "")]
        has_own = 1 if own_recs else 0
        only_raise = 1 if (raise_recs and not own_recs) else 0

        # Active own-fund expiries
        exp30_cnt = 0
        exp30_wan = 0.0
        exp60_cnt = 0
        exp60_wan = 0.0
        next_exp = ""
        for r in own_recs:
            eiso = (r["end_date_iso"] or "").strip()
            if r["record_type"] == "本次新购" and r["maturity_status"] == "存续中" and eiso >= today_str:
                is_rmb = (r["currency"] in (None, "", "人民币"))
                amt = float(r["amount_wan"] or 0.0) if is_rmb else 0.0
                if eiso <= plus60:
                    exp60_cnt += 1
                    exp60_wan += amt
                    if not next_exp or eiso < next_exp:
                        next_exp = eiso
                if eiso <= plus30:
                    exp30_cnt += 1
                    exp30_wan += amt

        # Tiers, yields, holding days, amounts on own_recs
        tiers = set()
        small_bank_names = set()
        broker_names = set()
        nine_names = set()
        big6_names = set()
        wsub_names = set()
        inst_counter = Counter()
        bank_set = set()
        amts = []
        hdays = []
        recent_r1_ylds = []
        recent_all_ylds = []
        all_own_ylds = []
        tier_lt24 = set()

        for r in own_recs:
            itype = (r["institution_type"] or "").strip()
            imain = (r["institution_main"] or "").strip()
            yld = _safe_float(r["yld"])
            is_recent = (r["announce_date"] or "") >= six_m_ago
            if r["amount_wan"] is not None and (r["currency"] in (None, "", "人民币")):
                amts.append(float(r["amount_wan"]))
            if r["holding_days"] is not None and 1 <= int(r["holding_days"]) <= 1500:
                hdays.append(int(r["holding_days"]))
            if yld is not None and 0.0 < yld <= 10.0:
                all_own_ylds.append(yld)
                if is_recent:
                    recent_all_ylds.append(yld)
                    if r["risk_level"] == "R1(低风险)":
                        recent_r1_ylds.append(yld)

            if imain and imain != "未披露":
                inst_counter[imain] += 1
                if itype == "银行":
                    bank_set.add(imain)
                    if imain in BIG6_BANKS:
                        tiers.add("六大行")
                        big6_names.add(imain)
                        if yld is not None and yld < 2.4:
                            tier_lt24.add("六大行")
                    elif imain in NINE_SHARE_BANKS:
                        tiers.add("九大股份行")
                        nine_names.add(imain)
                        if yld is not None and yld < 2.4:
                            tier_lt24.add("九大股份行")
                    else:
                        tiers.add("小银行")
                        small_bank_names.add(imain)
                        if yld is not None and yld < 2.4:
                            tier_lt24.add("小银行")
                elif itype == "券商":
                    tiers.add("券商")
                    broker_names.add(imain)
                    if yld is not None and yld < 2.4:
                        tier_lt24.add("券商")
                elif itype == "银行理财子":
                    tiers.add("理财子")
                    wsub_names.add(imain)
                    if yld is not None and yld < 2.4:
                        tier_lt24.add("理财子")
                elif itype in ("信托", "基金/资管"):
                    tiers.add("信托/资管")

        amts.sort()
        hdays.sort()
        med_amt = round(amts[len(amts) // 2], 1) if amts else None
        pref_days = hdays[len(hdays) // 2] if hdays else None
        use_ylds = recent_r1_ylds or recent_all_ylds or all_own_ylds
        use_ylds.sort()
        rec_yld = round(use_ylds[len(use_ylds) // 2], 2) if use_ylds else None
        gap_bp = int(round((2.4 - rec_yld) * 100)) if rec_yld is not None else None

        # Check concentration (top 1 bank share)
        top_insts = [k for k, _ in inst_counter.most_common(4)]
        top_share = (inst_counter.most_common(1)[0][1] / sum(inst_counter.values())) if inst_counter else 1.0

        tier_order = ["券商", "小银行", "理财子", "九大股份行", "六大行", "信托/资管"]
        tiers_str = ",".join([t for t in tier_order if t in tiers])

        # Also keep first non-empty company/region info as fallback
        comp_name = next((r["company_name"] for r in recs if r["company_name"]), "")
        prov = next((r["province"] for r in recs if r["province"] and r["province"] != "未知"), "")
        city = next((r["city"] for r in recs if r["city"] and r["city"] != "其他/未注明"), "")

        agg[sc] = {
            "has_own_fund": has_own,
            "only_raise_fund": only_raise,
            "own_deal_count": len(own_recs),
            "own_median_amt_wan": med_amt,
            "own_bank_count": len(bank_set | broker_names | wsub_names),
            "own_inst_tiers": tiers_str,
            "own_top_insts": "、".join(top_insts[:3]),
            "own_recent_yield_pct": rec_yld,
            "own_yield_gap_bp": gap_bp,
            "own_pref_days": pref_days,
            "expiring_30d_cnt": exp30_cnt,
            "expiring_30d_wan": round(exp30_wan, 2),
            "expiring_60d_cnt": exp60_cnt,
            "expiring_60d_wan": round(exp60_wan, 2),
            "next_expiry_date": next_exp,
            "_tiers_set": tiers,
            "_tier_lt24": tier_lt24,
            "_small_bank_cnt": len(small_bank_names),
            "_top_share": top_share,
            "_comp_name": comp_name,
            "_prov": prov,
            "_city": city,
        }
    return agg


def score_single_prospect(rec: Dict[str, Any], today: date) -> Dict[str, Any]:
    """
    Deterministic v2.0 6-dimension scoring model (0-100) + red-flag detection + tailored pitch generator.
    Strictly implements ALL 4 anti-misclassification refinements:
      1) Cleaned implied deposit yield (<0.3% only flagged after stripping restricted/new-IPO cash + joint invest_income + Q4 spike)
      2) CCC <= 0 split into 真强势负CCC (prepaid/high-margin) vs 拖欠型假负CCC (DPO spike + margin drop)
      3) Parent cash paired with parent short debt + parent guarantee check
      4) Small-bank downshift cross-checked against Big6/Nine-share credit lines (真逐利 vs 信用恶化被迫下沉)
    """
    red_flags: List[str] = []
    soft_notes: List[str] = []
    pitches: List[str] = []

    sec_name = rec.get("sec_name") or ""
    industry = rec.get("industry") or ""
    ent_cat = rec.get("ent_category") or "无实控人"
    list_date = (rec.get("list_date") or "").strip()
    soe_minor = _safe_float(rec.get("soe_minor_pct")) or 0.0

    trough_cash = _safe_float(rec.get("trough_cash_yi"))
    latest_cash = _safe_float(rec.get("latest_cash_yi"))
    hidden_cd = _safe_float(rec.get("hidden_cd_yi")) or 0.0
    restricted_proxy = _safe_float(rec.get("restricted_proxy_yi")) or 0.0
    q4_spike = _safe_float(rec.get("q4_spike_ratio"))
    short_debt = _safe_float(rec.get("short_debt_yi")) or 0.0
    tot_int_debt = _safe_float(rec.get("total_interest_debt_yi")) or 0.0
    cs_ratio = _safe_float(rec.get("cash_short_debt_ratio"))
    non_int_pct = _safe_float(rec.get("non_interest_liab_pct"))

    parent_cash = _safe_float(rec.get("parent_cash_yi"))
    parent_pct = _safe_float(rec.get("parent_cash_pct"))
    parent_net = _safe_float(rec.get("parent_net_cash_yi"))

    ocf_2yr = int(rec.get("ocf_2yr_pos") or 0)
    ocf_latest = _safe_float(rec.get("ocf_latest_yi"))
    ocf_to_prof = _safe_float(rec.get("ocf_to_profit"))
    fcf_latest = _safe_float(rec.get("fcf_latest_yi"))
    cip_ratio = _safe_float(rec.get("cip_ratio_pct"))

    ccc_days = _safe_float(rec.get("ccc_days"))
    dpo_yoy = _safe_float(rec.get("dpo_yoy_chg"))
    ccc_type = rec.get("ccc_type") or "正常"
    bp_cash_ratio = _safe_float(rec.get("bill_payable_cash_ratio"))
    receiv_fin = _safe_float(rec.get("receiv_financing_yi")) or 0.0

    imp_yld = _safe_float(rec.get("implied_yield_pct"))
    pure_int = _safe_float(rec.get("pure_int_net_yi"))
    debt_cost = _safe_float(rec.get("debt_cost_pct"))
    dedt_prof = _safe_float(rec.get("dedt_profit_yi"))
    net_margin = _safe_float(rec.get("net_margin_pct"))
    elasticity = _safe_float(rec.get("income_elasticity_pct"))
    fin_share = _safe_float(rec.get("fin_profit_share_pct"))
    eff_tax = _safe_float(rec.get("eff_tax_rate_pct"))
    has_loss_cf = int(rec.get("has_loss_carryforward") or 0)

    pledge_pct = _safe_float(rec.get("pledge_ratio_pct")) or 0.0
    has_buyback = int(rec.get("has_buyback") or 0)
    is_big4 = int(rec.get("is_big4") or 0)
    audit_nonstd = int(rec.get("audit_nonstd") or 0)
    credit_status = rec.get("credit_status") or "未核验"
    guarantee_risk = rec.get("guarantee_risk") or "未核验"
    refin_flag = int(rec.get("refinancing_flag") or 0)

    has_own = int(rec.get("has_own_fund") or 0)
    only_raise = int(rec.get("only_raise_fund") or 0)
    own_med_amt = _safe_float(rec.get("own_median_amt_wan"))
    own_bank_cnt = int(rec.get("own_bank_count") or 0)
    own_tiers_str = rec.get("own_inst_tiers") or ""
    own_tiers = set(t for t in own_tiers_str.split(",") if t)
    own_yld = _safe_float(rec.get("own_recent_yield_pct"))
    own_gap_bp = rec.get("own_yield_gap_bp")
    own_pref_days = rec.get("own_pref_days")
    exp30_cnt = int(rec.get("expiring_30d_cnt") or 0)
    exp30_wan = _safe_float(rec.get("expiring_30d_wan")) or 0.0
    exp60_cnt = int(rec.get("expiring_60d_cnt") or 0)
    exp60_wan = _safe_float(rec.get("expiring_60d_wan")) or 0.0
    next_exp = rec.get("next_expiry_date") or ""

    # Determine IPO age
    ipo_days = 9999
    if len(list_date) == 8 and list_date.isdigit():
        try:
            ipo_days = (today - date(int(list_date[:4]), int(list_date[4:6]), int(list_date[6:8]))).days
        except ValueError:
            pass

    # ==================== RED FLAGS (一票否决 / 强警惕) ====================
    if "ST" in sec_name.upper() or "退" in sec_name:
        red_flags.append("ST/退市风险")
    if ent_cat == "中央国企":
        red_flags.append("央企(四大行白名单锁死)")
    if ipo_days < 365:
        red_flags.append("次新股(<1年募集专户为主)")
    if short_debt >= 0.1 and cs_ratio is not None and cs_ratio < 1.0:
        red_flags.append(f"现金短债比<1({cs_ratio:.2f})")
    if debt_cost is not None and debt_cost > 4.5 and tot_int_debt >= 0.5:
        red_flags.append(f"高息融资成本({debt_cost:.1f}%)")
    if audit_nonstd:
        red_flags.append("非标审计意见")
    if pledge_pct >= 50.0:
        red_flags.append(f"大股东高质押({pledge_pct:.0f}%)")
    if ccc_type == "疑似拖欠负CCC":
        red_flags.append("疑似拖欠供应商型负CCC")
    # Refinement 1: Fake cash ONLY after cleaning restricted proxy + non-new-IPO + Q4 spike!
    if (
        imp_yld is not None
        and imp_yld < 0.3
        and ipo_days >= 450
        and q4_spike is not None
        and q4_spike >= 1.75
        and not has_own
    ):
        red_flags.append(f"疑似期末过桥(清洗后利率{imp_yld:.2f}%且Q4突增{q4_spike:.1f}x)")

    # Refinement 4: Small-bank forced downshift check!
    only_small_bank_own = bool(has_own and own_tiers == {"小银行"})
    small_bank_forced = False
    if only_small_bank_own and tot_int_debt >= 0.5:
        if credit_status == "仅小银行授信(需核实)" or (credit_status != "有大行/股份行授信" and pledge_pct >= 25.0):
            small_bank_forced = True
            red_flags.append("仅小银行往来且缺大行授信(防信用下沉)")

    # Soft compliance / operational notes
    if is_big4:
        soft_notes.append("四大审计(贴息入账需提前确认)")
    if ent_cat == "民营企业" and soe_minor >= 20.0:
        soft_notes.append(f"国资参股{soe_minor:.0f}%(核实内审弹性)")
    if refin_flag:
        soft_notes.append("近期再融资申报期(防核查敏感)")
    if guarantee_risk == "母公司高担保关注":
        soft_notes.append(rec.get("guarantee_note") or "母公司对外担保偏高")
    if has_buyback:
        soft_notes.append("近半年有股份回购计划")
    if only_raise:
        soft_notes.append("历史公告仅见募集资金(需核实自有额度)")
    if bp_cash_ratio is not None and bp_cash_ratio >= 0.85:
        soft_notes.append(f"应付票据/货币资金={bp_cash_ratio:.2f}(警惕开票保证金)")
    if ipo_days < 730 and ipo_days >= 365 and imp_yld is not None and imp_yld < 0.45:
        soft_notes.append("上市不足2年(低隐含利率可能受募集到账时点影响)")

    # ==================== DIM 1: 真闲钱底仓 (满分 25) ====================
    s_cash = 0
    eff_cash = trough_cash if trough_cash is not None else (latest_cash or 0.0)
    # Include modest credit for hidden CDs in other current / maturing non-current assets
    eff_cash_plus = eff_cash + min(hidden_cd, eff_cash * 0.6 + 1.0)
    if eff_cash >= 5.0:
        s_cash += 12
    elif eff_cash >= 2.0:
        s_cash += 10
    elif eff_cash >= 1.0:
        s_cash += 8
    elif eff_cash >= 0.5:
        s_cash += 5
    elif eff_cash_plus >= 0.5:
        s_cash += 4
    elif eff_cash >= 0.3:
        s_cash += 2

    # Parent-only free cash (Refinement 3: check net cash AND guarantee risk!)
    if parent_net is not None:
        if parent_net >= 0.5 and (parent_pct is None or parent_pct >= 30.0):
            s_cash += 5 if guarantee_risk != "母公司高担保关注" else 2
        elif parent_net >= 0.2:
            s_cash += 3 if guarantee_risk != "母公司高担保关注" else 1
        elif parent_net < 0:
            s_cash += 0
            if parent_cash is not None and parent_cash >= 0.5:
                soft_notes.append("母公司虽有现金但单体短债压顶")

    # Cash / Short Debt ratio & Non-interest operating liabilities
    if short_debt < 0.05 or (cs_ratio is not None and cs_ratio >= 3.0):
        s_cash += 5
    elif cs_ratio is not None and cs_ratio >= 2.0:
        s_cash += 4
    elif cs_ratio is not None and cs_ratio >= 1.5:
        s_cash += 2
    elif cs_ratio is not None and cs_ratio >= 1.0:
        s_cash += 1

    # High non-interest liabilities (when NOT abusive supplier-delay)
    if non_int_pct is not None and non_int_pct >= 55.0 and ccc_type != "疑似拖欠负CCC" and tot_int_debt < max(0.5, eff_cash * 0.5):
        s_cash += 3
    elif non_int_pct is not None and non_int_pct >= 40.0 and ccc_type != "疑似拖欠负CCC":
        s_cash += 1
    s_cash = min(25, s_cash)

    # ==================== DIM 2: 造血能力与现金安全 (满分 15) ====================
    s_flow = 0
    if ocf_2yr and (ocf_to_prof is None or ocf_to_prof >= 0.7):
        s_flow += 6
    elif ocf_2yr:
        s_flow += 5
    elif ocf_latest is not None and ocf_latest > 0:
        s_flow += 3

    if fcf_latest is not None and fcf_latest > 0:
        if cip_ratio is None or cip_ratio < 30.0:
            s_flow += 5
        else:
            s_flow += 3
    elif cip_ratio is not None and cip_ratio < 15.0 and ocf_latest is not None and ocf_latest > 0:
        s_flow += 2

    if ccc_type == "真强势负CCC":
        s_flow += 4
    elif ccc_type == "正常":
        if (bp_cash_ratio is None or bp_cash_ratio < 0.35) and (receiv_fin >= 0.3 or (ccc_days is not None and ccc_days < 90)):
            s_flow += 3
        elif bp_cash_ratio is None or bp_cash_ratio < 0.5:
            s_flow += 2
    elif ccc_type == "偏长":
        s_flow += 1
    s_flow = min(15, s_flow)

    # ==================== DIM 3: 机构逐利与理财行为 (满分 25) ====================
    s_behavior = 0
    behavior_tag = "常规观察"
    has_downshift_tier = bool(own_tiers & {"券商", "小银行", "理财子"})
    has_credit_verified = (
        credit_status in ("有大行/股份行授信", "零有息负债")
        or tot_int_debt < 0.2
        or bool(own_tiers & {"九大股份行", "六大行"})
    )

    if has_own:
        if has_downshift_tier and not small_bank_forced:
            if (own_yld is None or own_yld < 2.45) and has_credit_verified:
                s_behavior += 14
                behavior_tag = "🎯 逐利下沉(小行/券商/理财子)"
            elif own_yld is None or own_yld < 2.45:
                s_behavior += 11
                behavior_tag = "🎯 逐利下沉(待核大行授信)"
            else:
                s_behavior += 8
                behavior_tag = "高收益偏好(切保本底仓)"
        elif "九大股份行" in own_tiers:
            if own_yld is None or own_yld < 2.1:
                s_behavior += 12
                behavior_tag = "九大股份行低息(现成户)"
            else:
                s_behavior += 9
                behavior_tag = "九大股份行活跃"
        elif "六大行" in own_tiers:
            s_behavior += 9
            behavior_tag = "六大行低息(核实股份行准入)"
        else:
            s_behavior += 7
            behavior_tag = "自有资金理财活跃"

        # Tenor match (60-365 days)
        if own_pref_days is not None and 60 <= own_pref_days <= 370:
            s_behavior += 4
        elif own_pref_days is not None and 25 <= own_pref_days <= 550:
            s_behavior += 2

        # Deal size threshold
        if own_med_amt is not None and own_med_amt >= 2000:
            s_behavior += 4
        elif own_med_amt is not None and own_med_amt >= 1000:
            s_behavior += 3
        elif own_med_amt is not None and own_med_amt >= 500:
            s_behavior += 1

        # Multi-bank shopping habit
        if own_bank_cnt >= 3:
            s_behavior += 3
        elif own_bank_cnt == 2:
            s_behavior += 2
    else:
        # Undeveloped cash-cow without own-fund wealth announcements!
        if eff_cash >= 1.0 and imp_yld is not None and 0.45 <= imp_yld <= 1.65:
            s_behavior += 14 if eff_cash >= 2.0 else 11
            behavior_tag = "💎 未开发低息现金奶牛"
        elif eff_cash >= 0.5 and imp_yld is not None and 0.45 <= imp_yld <= 1.85:
            s_behavior += 8
            behavior_tag = "💎 未开发现金潜力股"
        elif only_raise:
            s_behavior += 4
            behavior_tag = "仅披露募集理财"
        elif eff_cash >= 1.0:
            s_behavior += 6
            behavior_tag = "高现金未公告理财"
        else:
            behavior_tag = "暂未见理财需求"
    s_behavior = min(25, s_behavior)

    # ==================== DIM 4: 收益痛点与利润表杠杆 (满分 15) ====================
    s_yield = 0
    if has_own and own_yld is not None:
        if own_yld < 1.8:
            s_yield += 6
        elif own_yld < 2.2:
            s_yield += 5
        elif own_yld < 2.4:
            s_yield += 3
    elif imp_yld is not None:
        if 0.45 <= imp_yld <= 1.5:
            s_yield += 6
        elif 1.5 < imp_yld <= 1.9:
            s_yield += 4
        elif 0.3 <= imp_yld < 0.45:
            s_yield += 3

    # Elasticity: (trough_cash * 0.8%) / |dedt_profit|
    if elasticity is not None:
        if 5.0 <= elasticity <= 80.0:
            s_yield += 5
        elif 2.5 <= elasticity < 5.0:
            s_yield += 4
        elif elasticity > 80.0 and (dedt_prof is not None and dedt_prof > 0):
            s_yield += 5
        elif 1.0 <= elasticity < 2.5:
            s_yield += 2
    elif net_margin is not None and 0 < net_margin <= 6.0 and eff_cash >= 0.5:
        s_yield += 3

    # Financial income KPI share / net interest earner / low-rate funding arbitrage
    fin_bonus = 0
    if fin_share is not None and fin_share >= 10.0:
        fin_bonus += 4
    elif fin_share is not None and fin_share >= 5.0:
        fin_bonus += 2
    if pure_int is not None and pure_int > 0.05:
        fin_bonus += 2
    if debt_cost is not None and 0.1 < debt_cost <= 2.2 and tot_int_debt >= 0.3:
        fin_bonus += 2
    s_yield += min(4, fin_bonus)
    s_yield = min(15, s_yield)

    # ==================== DIM 5: 企业属性与贴息落地弹性 (满分 12) ====================
    s_gov = 0
    if ent_cat == "民营企业":
        s_gov += 6 if soe_minor < 20.0 else 4
    elif ent_cat in ("无实控人", "外资企业", "集体企业"):
        s_gov += 4
    elif ent_cat == "地方国企":
        s_gov += 2
    else:
        s_gov += 0

    if not audit_nonstd:
        s_gov += 1 if is_big4 else 3
    if (eff_tax is not None and 0.0 <= eff_tax <= 16.5) or has_loss_cf:
        s_gov += 3
    elif eff_tax is not None and eff_tax <= 21.0:
        s_gov += 2
    else:
        s_gov += 1
    s_gov = min(12, s_gov)

    # ==================== DIM 6: 近期拓客窗口加分 (满分 8) ====================
    s_window = 0
    if exp30_cnt > 0:
        s_window += 6 if exp30_wan >= 3000 else 5
    elif exp60_cnt > 0:
        s_window += 4 if exp60_wan >= 3000 else 3
    if not has_buyback and not refin_flag:
        s_window += 2
    elif not has_buyback or not refin_flag:
        s_window += 1
    s_window = min(8, s_window)

    total_score = s_cash + s_flow + s_behavior + s_yield + s_gov + s_window

    # Grade assignment (any hard red flag caps grade at C)
    if red_flags:
        grade = "C"
    elif total_score >= 80:
        grade = "S"
    elif total_score >= 68:
        grade = "A"
    elif total_score >= 55:
        grade = "B"
    else:
        grade = "C"

    # ==================== AUTO-GENERATED SALES PITCH POINTS ====================
    if has_own and has_downshift_tier and not small_bank_forced:
        tier_txt = "、".join([t for t in ("券商", "小银行", "理财子") if t in own_tiers])
        yld_txt = f"近半年中位收益{own_yld:.2f}%" if own_yld is not None else "近期持续配置"
        cred_txt = f"且{credit_status}" if credit_status in ("有大行/股份行授信", "零有息负债") else ""
        pitches.append(f"强逐利信号：自有资金已下沉至{tier_txt}（{yld_txt}）{cred_txt}，可用九大股份行R1保本2.4%实现信用升维+收益反超")
    elif has_own and "九大股份行" in own_tiers and own_yld is not None and own_yld < 2.2:
        pitches.append(f"现成股份行户：近期自有资金R1约{own_yld:.2f}%（较2.4%差{own_gap_bp}BP），无需新开户、决策周期短")
    elif not has_own and eff_cash >= 1.0 and imp_yld is not None and 0.45 <= imp_yld <= 1.65:
        pitches.append(f"未开发现金奶牛：近4季谷底现金{eff_cash:.2f}亿、清洗后存款利率仅{imp_yld:.2f}%，按+80BP测算年增收约{eff_cash * 80:.0f}万")

    if exp60_cnt > 0:
        win_lbl = f"30天内{exp30_cnt}笔({exp30_wan:,.0f}万)" if exp30_cnt > 0 else f"60天内{exp60_cnt}笔({exp60_wan:,.0f}万)"
        pitches.append(f"黄金续作窗口：未来{win_lbl}自有资金即将到期（最近{next_exp}），建议提前7–15天切入比价")
    elif elasticity is not None and elasticity >= 3.0 and eff_cash >= 0.5:
        pitches.append(f"强利润杠杆：闲置现金多赚0.8%即可增厚扣非净利约{elasticity:.1f}%，CFO财务增收动力强")

    if ccc_type == "真强势负CCC":
        pitches.append("负营运资金模式(真负CCC)：先收后付沉淀资金厚，到期滚存复购率极高")
    elif hidden_cd >= 0.5:
        pitches.append(f"隐藏大额存单线索：其他流动/一年内到期非流动资产含约{hidden_cd:.2f}亿，可深挖存量到期配置")
    elif debt_cost is not None and 0.1 < debt_cost <= 2.2 and tot_int_debt >= 0.3:
        pitches.append(f"低息对冲空间：综合有息负债成本约{debt_cost:.2f}%，自有资金配置2.4%具备安全正利差")

    if not pitches:
        pitches.append(f"谷底现金{eff_cash:.2f}亿（{ent_cat}），建议先核实九大股份行准入及3个月以上可锁定资金规模")

    rec["behavior_tag"] = behavior_tag
    rec["total_score"] = int(total_score)
    rec["grade"] = grade
    rec["s_cash"] = int(s_cash)
    rec["s_flow"] = int(s_flow)
    rec["s_behavior"] = int(s_behavior)
    rec["s_yield"] = int(s_yield)
    rec["s_gov"] = int(s_gov)
    rec["s_window"] = int(s_window)
    rec["red_flags"] = json.dumps(red_flags, ensure_ascii=False)
    rec["soft_notes"] = json.dumps(soft_notes, ensure_ascii=False)
    rec["pitch_points"] = json.dumps(pitches[:3], ensure_ascii=False)
    return rec


def _cninfo_layer2_verify_batch(
    candidates: List[Dict[str, Any]],
    today: date,
) -> Dict[str, Dict[str, Any]]:
    """
    Targeted Layer-2 CNINFO enrichment for top S/A & small-bank candidates:
      1) Query last 18 months announcements for 授信 / 担保 / 再融资 via polite CNINFO search
      2) In-memory PDF text extraction of the latest 1 credit-line announcement to classify
         Big6 / Nine-share / Small-bank credit lines (zero PDFs written to disk!).
    """
    if not candidates:
        return {}
    sess = requests.Session()
    sess.trust_env = False
    sess.headers.update(CNINFO_HEADERS)

    se_date = f"{(today - timedelta(days=540)).isoformat()}~{today.isoformat()}"
    recent_refin_cutoff = (today - timedelta(days=210)).isoformat()

    # Step 1: Fetch orgId map from CNINFO stock list JSON (single fast request)
    org_map: Dict[str, str] = {}
    for url in (
        "https://www.cninfo.com.cn/new/data/szse_stock.json",
        "https://www.cninfo.com.cn/new/data/bj_stock.json",
    ):
        try:
            r = sess.get(url, timeout=15)
            if r.ok:
                for it in (r.json().get("stockList") or []):
                    code = str(it.get("code") or "").strip()
                    oid = str(it.get("orgId") or "").strip()
                    if code and oid:
                        org_map[code] = oid
        except Exception:
            pass

    def _query_one_stock(sc: str, kw: str) -> List[Dict[str, Any]]:
        oid = org_map.get(sc, "")
        stock_param = f"{sc},{oid}" if oid else sc
        data = {
            "pageNum": 1,
            "pageSize": 20,
            "column": "szse",
            "tabName": "fulltext",
            "plate": "",
            "stock": stock_param,
            "searchkey": kw,
            "secid": "",
            "category": "",
            "trade": "",
            "seDate": se_date,
            "sortName": "time",
            "sortType": "desc",
            "isHLtitle": "false",
        }
        for attempt in range(3):
            try:
                resp = sess.post(CNINFO_QUERY_URL, data=data, timeout=15)
                if resp.status_code == 403:
                    time.sleep(3.0 * (attempt + 1))
                    continue
                if resp.ok:
                    anns = (resp.json().get("announcements") or [])
                    return [a for a in anns if str(a.get("secCode") or "").strip() == sc]
            except Exception:
                time.sleep(1.0)
        return []

    print(f"[LAYER2] Querying CNINFO credit/guarantee/refinancing announcements for {len(candidates)} candidates...", flush=True)
    results: Dict[str, Dict[str, Any]] = {}
    pdf_jobs: List[Tuple[str, str]] = []

    def _scan_stock(cand: Dict[str, Any]) -> Tuple[str, Dict[str, Any], Optional[str]]:
        sc = cand["sec_code"]
        tot_int_debt = _safe_float(cand.get("total_interest_debt_yi")) or 0.0
        time.sleep(0.08)
        cred_anns = _query_one_stock(sc, "授信")
        time.sleep(0.08)
        guar_anns = _query_one_stock(sc, "对外担保")

        # Filter genuine credit-line board announcements
        best_cred_url = ""
        for a in cred_anns:
            t = str(a.get("announcementTitle") or "")
            au = str(a.get("adjunctUrl") or "")
            if not au.lower().endswith(".pdf"):
                continue
            if any(k in t for k in ("授信", "融资额度", "银行额度")) and not any(b in t for b in ("法律意见", "独立董事", "核查意见")):
                best_cred_url = CNINFO_STATIC_BASE + au.lstrip("/")
                break

        # Detect guarantee risk & refinancing signals from titles
        guar_risk = "正常"
        guar_note = ""
        guar_cnt = 0
        for a in guar_anns:
            t = str(a.get("announcementTitle") or "")
            if any(k in t for k in ("对外担保", "担保进展", "担保额度")):
                guar_cnt += 1
            if any(k in t for k in ("逾期担保", "违规担保", "代偿", "关联方提供担保", "参股公司提供担保")):
                guar_risk = "母公司高担保关注"
                guar_note = f"公告涉及{t[:26]}"
                break
        if guar_risk == "正常" and guar_cnt >= 8:
            guar_risk = "母公司高担保关注"
            guar_note = f"近18个月高频担保公告({guar_cnt}份)"

        # Check recent refinancing (定增/可转债/配股)
        refin_flag = 0
        for a in cred_anns:
            t = str(a.get("announcementTitle") or "")
            ts_ms = a.get("announcementTime") or 0
            ad = datetime.fromtimestamp(ts_ms / 1000.0, tz=BJ_TZ).strftime("%Y-%m-%d") if ts_ms else ""
            if ad >= recent_refin_cutoff and any(k in t for k in ("向特定对象发行", "可转换公司债券", "配股预案", "定增")):
                refin_flag = 1
                break

        init_status = "零有息负债" if tot_int_debt < 0.1 else ("待解析" if best_cred_url else "未查到授信公告")
        info = {
            "credit_status": init_status,
            "credit_banks": "",
            "credit_ann_url": best_cred_url,
            "guarantee_risk": guar_risk,
            "guarantee_note": guar_note,
            "refinancing_flag": refin_flag,
        }
        return sc, info, (best_cred_url if best_cred_url else None)

    # Polite concurrency = 2 to respect CNINFO query WAF
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        for sc, info, pdf_url in ex.map(_scan_stock, candidates):
            results[sc] = info
            if pdf_url:
                pdf_jobs.append((sc, pdf_url))

    # Step 2: Fast in-memory PDF bank-tier extraction on static.cninfo.com.cn (10 workers)
    print(f"[LAYER2] In-memory parsing {len(pdf_jobs)} credit-line PDFs for Big6/Nine-share verification...", flush=True)

    def _parse_credit_pdf(job: Tuple[str, str]) -> Tuple[str, List[str], List[str], List[str]]:
        sc, url = job
        try:
            r = sess.get(url, timeout=20)
            if not r.ok or not r.content[:5].startswith(b"%PDF"):
                return sc, [], [], []
            doc = fitz.open(stream=r.content, filetype="pdf")
            txt = "\n".join(page.get_text("text") for page in doc[:8])
            doc.close()
            b6 = sorted(set(BIG6_PAT.findall(txt)))
            n9 = sorted(set(NINE_SHARE_PAT.findall(txt)))
            sm_named = set(SMALL_BANK_NAMED_PAT.findall(txt))
            sm_rural = {
                b for b in RURAL_BANK_PAT.findall(txt)
                if not _BAD_BANK_FRAG.search(b) and not BIG6_PAT.search(b) and not NINE_SHARE_PAT.search(b)
            }
            sm = sorted(sm_named | sm_rural)
            return sc, b6, n9, sm
        except Exception:
            return sc, [], [], []

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for sc, b6, n9, sm in ex.map(_parse_credit_pdf, pdf_jobs):
            info = results[sc]
            found_banks = (b6[:3] + n9[:4] + sm[:3])[:6]
            info["credit_banks"] = "、".join(found_banks)
            if b6 or n9:
                info["credit_status"] = "有大行/股份行授信"
            elif sm:
                info["credit_status"] = "仅小银行授信(需核实)"
            elif info["credit_status"] == "待解析":
                info["credit_status"] = "未披露具体授信行"

    return results


def _fetch_fina_audit_batch(ts_client: TushareClient, ts_codes: List[str]) -> Dict[str, Tuple[str, str]]:
    """Concurrently fetch latest fina_audit per ts_code."""
    out: Dict[str, Tuple[str, str]] = {}

    def _one(tc: str) -> Tuple[str, str, str]:
        try:
            rows = ts_client.call("fina_audit", {"ts_code": tc}, "ts_code,end_date,audit_result,audit_agency")
            if rows:
                rows.sort(key=lambda x: str(x.get("end_date") or ""), reverse=True)
                r0 = rows[0]
                return tc, str(r0.get("audit_agency") or ""), str(r0.get("audit_result") or "")
        except Exception:
            pass
        return tc, "", ""

    print(f"[LAYER2] Fetching Tushare fina_audit for {len(ts_codes)} candidates...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for tc, ag, res in ex.map(_one, ts_codes):
            out[tc] = (ag, res)
    return out


def run_full_prospect_scoring(
    db_path: Path = DB_PATH,
    run_layer2: bool = True,
    layer2_limit: int = 320,
) -> Dict[str, Any]:
    t0 = time.time()
    today = datetime.now(BJ_TZ).date()
    today_str = today.isoformat()
    periods = _choose_latest_periods(today)
    tok = _load_tushare_token()
    ts = TushareClient(tok)

    print(f"[PROSPECT] Starting v2.0 full-market scoring (periods={periods['latest_q_label']} / FY={periods['fy1']})", flush=True)

    # 1. Basic universe & company profiles
    basics = ts.call("stock_basic", {"list_status": "L"}, "ts_code,symbol,name,area,industry,market,list_date,act_name,act_ent_type")
    comp_info: Dict[str, Dict[str, Any]] = {}
    for ex in ("SSE", "SZSE", "BSE"):
        for r in ts.call("stock_company", {"exchange": ex}, "ts_code,com_name,province,city,chairman,employees,reg_capital"):
            if r.get("ts_code"):
                comp_info[r["ts_code"]] = r
    print(f"[1/6] stock_basic={len(basics)}, stock_company={len(comp_info)}", flush=True)

    # 2. Consolidated Balance Sheet (4 recent quarters + FY2 for 2-yr DPO trend)
    bs_fields = (
        "ts_code,ann_date,f_ann_date,end_date,update_flag,money_cap,trad_asset,oth_cur_assets,"
        "nca_within_1y,debt_invest,oth_debt_invest,oth_nca,"
        "st_borr,non_cur_liab_due_1y,st_bonds_payable,lt_borr,bond_payable,"
        "notes_receiv,accounts_receiv,accounts_receiv_bill,inventories,oth_receiv,prepayment,"
        "notes_payable,acct_payable,contract_liab,adv_receipts,cip,fix_assets,"
        "div_payable,taxes_payable,defer_tax_assets,undistr_porfit,"
        "total_liab,total_assets,total_hldr_eqy_exc_min_int"
    )
    bs_cons: Dict[str, Dict[str, Dict[str, Any]]] = {}
    need_bs_periods = sorted(set(periods["q4_list"] + [periods["fy2"]]))
    for per in need_bs_periods:
        rows = ts.call_paginated("balancesheet_vip", {"period": per, "report_type": "1"}, bs_fields)
        bs_cons[per] = _dedup_by_ts_code(rows)
        print(f"      bs_cons[{per}] = {len(bs_cons[per])} uniq stocks", flush=True)

    # Parent-only Balance Sheet (latest available across latest_q, h1, fy1)
    bs_p_fields = "ts_code,ann_date,f_ann_date,end_date,update_flag,money_cap,trad_asset,st_borr,non_cur_liab_due_1y,st_bonds_payable,lt_borr,total_hldr_eqy_exc_min_int"
    bs_parent: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for per in (periods["latest_q"], periods["h1"], periods["fy1"]):
        rows = ts.call_paginated("balancesheet_vip", {"period": per, "report_type": "6"}, bs_p_fields)
        bs_parent[per] = _dedup_by_ts_code(rows)
        print(f"      bs_parent[{per}] = {len(bs_parent[per])} uniq stocks", flush=True)

    # 3. Income Statement (FY2, Q_prev_yr, FY1, Latest_Q -> exact TTM!)
    inc_fields = "ts_code,ann_date,f_ann_date,end_date,update_flag,revenue,oper_cost,fin_exp,fin_exp_int_exp,fin_exp_int_inc,invest_income,fv_value_chg_gain,non_oper_income,total_profit,income_tax,n_income_attr_p"
    inc_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for per in sorted({periods["fy2"], periods["q_prev_yr"], periods["fy1"], periods["latest_q"]}):
        rows = ts.call_paginated("income_vip", {"period": per, "report_type": "1"}, inc_fields)
        inc_map[per] = _dedup_by_ts_code(rows)
        print(f"      income[{per}] = {len(inc_map[per])} uniq stocks", flush=True)

    # 4. Cashflow Statement (FY2, Q_prev_yr, FY1, Latest_Q -> exact TTM + restricted cash proxy)
    cf_fields = "ts_code,ann_date,f_ann_date,end_date,update_flag,n_cashflow_act,c_pay_acq_const_fiolta,c_cash_equ_end_period,free_cashflow"
    cf_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for per in sorted({periods["fy2"], periods["q_prev_yr"], periods["fy1"], periods["latest_q"]}):
        rows = ts.call_paginated("cashflow_vip", {"period": per, "report_type": "1"}, cf_fields)
        cf_map[per] = _dedup_by_ts_code(rows)
        print(f"      cashflow[{per}] = {len(cf_map[per])} uniq stocks", flush=True)

    # 5. Financial Indicators (FY2, Q_prev_yr, FY1, Latest_Q)
    fi_fields = "ts_code,ann_date,end_date,update_flag,profit_dedt,interestdebt,fcff,grossprofit_margin,netprofit_margin,debt_to_assets"
    fi_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for per in sorted({periods["fy2"], periods["q_prev_yr"], periods["fy1"], periods["latest_q"]}):
        rows = ts.call_paginated("fina_indicator_vip", {"period": per}, fi_fields)
        fi_map[per] = _dedup_by_ts_code(rows)
        print(f"      fina_indicator[{per}] = {len(fi_map[per])} uniq stocks", flush=True)

    # 6. Governance & Events: pledge_stat, repurchase, top10_holders
    pledge_map: Dict[str, float] = {}
    for back in range(0, 21):
        dt_s = (today - timedelta(days=back)).strftime("%Y%m%d")
        rows = ts.call("pledge_stat", {"end_date": dt_s}, "ts_code,end_date,pledge_ratio")
        if len(rows) > 500:
            for r in rows:
                pr = _safe_float(r.get("pledge_ratio"))
                if r.get("ts_code") and pr is not None:
                    pledge_map[r["ts_code"]] = pr
            print(f"[2/6] pledge_stat[{dt_s}] = {len(pledge_map)} stocks", flush=True)
            break

    rep_start = (today - timedelta(days=185)).strftime("%Y%m%d")
    rep_rows = ts.call_paginated("repurchase", {"start_date": rep_start, "end_date": today.strftime("%Y%m%d")}, "ts_code,ann_date,proc,amount")
    buyback_set = {
        r["ts_code"] for r in rep_rows
        if r.get("ts_code") and str(r.get("proc") or "") not in ("停止实施", "完成")
    }
    print(f"      active buybacks (last 6m) = {len(buyback_set)} stocks", flush=True)

    holders_rows = ts.call_paginated("top10_holders", {"period": periods["latest_q"]}, "ts_code,holder_name,hold_ratio")
    if len(holders_rows) < 5000:
        holders_rows += ts.call_paginated("top10_holders", {"period": periods["h1"]}, "ts_code,holder_name,hold_ratio")
    soe_minor_map: Dict[str, float] = defaultdict(float)
    seen_holder: set = set()
    for r in holders_rows:
        tc = r.get("ts_code")
        hn = str(r.get("holder_name") or "").strip()
        hr = _safe_float(r.get("hold_ratio")) or 0.0
        if not tc or not hn or (tc, hn) in seen_holder:
            continue
        seen_holder.add((tc, hn))
        if SOE_HOLDER_PAT.search(hn):
            soe_minor_map[tc] += hr
    print(f"      top10_holders SOE-minority mapped = {len(soe_minor_map)} stocks", flush=True)

    # 7. Load behavioral aggregates from local cash_mgmt.db
    with sqlite3.connect(db_path, timeout=120) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_prospect_table(conn)
        beh_map = _compute_behavioral_aggregates(conn, today_str)
    print(f"[3/6] Loaded behavioral profiles for {len(beh_map)} A-share companies from cash_mgmt.db", flush=True)

    # 8. Assemble per-company metrics across non-financial A-shares
    lq = periods["latest_q"]
    q_prev = periods["q_prev_yr"]
    fy1 = periods["fy1"]
    fy2 = periods["fy2"]
    q4_list = periods["q4_list"]
    q_months = periods["q_months"]

    def _ttm(m_dict: Dict[str, Dict[str, Dict[str, Any]]], tc: str, field: str) -> Optional[float]:
        v_lq = _safe_float((m_dict.get(lq, {}).get(tc) or {}).get(field))
        v_fy1 = _safe_float((m_dict.get(fy1, {}).get(tc) or {}).get(field))
        v_qp = _safe_float((m_dict.get(q_prev, {}).get(tc) or {}).get(field))
        if v_lq is not None and v_fy1 is not None and v_qp is not None:
            return v_lq + v_fy1 - v_qp
        if v_fy1 is not None:
            return v_fy1
        if v_lq is not None and q_months > 0:
            return v_lq * (12.0 / q_months)
        return None

    def _compute_dpo_dso_dio(bs_r: Optional[Dict[str, Any]], inc_r: Optional[Dict[str, Any]], scale: float = 1.0):
        if not bs_r or not inc_r:
            return None, None, None, None
        rev = _safe_float(inc_r.get("revenue"))
        cost = _safe_float(inc_r.get("oper_cost"))
        if rev is not None:
            rev *= scale
        if cost is not None:
            cost *= scale
        ar = _safe_float(bs_r.get("accounts_receiv"))
        inv = _safe_float(bs_r.get("inventories"))
        ap = _safe_float(bs_r.get("acct_payable"))
        dso = (ar / rev * 365.0) if (ar is not None and rev and rev > 1e6) else None
        dio = (inv / cost * 365.0) if (inv is not None and cost and cost > 1e6) else None
        dpo = (ap / cost * 365.0) if (ap is not None and cost and cost > 1e6) else None
        ccc = (dso + dio - dpo) if (dso is not None and dio is not None and dpo is not None) else None
        return dso, dio, dpo, ccc

    assembled: List[Dict[str, Any]] = []
    now_str = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")

    for b in basics:
        tc = b["ts_code"]
        sc = str(b.get("symbol") or tc.split(".")[0]).strip()
        ind = str(b.get("industry") or "").strip()
        if ind in EXCLUDED_FIN_INDUSTRIES:
            continue

        # Latest consolidated BS (fallback to H1/FY1 if Q3 missing)
        bs_latest = bs_cons.get(lq, {}).get(tc) or bs_cons.get(periods["h1"], {}).get(tc) or bs_cons.get(fy1, {}).get(tc)
        if not bs_latest:
            continue

        ci = comp_info.get(tc, {})
        beh = beh_map.get(sc, {})
        prov = _normalize_province(ci.get("province") or "", b.get("area") or "") or beh.get("_prov") or ""
        city = str(ci.get("city") or "").strip() or beh.get("_city") or ""
        if prov in ("北京市", "上海市", "天津市", "重庆市") and not city:
            city = prov

        # 4-quarter cash curve & trough cash (cleaning restricted proxy on latest & FY1 where cashflow exists)
        q_cash_yi: List[Optional[float]] = []
        q_free_cash_yi: List[float] = []
        for qp in q4_list:
            br = bs_cons.get(qp, {}).get(tc)
            if not br:
                q_cash_yi.append(None)
                continue
            mc = _nz(_safe_float(br.get("money_cap")))
            ta = _nz(_safe_float(br.get("trad_asset")))
            raw_yi = (mc + ta) / 1e8
            q_cash_yi.append(round(raw_yi, 3))
            # Use cashflow c_cash_equ_end_period when available to strip restricted cash proxy
            cfr = cf_map.get(qp, {}).get(tc)
            c_equ = _safe_float(cfr.get("c_cash_equ_end_period")) if cfr else None
            if c_equ is not None and c_equ >= 0 and mc > 0:
                free_mc = min(mc, c_equ)
            else:
                free_mc = mc
            q_free_cash_yi.append((free_mc + ta) / 1e8)

        mc_latest = _nz(_safe_float(bs_latest.get("money_cap")))
        ta_latest = _nz(_safe_float(bs_latest.get("trad_asset")))
        latest_cash_yi = (mc_latest + ta_latest) / 1e8

        cf_latest = cf_map.get(lq, {}).get(tc) or cf_map.get(fy1, {}).get(tc)
        c_equ_latest = _safe_float(cf_latest.get("c_cash_equ_end_period")) if cf_latest else None
        restricted_proxy_yi = max(0.0, (mc_latest - c_equ_latest) / 1e8) if (c_equ_latest is not None and mc_latest > 0) else 0.0
        free_latest_yi = max(0.0, latest_cash_yi - restricted_proxy_yi)

        trough_cash_yi = min(q_free_cash_yi) if q_free_cash_yi else free_latest_yi
        # Hidden CDs proxy: other current assets + maturing non-current within 1y + debt investments
        hidden_cd_yi = (
            _nz(_safe_float(bs_latest.get("oth_cur_assets")))
            + _nz(_safe_float(bs_latest.get("nca_within_1y")))
            + _nz(_safe_float(bs_latest.get("debt_invest")))
        ) / 1e8

        # Q4 spike check (q4_list[0] is FY1 Q4 when m>=11)
        q4_spike_ratio = None
        valid_non_q4 = [x for i, x in enumerate(q_cash_yi) if x is not None and q4_list[i][4:] != "1231"]
        q4_vals = [x for i, x in enumerate(q_cash_yi) if x is not None and q4_list[i][4:] == "1231"]
        if q4_vals and valid_non_q4:
            avg_non_q4 = sum(valid_non_q4) / len(valid_non_q4)
            if avg_non_q4 > 0.05:
                q4_spike_ratio = q4_vals[0] / avg_non_q4

        # Short debt & Total interest-bearing debt
        st_borr = _nz(_safe_float(bs_latest.get("st_borr")))
        due_1y = _nz(_safe_float(bs_latest.get("non_cur_liab_due_1y")))
        st_bonds = _nz(_safe_float(bs_latest.get("st_bonds_payable")))
        lt_borr = _nz(_safe_float(bs_latest.get("lt_borr")))
        bond_p = _nz(_safe_float(bs_latest.get("bond_payable")))
        short_debt_yi = (st_borr + due_1y + st_bonds) / 1e8
        fi_latest = fi_map.get(lq, {}).get(tc) or fi_map.get(fy1, {}).get(tc) or {}
        int_debt_fi = _safe_float(fi_latest.get("interestdebt"))
        total_int_debt_yi = (int_debt_fi / 1e8) if (int_debt_fi is not None and int_debt_fi >= 0) else ((st_borr + due_1y + st_bonds + lt_borr + bond_p) / 1e8)

        if short_debt_yi < 0.01:
            cs_ratio = 999.0
        else:
            cs_ratio = free_latest_yi / short_debt_yi

        tot_liab = _safe_float(bs_latest.get("total_liab")) or 0.0
        ap = _nz(_safe_float(bs_latest.get("acct_payable")))
        cl = _nz(_safe_float(bs_latest.get("contract_liab"))) + _nz(_safe_float(bs_latest.get("adv_receipts")))
        non_int_pct = ((ap + cl) / tot_liab * 100.0) if tot_liab > 1e6 else None
        contract_liab_pct = (cl / tot_liab * 100.0) if tot_liab > 1e6 else 0.0

        # Parent-only BS (apples-to-apples matched period)
        parent_period = ""
        parent_cash_yi = None
        parent_cash_pct = None
        parent_net_yi = None
        for p_per, p_lbl in ((lq, periods["latest_q_label"]), (periods["h1"], f"{periods['h1'][:4]}H1"), (fy1, f"{fy1[:4]}FY")):
            pr = bs_parent.get(p_per, {}).get(tc)
            cr = bs_cons.get(p_per, {}).get(tc)
            if pr and cr:
                p_mc = _nz(_safe_float(pr.get("money_cap"))) + _nz(_safe_float(pr.get("trad_asset")))
                c_mc = _nz(_safe_float(cr.get("money_cap"))) + _nz(_safe_float(cr.get("trad_asset")))
                p_sd = _nz(_safe_float(pr.get("st_borr"))) + _nz(_safe_float(pr.get("non_cur_liab_due_1y"))) + _nz(_safe_float(pr.get("st_bonds_payable")))
                parent_period = p_lbl
                parent_cash_yi = p_mc / 1e8
                parent_cash_pct = (p_mc / c_mc * 100.0) if c_mc > 1e6 else None
                parent_net_yi = (p_mc - p_sd) / 1e8
                break

        # Cashflow & FCF (2-yr continuity + TTM)
        ocf_fy1 = _safe_float((cf_map.get(fy1, {}).get(tc) or {}).get("n_cashflow_act"))
        ocf_fy2 = _safe_float((cf_map.get(fy2, {}).get(tc) or {}).get("n_cashflow_act"))
        ocf_ttm = _ttm(cf_map, tc, "n_cashflow_act")
        capex_ttm = _ttm(cf_map, tc, "c_pay_acq_const_fiolta")
        ocf_2yr_pos = 1 if (ocf_fy1 is not None and ocf_fy1 > 0 and ocf_fy2 is not None and ocf_fy2 > 0) else 0
        ocf_latest_yi = (ocf_ttm / 1e8) if ocf_ttm is not None else None
        fcf_latest_yi = ((ocf_ttm - abs(capex_ttm or 0.0)) / 1e8) if ocf_ttm is not None else None

        np_ttm = _ttm(inc_map, tc, "n_income_attr_p")
        ocf_to_profit = (ocf_ttm / np_ttm) if (ocf_ttm is not None and np_ttm is not None and np_ttm > 1e6) else None

        cip = _nz(_safe_float(bs_latest.get("cip")))
        fix_a = _nz(_safe_float(bs_latest.get("fix_assets")))
        cip_ratio_pct = (cip / (cip + fix_a) * 100.0) if (cip + fix_a) > 1e6 else None

        # CCC & 2-yr DPO trend (Refinement 2: distinguish 真强势负CCC vs 拖欠型假负CCC!)
        dso1, dio1, dpo1, ccc1 = _compute_dpo_dso_dio(bs_cons.get(fy1, {}).get(tc), inc_map.get(fy1, {}).get(tc), 1.0)
        dso2, dio2, dpo2, ccc2 = _compute_dpo_dso_dio(bs_cons.get(fy2, {}).get(tc), inc_map.get(fy2, {}).get(tc), 1.0)
        # Also try latest Q annualized if FY1 missing
        if ccc1 is None:
            dso1, dio1, dpo1, ccc1 = _compute_dpo_dso_dio(bs_latest, inc_map.get(lq, {}).get(tc), 12.0 / q_months)
        dpo_yoy = (dpo1 - dpo2) if (dpo1 is not None and dpo2 is not None) else None

        gm_fy1 = _safe_float((fi_map.get(fy1, {}).get(tc) or {}).get("grossprofit_margin"))
        gm_fy2 = _safe_float((fi_map.get(fy2, {}).get(tc) or {}).get("grossprofit_margin"))
        gm_drop = (gm_fy1 is not None and gm_fy2 is not None and (gm_fy1 - gm_fy2) <= -2.0)

        ccc_type = "正常"
        if ccc1 is not None:
            if ccc1 <= 0:
                is_mfg = bool(MFG_CONSTR_INDUSTRY_PAT.search(ind))
                is_dpo_bloated = (dpo_yoy is not None and dpo_yoy >= 25.0) or (dpo1 is not None and dpo1 >= 160.0 and contract_liab_pct < 8.0)
                if is_mfg and is_dpo_bloated and (gm_drop or contract_liab_pct < 5.0):
                    ccc_type = "疑似拖欠负CCC"
                elif PREPAID_HIGH_MARGIN_PAT.search(ind) or contract_liab_pct >= 12.0 or (not is_dpo_bloated and not gm_drop):
                    ccc_type = "真强势负CCC"
                else:
                    ccc_type = "正常"
            elif ccc1 >= 150:
                ccc_type = "偏长"

        notes_p = _nz(_safe_float(bs_latest.get("notes_payable")))
        bp_cash_ratio = (notes_p / mc_latest) if mc_latest > 1e6 else None
        # notes_receiv as bill richness proxy
        receiv_fin_yi = _nz(_safe_float(bs_latest.get("notes_receiv"))) / 1e8

        # Interest income/expense, cleaned implied yield, funding cost, profit leverage
        int_inc_ttm = _ttm(inc_map, tc, "fin_exp_int_inc")
        int_exp_ttm = _ttm(inc_map, tc, "fin_exp_int_exp")
        inv_inc_ttm = _ttm(inc_map, tc, "invest_income")
        tot_prof_ttm = _ttm(inc_map, tc, "total_profit")
        tax_ttm = _ttm(inc_map, tc, "income_tax")
        dedt_prof_ttm = _ttm(fi_map, tc, "profit_dedt")
        if dedt_prof_ttm is None:
            dedt_prof_ttm = _safe_float((fi_map.get(fy1, {}).get(tc) or {}).get("profit_dedt"))

        pure_int_net_yi = ((int_inc_ttm - (int_exp_ttm or 0.0)) / 1e8) if int_inc_ttm is not None else None

        # Refinement 1: Cleaned implied yield using free cash denominator + positive invest_income if cash-mgmt active
        avg_free_cash_yi = (sum(q_free_cash_yi) / len(q_free_cash_yi)) if q_free_cash_yi else free_latest_yi
        implied_yield_pct = None
        if avg_free_cash_yi >= 0.15 and int_inc_ttm is not None and int_inc_ttm >= 0:
            num_yi = int_inc_ttm / 1e8
            # If company has trad_asset or positive investment income from WMP, include capped WMP yield share
            if ta_latest > 1e6 and inv_inc_ttm is not None and inv_inc_ttm > 0:
                num_yi += min(inv_inc_ttm / 1e8, (ta_latest / 1e8) * 0.05)
            raw_imp = (num_yi / avg_free_cash_yi) * 100.0
            if 0.0 <= raw_imp <= 12.0:
                implied_yield_pct = raw_imp

        debt_cost_pct = None
        if int_exp_ttm is not None and int_exp_ttm > 0 and total_int_debt_yi >= 0.2:
            dc = ((int_exp_ttm / 1e8) / total_int_debt_yi) * 100.0
            if 0.1 <= dc <= 20.0:
                debt_cost_pct = dc

        dedt_profit_yi = (dedt_prof_ttm / 1e8) if dedt_prof_ttm is not None else None
        income_elasticity_pct = None
        if dedt_profit_yi is not None and abs(dedt_profit_yi) >= 0.05 and trough_cash_yi >= 0.2:
            income_elasticity_pct = ((trough_cash_yi * 0.008) / abs(dedt_profit_yi)) * 100.0

        fin_profit_share_pct = None
        if tot_prof_ttm is not None and tot_prof_ttm > 1e6:
            fin_num = max(0.0, int_inc_ttm or 0.0) + (max(0.0, inv_inc_ttm or 0.0) if ta_latest > 1e6 else 0.0)
            fin_profit_share_pct = min(100.0, (fin_num / tot_prof_ttm) * 100.0)

        eff_tax_rate_pct = None
        if tot_prof_ttm is not None and tot_prof_ttm > 1e6 and tax_ttm is not None:
            tr_val = (tax_ttm / tot_prof_ttm) * 100.0
            if -10.0 <= tr_val <= 50.0:
                eff_tax_rate_pct = max(0.0, tr_val)

        undistr = _safe_float(bs_latest.get("undistr_porfit"))
        dta = _safe_float(bs_latest.get("defer_tax_assets")) or 0.0
        has_loss_cf = 1 if ((undistr is not None and undistr < 0) or dta >= 5e7) else 0

        net_margin = _safe_float(fi_latest.get("netprofit_margin"))
        ent_cat = _classify_ent_category(b.get("act_ent_type") or "", b.get("act_name") or "")

        rec: Dict[str, Any] = {
            "sec_code": sc,
            "ts_code": tc,
            "sec_name": str(b.get("name") or "").strip(),
            "company_name": str(ci.get("com_name") or beh.get("_comp_name") or b.get("name") or "").strip(),
            "market": infer_market(sc),
            "province": prov,
            "city": city,
            "industry": ind,
            "list_date": str(b.get("list_date") or "").strip(),
            "act_name": str(b.get("act_name") or "").strip(),
            "act_ent_type": str(b.get("act_ent_type") or "").strip(),
            "ent_category": ent_cat,
            "soe_minor_pct": round(min(100.0, soe_minor_map.get(tc, 0.0)), 1),
            "fin_period": periods["latest_q_label"],
            "parent_period": parent_period,
            "latest_cash_yi": round(latest_cash_yi, 2),
            "trough_cash_yi": round(trough_cash_yi, 2),
            "restricted_proxy_yi": round(restricted_proxy_yi, 2),
            "hidden_cd_yi": round(hidden_cd_yi, 2),
            "q4_spike_ratio": _round_opt(q4_spike_ratio, 2),
            "short_debt_yi": round(short_debt_yi, 2),
            "total_interest_debt_yi": round(total_int_debt_yi, 2),
            "cash_short_debt_ratio": round(min(999.0, cs_ratio), 2),
            "non_interest_liab_pct": _round_opt(non_int_pct, 1),
            "parent_cash_yi": _round_opt(parent_cash_yi, 2),
            "parent_cash_pct": _round_opt(parent_cash_pct, 1),
            "parent_net_cash_yi": _round_opt(parent_net_yi, 2),
            "ocf_2yr_pos": ocf_2yr_pos,
            "ocf_latest_yi": _round_opt(ocf_latest_yi, 2),
            "ocf_to_profit": _round_opt(ocf_to_profit, 2),
            "fcf_latest_yi": _round_opt(fcf_latest_yi, 2),
            "cip_ratio_pct": _round_opt(cip_ratio_pct, 1),
            "ccc_days": _round_opt(ccc1, 1),
            "dpo_days": _round_opt(dpo1, 1),
            "dpo_yoy_chg": _round_opt(dpo_yoy, 1),
            "ccc_type": ccc_type,
            "bill_payable_cash_ratio": _round_opt(bp_cash_ratio, 2),
            "receiv_financing_yi": round(receiv_fin_yi, 2),
            "implied_yield_pct": _round_opt(implied_yield_pct, 2),
            "pure_int_net_yi": _round_opt(pure_int_net_yi, 3),
            "debt_cost_pct": _round_opt(debt_cost_pct, 2),
            "dedt_profit_yi": _round_opt(dedt_profit_yi, 2),
            "net_margin_pct": _round_opt(net_margin, 1),
            "income_elasticity_pct": _round_opt(income_elasticity_pct, 1),
            "fin_profit_share_pct": _round_opt(fin_profit_share_pct, 1),
            "eff_tax_rate_pct": _round_opt(eff_tax_rate_pct, 1),
            "has_loss_carryforward": has_loss_cf,
            "pledge_ratio_pct": round(pledge_map.get(tc, 0.0), 1),
            "has_buyback": 1 if tc in buyback_set else 0,
            "audit_agency": "",
            "audit_result": "",
            "is_big4": 0,
            "audit_nonstd": 0,
            "credit_status": "零有息负债" if total_int_debt_yi < 0.1 else "未核验",
            "credit_banks": "",
            "credit_ann_url": "",
            "guarantee_risk": "未核验",
            "guarantee_note": "",
            "refinancing_flag": 0,
            "has_own_fund": beh.get("has_own_fund", 0),
            "only_raise_fund": beh.get("only_raise_fund", 0),
            "own_deal_count": beh.get("own_deal_count", 0),
            "own_median_amt_wan": beh.get("own_median_amt_wan"),
            "own_bank_count": beh.get("own_bank_count", 0),
            "own_inst_tiers": beh.get("own_inst_tiers", ""),
            "own_top_insts": beh.get("own_top_insts", ""),
            "own_recent_yield_pct": beh.get("own_recent_yield_pct"),
            "own_yield_gap_bp": beh.get("own_yield_gap_bp"),
            "own_pref_days": beh.get("own_pref_days"),
            "expiring_30d_cnt": beh.get("expiring_30d_cnt", 0),
            "expiring_30d_wan": beh.get("expiring_30d_wan", 0.0),
            "expiring_60d_cnt": beh.get("expiring_60d_cnt", 0),
            "expiring_60d_wan": beh.get("expiring_60d_wan", 0.0),
            "next_expiry_date": beh.get("next_expiry_date", ""),
            "detail_json": json.dumps(
                {
                    "q_periods": q4_list,
                    "q_cash_yi": q_cash_yi,
                    "dso": _round_opt(dso1, 1),
                    "dio": _round_opt(dio1, 1),
                    "employees": ci.get("employees"),
                    "chairman": ci.get("chairman") or "",
                },
                ensure_ascii=False,
            ),
            "updated_at": now_str,
        }
        score_single_prospect(rec, today)
        assembled.append(rec)

    print(f"[4/6] Initial full-market scoring done: {len(assembled)} non-financial A-shares", flush=True)

    # 9. Layer-2 enrichment on Top S/A candidates + ALL own-fund small-bank/broker buyers!
    if run_layer2:
        # Select top candidates (prioritize S/A non-red-flag + own-fund downshift buyers)
        def _l2_prio(r: Dict[str, Any]) -> Tuple[int, int]:
            has_down = int(bool(set((r["own_inst_tiers"] or "").split(",")) & {"小银行", "券商", "理财子"}))
            no_red = int(r["red_flags"] == "[]")
            return (no_red, (1000 if (r["has_own_fund"] and has_down) else 0) + r["total_score"])

        ranked = sorted(assembled, key=_l2_prio, reverse=True)
        l2_cands = [r for r in ranked if r["total_score"] >= 60 or r["has_own_fund"]][:layer2_limit]
        print(f"[5/6] Running Layer-2 enrichment on {len(l2_cands)} top candidates...", flush=True)

        audit_map = _fetch_fina_audit_batch(ts, [r["ts_code"] for r in l2_cands])
        cninfo_map = _cninfo_layer2_verify_batch(l2_cands, today)

        for r in l2_cands:
            ag, ares = audit_map.get(r["ts_code"], ("", ""))
            r["audit_agency"] = ag
            r["audit_result"] = ares
            r["is_big4"] = 1 if BIG4_AUDIT_PAT.search(ag) else 0
            r["audit_nonstd"] = 1 if (ares and ares != "标准无保留意见" and any(k in ares for k in ("保留", "否定", "无法表示", "强调"))) else 0

            ci_res = cninfo_map.get(r["sec_code"])
            if ci_res:
                r["credit_status"] = ci_res["credit_status"]
                r["credit_banks"] = ci_res["credit_banks"]
                r["credit_ann_url"] = ci_res["credit_ann_url"]
                r["guarantee_risk"] = ci_res["guarantee_risk"]
                r["guarantee_note"] = ci_res["guarantee_note"]
                r["refinancing_flag"] = ci_res["refinancing_flag"]
            # Re-score with Layer-2 facts incorporated!
            score_single_prospect(r, today)

    # 10. Persist to SQLite prospect_scores
    cols = [
        "sec_code", "ts_code", "sec_name", "company_name", "market", "province", "city", "industry",
        "list_date", "act_name", "act_ent_type", "ent_category", "soe_minor_pct",
        "fin_period", "parent_period", "latest_cash_yi", "trough_cash_yi", "restricted_proxy_yi",
        "hidden_cd_yi", "q4_spike_ratio", "short_debt_yi", "total_interest_debt_yi",
        "cash_short_debt_ratio", "non_interest_liab_pct", "parent_cash_yi", "parent_cash_pct",
        "parent_net_cash_yi", "ocf_2yr_pos", "ocf_latest_yi", "ocf_to_profit", "fcf_latest_yi",
        "cip_ratio_pct", "ccc_days", "dpo_days", "dpo_yoy_chg", "ccc_type",
        "bill_payable_cash_ratio", "receiv_financing_yi", "implied_yield_pct", "pure_int_net_yi",
        "debt_cost_pct", "dedt_profit_yi", "net_margin_pct", "income_elasticity_pct",
        "fin_profit_share_pct", "eff_tax_rate_pct", "has_loss_carryforward",
        "pledge_ratio_pct", "has_buyback", "audit_agency", "audit_result", "is_big4", "audit_nonstd",
        "credit_status", "credit_banks", "credit_ann_url", "guarantee_risk", "guarantee_note", "refinancing_flag",
        "has_own_fund", "only_raise_fund", "own_deal_count", "own_median_amt_wan", "own_bank_count",
        "own_inst_tiers", "own_top_insts", "own_recent_yield_pct", "own_yield_gap_bp", "own_pref_days",
        "expiring_30d_cnt", "expiring_30d_wan", "expiring_60d_cnt", "expiring_60d_wan", "next_expiry_date",
        "behavior_tag", "total_score", "grade", "s_cash", "s_flow", "s_behavior", "s_yield", "s_gov", "s_window",
        "red_flags", "soft_notes", "pitch_points", "detail_json", "updated_at",
    ]
    placeholders = ", ".join([f":{c}" for c in cols])
    col_sql = ", ".join(cols)

    with sqlite3.connect(db_path, timeout=120) as conn:
        _ensure_prospect_table(conn)
        conn.execute("DELETE FROM prospect_scores")
        conn.executemany(
            f"INSERT OR REPLACE INTO prospect_scores ({col_sql}) VALUES ({placeholders})",
            assembled,
        )
        conn.commit()

    grade_cnt = Counter(r["grade"] for r in assembled)
    summary = {
        "total_scored": len(assembled),
        "grades": dict(grade_cnt),
        "fin_period": periods["latest_q_label"],
        "elapsed_sec": round(time.time() - t0, 1),
    }
    print(f"[6/6] PROSPECT SCORING COMPLETE: {summary}", flush=True)
    return summary


def refresh_prospect_behaviors(db_path: Path = DB_PATH, today_str: Optional[str] = None) -> int:
    """
    Zero-network refresh for daily GitHub Actions / build_static.py:
    Updates behavioral & expiry columns from `records` and recomputes scores using stored Tushare snapshots.
    """
    today_dt = date.fromisoformat(today_str) if today_str else datetime.now(BJ_TZ).date()
    today_s = today_dt.isoformat()
    with sqlite3.connect(db_path, timeout=120) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_prospect_table(conn)
        rows = conn.execute("SELECT * FROM prospect_scores").fetchall()
        if not rows:
            return 0
        beh_map = _compute_behavioral_aggregates(conn, today_s)
        updates = []
        for row in rows:
            r = dict(row)
            beh = beh_map.get(r["sec_code"], {})
            r["has_own_fund"] = beh.get("has_own_fund", 0)
            r["only_raise_fund"] = beh.get("only_raise_fund", 0)
            r["own_deal_count"] = beh.get("own_deal_count", 0)
            r["own_median_amt_wan"] = beh.get("own_median_amt_wan")
            r["own_bank_count"] = beh.get("own_bank_count", 0)
            r["own_inst_tiers"] = beh.get("own_inst_tiers", "")
            r["own_top_insts"] = beh.get("own_top_insts", "")
            r["own_recent_yield_pct"] = beh.get("own_recent_yield_pct")
            r["own_yield_gap_bp"] = beh.get("own_yield_gap_bp")
            r["own_pref_days"] = beh.get("own_pref_days")
            r["expiring_30d_cnt"] = beh.get("expiring_30d_cnt", 0)
            r["expiring_30d_wan"] = beh.get("expiring_30d_wan", 0.0)
            r["expiring_60d_cnt"] = beh.get("expiring_60d_cnt", 0)
            r["expiring_60d_wan"] = beh.get("expiring_60d_wan", 0.0)
            r["next_expiry_date"] = beh.get("next_expiry_date", "")
            score_single_prospect(r, today_dt)
            updates.append((
                r["has_own_fund"], r["only_raise_fund"], r["own_deal_count"], r["own_median_amt_wan"],
                r["own_bank_count"], r["own_inst_tiers"], r["own_top_insts"], r["own_recent_yield_pct"],
                r["own_yield_gap_bp"], r["own_pref_days"], r["expiring_30d_cnt"], r["expiring_30d_wan"],
                r["expiring_60d_cnt"], r["expiring_60d_wan"], r["next_expiry_date"],
                r["behavior_tag"], r["total_score"], r["grade"],
                r["s_cash"], r["s_flow"], r["s_behavior"], r["s_yield"], r["s_gov"], r["s_window"],
                r["red_flags"], r["soft_notes"], r["pitch_points"], r["sec_code"],
            ))
        conn.executemany(
            """
            UPDATE prospect_scores SET
                has_own_fund=?, only_raise_fund=?, own_deal_count=?, own_median_amt_wan=?,
                own_bank_count=?, own_inst_tiers=?, own_top_insts=?, own_recent_yield_pct=?,
                own_yield_gap_bp=?, own_pref_days=?, expiring_30d_cnt=?, expiring_30d_wan=?,
                expiring_60d_cnt=?, expiring_60d_wan=?, next_expiry_date=?,
                behavior_tag=?, total_score=?, grade=?,
                s_cash=?, s_flow=?, s_behavior=?, s_yield=?, s_gov=?, s_window=?,
                red_flags=?, soft_notes=?, pitch_points=?
            WHERE sec_code=?
            """,
            updates,
        )
        conn.commit()
    return len(updates)


if __name__ == "__main__":
    run_full_prospect_scoring()
