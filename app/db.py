import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.config import DB_PATH
from app.normalizer import (
    RISK_LEVEL_ORDER,
    clean_text,
    compute_holding_days,
    compute_maturity_status,
    make_fingerprint,
    normalize_fund_source,
    normalize_product_key,
    normalize_risk_level,
    parse_single_date,
    products_conflict_explicit_codes,
)


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS announcements (
                announcement_id TEXT PRIMARY KEY,
                sec_code TEXT NOT NULL,
                sec_name TEXT NOT NULL,
                company_name TEXT,
                market TEXT,
                title TEXT NOT NULL,
                announce_date TEXT NOT NULL,
                pdf_url TEXT NOT NULL,
                fund_source_hint TEXT,
                ann_category TEXT,
                parse_status TEXT NOT NULL DEFAULT 'pending',
                parse_note TEXT,
                record_count INTEGER NOT NULL DEFAULT 0,
                parsed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT UNIQUE NOT NULL,
                announcement_id TEXT NOT NULL,
                sec_code TEXT NOT NULL,
                sec_name TEXT NOT NULL,
                company_name TEXT NOT NULL,
                market TEXT,
                announce_date TEXT NOT NULL,
                entrusting_party TEXT,
                record_type TEXT NOT NULL,
                maturity_status TEXT NOT NULL,
                institution_raw TEXT,
                institution_type TEXT,
                institution_main TEXT,
                branch_name TEXT,
                product_name TEXT,
                product_type TEXT,
                product_type_raw TEXT,
                risk_level TEXT DEFAULT '',
                amount_wan REAL,
                amount_raw TEXT,
                currency TEXT DEFAULT '人民币',
                yield_rate_raw TEXT,
                yield_min REAL,
                yield_max REAL,
                actual_income_wan REAL,
                actual_yield_pct REAL,
                start_date TEXT,
                end_date TEXT,
                end_date_iso TEXT,
                term_raw TEXT,
                holding_days INTEGER,
                fund_source TEXT,
                section_title TEXT,
                pdf_url TEXT NOT NULL,
                ann_title TEXT,
                parse_method TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (announcement_id) REFERENCES announcements(announcement_id)
            );

            CREATE TABLE IF NOT EXISTS companies (
                sec_code TEXT PRIMARY KEY,
                province TEXT,
                city TEXT,
                reg_address TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                date_from TEXT,
                date_to TEXT,
                total_found INTEGER DEFAULT 0,
                processed INTEGER DEFAULT 0,
                parsed_ok INTEGER DEFAULT 0,
                quota_only INTEGER DEFAULT 0,
                needs_review INTEGER DEFAULT 0,
                skipped INTEGER DEFAULT 0,
                errors INTEGER DEFAULT 0,
                records_added INTEGER DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'running',
                message TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_records_sec_code ON records(sec_code);
            CREATE INDEX IF NOT EXISTS idx_records_ann_date ON records(announce_date);
            CREATE INDEX IF NOT EXISTS idx_records_inst_main ON records(institution_main);
            CREATE INDEX IF NOT EXISTS idx_records_inst_type ON records(institution_type);
            CREATE INDEX IF NOT EXISTS idx_records_status ON records(maturity_status);
            CREATE INDEX IF NOT EXISTS idx_records_rec_type ON records(record_type);
            CREATE INDEX IF NOT EXISTS idx_records_end_iso ON records(end_date_iso);
            CREATE INDEX IF NOT EXISTS idx_records_fund_src ON records(fund_source);
            CREATE INDEX IF NOT EXISTS idx_records_ann_id ON records(announcement_id);
            CREATE INDEX IF NOT EXISTS idx_ann_status ON announcements(parse_status);
            CREATE INDEX IF NOT EXISTS idx_ann_date ON announcements(announce_date);
            """
        )
        # 安全增量迁移：为旧库自动补加 province / city / risk_level / holding_days 列及索引
        cols = {r[1] for r in conn.execute("PRAGMA table_info(records)").fetchall()}
        if "province" not in cols:
            conn.execute("ALTER TABLE records ADD COLUMN province TEXT DEFAULT ''")
        if "city" not in cols:
            conn.execute("ALTER TABLE records ADD COLUMN city TEXT DEFAULT ''")
        if "risk_level" not in cols:
            conn.execute("ALTER TABLE records ADD COLUMN risk_level TEXT DEFAULT ''")
        added_holding_days = False
        if "holding_days" not in cols:
            conn.execute("ALTER TABLE records ADD COLUMN holding_days INTEGER")
            added_holding_days = True
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_province ON records(province)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_city ON records(city)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_risk_level ON records(risk_level)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_holding_days ON records(holding_days)")
        if added_holding_days:
            hd_updates = []
            for row in conn.execute("SELECT id, start_date, end_date, end_date_iso, term_raw FROM records").fetchall():
                days, _ = compute_holding_days(row[1], row[2], row[3], row[4])
                if days is not None:
                    hd_updates.append((days, row[0]))
            if hd_updates:
                conn.executemany("UPDATE records SET holding_days = ? WHERE id = ?", hd_updates)
        try:
            from app.prospect_scorer import _ensure_prospect_table
            _ensure_prospect_table(conn)
            from app.overseas_sync import ensure_overseas_columns
            ensure_overseas_columns(conn)
        except Exception:
            pass
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_reconcile ON records(sec_code, record_type, institution_main)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_records_sec_amt ON records(sec_code, amount_wan)")
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='records_count_on_insert'"
        ).fetchone():
            conn.executescript("""
                BEGIN;
                CREATE TRIGGER IF NOT EXISTS records_count_on_insert AFTER INSERT ON records
                BEGIN
                    UPDATE announcements SET record_count = record_count + 1
                    WHERE announcement_id = NEW.announcement_id;
                END;
                CREATE TRIGGER IF NOT EXISTS records_count_on_delete AFTER DELETE ON records
                BEGIN
                    UPDATE announcements SET record_count = record_count - 1
                    WHERE announcement_id = OLD.announcement_id;
                END;
                UPDATE announcements SET record_count =
                    (SELECT COUNT(*) FROM records WHERE records.announcement_id = announcements.announcement_id);
                COMMIT;
            """)


@contextmanager
def get_conn(db_path: Path = DB_PATH):
    conn = sqlite3.connect(db_path, timeout=120)
    conn.execute("PRAGMA busy_timeout = 120000;")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_existing_announcement_ids(db_path: Path = DB_PATH, include_errors: bool = False) -> set:
    with get_conn(db_path) as conn:
        if include_errors:
            rows = conn.execute(
                "SELECT announcement_id FROM announcements WHERE parse_status IN ('parsed','quota_only','skipped','needs_review')"
            ).fetchall()
        else:
            rows = conn.execute("SELECT announcement_id FROM announcements").fetchall()
        return {r["announcement_id"] for r in rows}


def upsert_announcement(conn: sqlite3.Connection, ann: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO announcements (
            announcement_id, sec_code, sec_name, company_name, market, title,
            announce_date, pdf_url, fund_source_hint, ann_category,
            parse_status, parse_note, record_count, parsed_at
        ) VALUES (
            :announcement_id, :sec_code, :sec_name, :company_name, :market, :title,
            :announce_date, :pdf_url, :fund_source_hint, :ann_category,
            :parse_status, :parse_note,
            (SELECT COUNT(*) FROM records WHERE announcement_id = :announcement_id), :parsed_at
        )
        ON CONFLICT(announcement_id) DO UPDATE SET
            company_name=excluded.company_name,
            fund_source_hint=excluded.fund_source_hint,
            ann_category=excluded.ann_category,
            parse_status=excluded.parse_status,
            parse_note=excluded.parse_note,
            record_count=excluded.record_count,
            parsed_at=excluded.parsed_at
        """,
        ann,
    )


def _iso_days_diff(d1: str, d2: str) -> Optional[int]:
    if not d1 or not d2 or len(d1) < 10 or len(d2) < 10:
        return None
    try:
        return abs((datetime.strptime(d1[:10], "%Y-%m-%d").date() - datetime.strptime(d2[:10], "%Y-%m-%d").date()).days)
    except ValueError:
        return None


def _is_estimated_date_disp(disp: str) -> bool:
    s = (disp or "").strip()
    return s.startswith("约") or "推算" in s or not parse_single_date(s)[1]


def _dates_match_cross_ann(
    s1: str, e1_iso: str, e1_disp: str,
    s2: str, e2_iso: str, e2_disp: str,
) -> bool:
    s1, e1_iso, s2, e2_iso = (s1 or "").strip(), (e1_iso or "").strip(), (s2 or "").strip(), (e2_iso or "").strip()
    est1 = _is_estimated_date_disp(e1_disp)
    est2 = _is_estimated_date_disp(e2_disp)

    # 1. 起息日接近时仍核对到期日，推算日期沿用 ±10 天容差。
    if s1 and s2:
        ds = _iso_days_diff(s1, s2)
        if ds is None or ds > 2:
            return False
        if e1_iso and e2_iso:
            de = _iso_days_diff(e1_iso, e2_iso)
            if de is None or de > (10 if est1 or est2 else 3):
                return False
        return True

    # 2. 若至少一方缺起息日，依赖到期日比对：双方均精确则±2天；任一方为“约/推算”到期日则放宽至±10天
    if e1_iso and e2_iso:
        de = _iso_days_diff(e1_iso, e2_iso)
        if de is None:
            return False
        tol = 10 if (est1 or est2) else 2
        return de <= tol

    # 3. 均无精确日期且均为无固定期限/开放式，仅当 start_date 相同才算同笔（上面步骤1已处理），否则不误合并
    return False


def _enrich_existing_row(conn: sqlite3.Connection, target: sqlite3.Row, rec: Dict[str, Any]) -> None:
    """用更完整的字段回填库内已有同笔记录（补齐精确起息日、用精确到期日覆盖推算日、补齐分支行/机构/收益率/实际收益）"""
    updates: Dict[str, Any] = {}
    t_start = (target["start_date"] or "").strip()
    r_start = (rec.get("start_date") or "").strip()
    if not t_start and r_start:
        updates["start_date"] = r_start

    t_end_disp = (target["end_date"] or "").strip()
    t_end_iso = (target["end_date_iso"] or "").strip()
    r_end_disp = (rec.get("end_date") or "").strip()
    r_end_iso = (rec.get("end_date_iso") or "").strip()
    if r_end_iso and not _is_estimated_date_disp(r_end_disp) and _is_estimated_date_disp(t_end_disp):
        updates["end_date"] = r_end_iso
        updates["end_date_iso"] = r_end_iso

    br = (rec.get("branch_name") or "").strip()
    if br and br != "未披露" and (not target["branch_name"] or target["branch_name"] == "未披露"):
        updates["branch_name"] = br

    inst = (rec.get("institution_main") or "").strip()
    if inst and inst != "未披露" and (not target["institution_main"] or target["institution_main"] == "未披露"):
        updates["institution_main"] = inst
        updates["institution_type"] = rec.get("institution_type") or "其他"

    if not (target["yield_rate_raw"] or "").strip() and (rec.get("yield_rate_raw") or "").strip():
        updates["yield_rate_raw"] = rec["yield_rate_raw"]
        updates["yield_min"] = rec.get("yield_min")
        updates["yield_max"] = rec.get("yield_max")

    if target["record_type"] == rec.get("record_type") and target["actual_income_wan"] is None and rec.get("actual_income_wan") is not None:
        updates["actual_income_wan"] = rec["actual_income_wan"]

    if not (target["risk_level"] or "").strip() or target["risk_level"] == "未披露":
        if rec.get("risk_level") and rec["risk_level"] != "未披露":
            updates["risk_level"] = rec["risk_level"]

    if updates:
        new_start = updates.get("start_date", t_start)
        new_end_disp = updates.get("end_date", t_end_disp)
        new_end_iso = updates.get("end_date_iso", t_end_iso)
        if "start_date" in updates or "end_date" in updates or "end_date_iso" in updates:
            updates["holding_days"] = compute_holding_days(
                new_start, new_end_disp, new_end_iso, target["term_raw"] or ""
            )[0]
        if "end_date" in updates or "end_date_iso" in updates:
            updates["maturity_status"] = compute_maturity_status(
                target["record_type"], new_end_disp, new_end_iso, target["term_raw"] or ""
            )
        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(f"UPDATE records SET {set_clause} WHERE id = ?", [*updates.values(), target["id"]])


def replace_announcement_records(
    conn: sqlite3.Connection, announcement_id: str, records: List[Dict[str, Any]]
) -> int:
    conn.execute("DELETE FROM records WHERE announcement_id = ?", (announcement_id,))
    inserted = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    used_target_ids: set = set()
    used_buy_enrich_ids: set = set()

    # 若新入库的北交所记录仍携带旧代码（83/87/43），而同主体已有 920 新代码，自动归并至 920 新代码
    bse_code_cache: Dict[str, Tuple[str, str]] = {}
    for rec in records:
        rec = dict(rec)
        if rec.get("market") == "北交所" and rec.get("sec_code") and not str(rec["sec_code"]).startswith("92"):
            cname = (rec.get("company_name") or "").strip()
            if cname:
                if cname not in bse_code_cache:
                    m92 = conn.execute(
                        "SELECT sec_code, sec_name FROM announcements WHERE market='北交所' AND company_name=? AND sec_code LIKE '92%' ORDER BY announce_date DESC LIMIT 1",
                        (cname,),
                    ).fetchone()
                    bse_code_cache[cname] = (m92["sec_code"], m92["sec_name"]) if m92 else ("", "")
                nc, nn = bse_code_cache[cname]
                if nc:
                    rec["sec_code"] = nc
                    if nn:
                        rec["sec_name"] = nn
        replacement_id = None
        rec.setdefault("created_at", now)
        rec["fund_source"] = normalize_fund_source(rec.get("fund_source") or "")
        if not rec.get("risk_level"):
            rec["risk_level"] = normalize_risk_level(
                "",
                rec.get("product_type") or "",
                rec.get("product_type_raw") or "",
                rec.get("product_name") or "",
                rec.get("institution_type") or "",
                rec.get("fund_source") or "",
            )

        pm = str(rec.get("parse_method") or "")
        is_special = pm.endswith("_special")
        is_summary = pm.endswith("_summary12m") or pm == "prose_regex"
        sec_code = rec.get("sec_code") or ""
        amt = rec.get("amount_wan")
        s_dt = (rec.get("start_date") or "").strip()
        e_dt = (rec.get("end_date_iso") or "").strip()
        e_disp = (rec.get("end_date") or "").strip()
        inst = (rec.get("institution_main") or "").strip()
        rec_type = rec.get("record_type") or "本次新购"
        currency = (rec.get("currency") or "").strip() or "人民币"
        product = (rec.get("product_name") or "").strip()

        if sec_code and amt is not None:
            candidates = conn.execute(
                """
                SELECT id, announcement_id, record_type, institution_main, institution_type, branch_name,
                       product_name, start_date, end_date, end_date_iso, term_raw,
                       yield_rate_raw, yield_min, yield_max, actual_income_wan, risk_level, parse_method,
                       ann_title, entrusting_party, actual_yield_pct, institution_raw
                FROM records
                WHERE announcement_id != ?
                  AND sec_code = ?
                  AND ABS(amount_wan - ?) <= 0.05
                  AND COALESCE(NULLIF(TRIM(currency), ''), '人民币') = ?
                  AND (
                      institution_main = ?
                      OR institution_main IS NULL OR institution_main IN ('', '未披露')
                      OR ? IN ('', '未披露')
                  )
                ORDER BY id ASC
                """,
                (announcement_id, sec_code, float(amt), currency, inst, inst),
            ).fetchall()
            candidates = [
                c for c in candidates
                if not products_conflict_explicit_codes(c["product_name"], product)
            ]

            def _is_same_deal(cand: sqlite3.Row) -> bool:
                if s_dt or e_dt:
                    return _dates_match_cross_ann(
                        s_dt, e_dt, e_disp,
                        cand["start_date"], cand["end_date_iso"], cand["end_date"],
                    )
                if pm == "prose_regex" and rec_type == "本次新购":
                    return False
                # 无起止日期的12个月汇总行（如仅披露签约方+金额+期限+实际收益）：按实际收益或期限+产品名精确判重
                r_inc = rec.get("actual_income_wan")
                c_inc = cand["actual_income_wan"]
                if r_inc is not None and c_inc is not None and abs(float(r_inc) - float(c_inc)) <= 0.05:
                    return True
                r_term = (rec.get("term_raw") or "").strip()
                c_term = (cand["term_raw"] or "").strip()
                if r_term and c_term and r_term == c_term and (rec.get("product_name") or "") == (cand["product_name"] or ""):
                    return True
                return False

            if is_special or is_summary:
                # 专项、正文及滚动表只与同交易类型的记录去重。
                matched_target = None
                for cand in candidates:
                    if cand["id"] in used_target_ids:
                        continue
                    if cand["record_type"] != rec_type:
                        continue
                    if _is_same_deal(cand):
                        matched_target = cand
                        break

                if matched_target is not None:
                    used_target_ids.add(matched_target["id"])
                    _enrich_existing_row(conn, matched_target, rec)
                    continue

                # 2) 若是滚动表的“到期赎回”记录，即使库内尚无“到期赎回”，也顺手回填对应“本次新购”缺失的精确起止日/支行
                if is_summary and rec_type == "到期赎回" and (s_dt or e_dt):
                    for cand in candidates:
                        if cand["id"] in used_buy_enrich_ids or cand["record_type"] != "本次新购":
                            continue
                        if _dates_match_cross_ann(
                            s_dt, e_dt, e_disp,
                            cand["start_date"], cand["end_date_iso"], cand["end_date"],
                        ):
                            used_buy_enrich_ids.add(cand["id"])
                            _enrich_existing_row(conn, cand, rec)
                            break
            elif s_dt or e_dt:
                # 明细优先于已入库的汇总或正文；更正公告优先于同笔原披露。
                incoming_correction = "更正" in (rec.get("ann_title") or "")
                for cand in candidates:
                    if cand["id"] in used_target_ids or cand["record_type"] != rec_type:
                        continue
                    cpm = str(cand["parse_method"] or "")
                    existing_correction = "更正" in (cand["ann_title"] or "")
                    same_identity = (
                        inst not in ("", "未披露") and inst == cand["institution_main"]
                        and product not in ("", "未披露") and product == (cand["product_name"] or "").strip()
                        and (rec.get("entrusting_party") or "") == (cand["entrusting_party"] or "")
                    )
                    correction_match = (incoming_correction or existing_correction) and same_identity and (
                        (s_dt and s_dt == cand["start_date"]) or (e_dt and e_dt == cand["end_date_iso"])
                    )
                    if not (
                        cpm.endswith(("_summary12m", "_special"))
                        or (cpm == "prose_regex" and same_identity)
                        or correction_match
                    ):
                        continue
                    if _dates_match_cross_ann(
                        s_dt, e_dt, e_disp,
                        cand["start_date"], cand["end_date_iso"], cand["end_date"],
                    ):
                        if correction_match and existing_correction and not incoming_correction:
                            used_target_ids.add(cand["id"])
                            _enrich_existing_row(conn, cand, rec)
                            rec = None
                            break
                        original = dict(rec)
                        if not s_dt and (cand["start_date"] or "").strip():
                            rec["start_date"] = cand["start_date"]
                        if (cand["end_date_iso"] or "").strip() and not _is_estimated_date_disp(cand["end_date"]) and _is_estimated_date_disp(e_disp):
                            rec["end_date"] = cand["end_date_iso"]
                            rec["end_date_iso"] = cand["end_date_iso"]
                            rec["maturity_status"] = compute_maturity_status(
                                rec_type, rec["end_date"], rec["end_date_iso"], rec.get("term_raw") or ""
                            )
                        for field in ("branch_name", "institution_raw", "institution_main", "risk_level"):
                            if rec.get(field) in (None, "", "未披露") and cand[field] not in (None, "", "未披露"):
                                rec[field] = cand[field]
                                if field == "institution_main":
                                    rec["institution_type"] = cand["institution_type"]
                        for field in ("actual_income_wan", "actual_yield_pct", "yield_min", "yield_max"):
                            if rec.get(field) is None and cand[field] is not None:
                                rec[field] = cand[field]
                        if not rec.get("yield_rate_raw") and cand["yield_rate_raw"]:
                            rec["yield_rate_raw"] = cand["yield_rate_raw"]
                        if make_fingerprint(original) != make_fingerprint(rec):
                            # 表格解析已移除临时序号，由原指纹恢复本公告中的同键序号。
                            for seq in range(len(records)):
                                if make_fingerprint(dict(original, _dup_seq=seq)) == original["fingerprint"]:
                                    rec["_dup_seq"] = seq
                                    break
                            rec["fingerprint"] = make_fingerprint(rec)
                        replacement_id = cand["id"]
                        break

        if rec is None:
            continue
        rec["holding_days"] = compute_holding_days(
            rec.get("start_date"), rec.get("end_date"), rec.get("end_date_iso"), rec.get("term_raw")
        )[0]
        if replacement_id is not None:
            conn.execute("SAVEPOINT replace_summary")
            conn.execute("DELETE FROM records WHERE id = ?", (replacement_id,))
        cur = conn.execute(
            """
            INSERT INTO records (
                    fingerprint, announcement_id, sec_code, sec_name, company_name,
                    market, announce_date, entrusting_party, record_type, maturity_status,
                    institution_raw, institution_type, institution_main, branch_name,
                    product_name, product_type, product_type_raw, risk_level,
                    amount_wan, amount_raw, currency,
                    yield_rate_raw, yield_min, yield_max,
                    actual_income_wan, actual_yield_pct,
                    start_date, end_date, end_date_iso, term_raw, holding_days,
                    fund_source, section_title, pdf_url, ann_title, parse_method, created_at
                ) VALUES (
                    :fingerprint, :announcement_id, :sec_code, :sec_name, :company_name,
                    :market, :announce_date, :entrusting_party, :record_type, :maturity_status,
                    :institution_raw, :institution_type, :institution_main, :branch_name,
                    :product_name, :product_type, :product_type_raw, :risk_level,
                    :amount_wan, :amount_raw, :currency,
                    :yield_rate_raw, :yield_min, :yield_max,
                    :actual_income_wan, :actual_yield_pct,
                    :start_date, :end_date, :end_date_iso, :term_raw, :holding_days,
                    :fund_source, :section_title, :pdf_url, :ann_title, :parse_method, :created_at
            )
            ON CONFLICT(fingerprint) DO NOTHING
            """,
            rec,
        )
        if replacement_id is not None:
            if cur.rowcount:
                used_target_ids.add(replacement_id)
            else:
                conn.execute("ROLLBACK TO replace_summary")
            conn.execute("RELEASE replace_summary")
        inserted += cur.rowcount
    return inserted


def _has_explicit_end_date(display: Optional[str], iso: Optional[str]) -> bool:
    text = (display or "").strip()
    if not iso or not text.startswith(iso):
        return False
    # 日期后可有合同说明，排除系统估算标记和与 ISO 日期相连的数字。
    return re.search(r"^[0-9]|推算|[（(\s]约(?!定)", text[len(iso):]) is None


def consolidate_bse_code_migrations(db_path: Path = DB_PATH) -> Dict[str, int]:
    """
    北交所 83/87/43 -> 920 统一换码归并（幂等）：
      1) 按公司全称（兜底按证券简称）识别同一北交所主体在换码前后的旧代码 -> 920 新代码映射；
      2) 统一 records / announcements / companies 中的 sec_code 与 sec_name；
      3) 清理换码前因代码不同而遗留的跨公告重复明细（保留主明细并回填字段），确保同一笔交易不再重复计入或遗留假“存续中”。
    """
    codes_merged = 0
    rows_retagged = 0
    dups_removed = 0

    with get_conn(db_path) as conn:
        old_to_new: Dict[str, Tuple[str, str]] = {}
        # 1. 按公司全称建立 旧代码 -> (920新代码, 最新简称)
        for r in conn.execute(
            """
            SELECT company_name,
                   MAX(CASE WHEN sec_code LIKE '92%' THEN sec_code END) AS new_code,
                   GROUP_CONCAT(DISTINCT CASE WHEN sec_code NOT LIKE '92%' THEN sec_code END) AS old_codes,
                   MAX(CASE WHEN sec_code LIKE '92%' THEN sec_name END) AS new_name
            FROM (
                SELECT sec_code, sec_name, company_name FROM records WHERE market='北交所' AND company_name IS NOT NULL AND company_name != ''
                UNION
                SELECT sec_code, sec_name, company_name FROM announcements WHERE market='北交所' AND company_name IS NOT NULL AND company_name != ''
            )
            GROUP BY company_name
            HAVING new_code IS NOT NULL AND old_codes IS NOT NULL
            """
        ).fetchall():
            nc = r["new_code"]
            nn = r["new_name"] or ""
            for oc in (r["old_codes"] or "").split(","):
                oc = oc.strip()
                if oc and oc != nc:
                    old_to_new[oc] = (nc, nn)

        if not old_to_new:
            return {"codes_merged": 0, "rows_retagged": 0, "dups_removed": 0}

        codes_merged = len(old_to_new)
        affected_new_codes = sorted({v[0] for v in old_to_new.values()})

        # 2. 统一 records / announcements / companies
        for old_code, (new_code, new_name) in old_to_new.items():
            # 保护区域信息：若新代码尚未入 companies 表，先迁移旧代码区域
            old_reg = conn.execute(
                "SELECT province, city, reg_address, updated_at FROM companies WHERE sec_code = ?",
                (old_code,),
            ).fetchone()
            if old_reg:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO companies (sec_code, province, city, reg_address, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (new_code, old_reg["province"], old_reg["city"], old_reg["reg_address"], old_reg["updated_at"]),
                )
                conn.execute("DELETE FROM companies WHERE sec_code = ?", (old_code,))

            if new_name:
                cur_r = conn.execute(
                    "UPDATE records SET sec_code = ?, sec_name = ? WHERE sec_code = ?",
                    (new_code, new_name, old_code),
                )
                conn.execute(
                    "UPDATE announcements SET sec_code = ?, sec_name = ? WHERE sec_code = ?",
                    (new_code, new_name, old_code),
                )
            else:
                cur_r = conn.execute(
                    "UPDATE records SET sec_code = ? WHERE sec_code = ?",
                    (new_code, old_code),
                )
                conn.execute(
                    "UPDATE announcements SET sec_code = ? WHERE sec_code = ?",
                    (new_code, old_code),
                )
            rows_retagged += cur_r.rowcount

        # 3. 归并换码公司因跨代码产生的重复明细（严格遵守：至少一条来自 summary12m/special/prose_regex，保留主明细并回填）
        def _pm_rank(pm: str) -> int:
            s = str(pm or "")
            if s.endswith("_summary12m"):
                return 2
            if s.endswith("_special"):
                return 3
            if s == "prose_regex":
                return 4
            return 0

        touched_anns: set = set()
        for nc in affected_new_codes:
            rows = conn.execute(
                """
                SELECT id, announcement_id, announce_date, record_type, institution_main, institution_type,
                       branch_name, product_name, start_date, end_date, end_date_iso, term_raw,
                       amount_wan, currency, yield_rate_raw, yield_min, yield_max, actual_income_wan,
                       risk_level, parse_method
                FROM records
                WHERE sec_code = ?
                ORDER BY announce_date ASC, id ASC
                """,
                (nc,),
            ).fetchall()
            if len(rows) < 2:
                continue

            # 按主明细优先、公告日较早优先排序，逐一接纳；后续若与已接纳记录构成跨公告同笔重复则回填并删除
            ordered = sorted(rows, key=lambda r: (_pm_rank(r["parse_method"]), r["announce_date"] or "", r["id"]))
            kept: List[sqlite3.Row] = []
            delete_ids: List[int] = []
            for r in ordered:
                r_pm = str(r["parse_method"] or "")
                r_is_sec = r_pm.endswith(("_summary12m", "_special")) or r_pm == "prose_regex"
                r_curr = (r["currency"] or "").strip() or "人民币"
                r_inst = (r["institution_main"] or "").strip()
                r_prod = (r["product_name"] or "").strip()
                r_amt = r["amount_wan"]
                r_s = (r["start_date"] or "").strip()
                r_ei = (r["end_date_iso"] or "").strip()
                r_ed = (r["end_date"] or "").strip()

                matched_k = None
                if r_amt is not None and (r_s or r_ei):
                    for k in kept:
                        if k["announcement_id"] == r["announcement_id"]:
                            continue
                        if k["record_type"] != r["record_type"]:
                            continue
                        k_pm = str(k["parse_method"] or "")
                        k_is_sec = k_pm.endswith(("_summary12m", "_special")) or k_pm == "prose_regex"
                        # 仅当至少一方属于汇总/专项/正文表，防止误删同日两笔独立主明细
                        if not (r_is_sec or k_is_sec):
                            continue
                        k_curr = (k["currency"] or "").strip() or "人民币"
                        if k_curr != r_curr:
                            continue
                        if k["amount_wan"] is None or abs(float(k["amount_wan"]) - float(r_amt)) > 0.05:
                            continue
                        k_inst = (k["institution_main"] or "").strip()
                        if k_inst and r_inst and k_inst != "未披露" and r_inst != "未披露" and k_inst != r_inst:
                            continue
                        k_prod = (k["product_name"] or "").strip()
                        if k_prod and r_prod and k_prod != "未披露" and r_prod != "未披露" and k_prod != r_prod:
                            continue
                        if _dates_match_cross_ann(
                            r_s, r_ei, r_ed,
                            k["start_date"], k["end_date_iso"], k["end_date"],
                        ):
                            matched_k = k
                            break

                if matched_k is not None:
                    _enrich_existing_row(conn, matched_k, dict(r))
                    delete_ids.append(r["id"])
                    touched_anns.add(r["announcement_id"])
                else:
                    kept.append(r)

            if delete_ids:
                for i in range(0, len(delete_ids), 400):
                    batch = delete_ids[i : i + 400]
                    conn.execute(f"DELETE FROM records WHERE id IN ({','.join('?' * len(batch))})", batch)
                dups_removed += len(delete_ids)

        if touched_anns:
            for aid in touched_anns:
                conn.execute(
                    "UPDATE announcements SET record_count = (SELECT COUNT(*) FROM records WHERE announcement_id = ?) WHERE announcement_id = ?",
                    (aid, aid),
                )

    return {"codes_merged": codes_merged, "rows_retagged": rows_retagged, "dups_removed": dups_removed}


def refresh_maturity_statuses(db_path: Path = DB_PATH, today_str: Optional[str] = None) -> None:
    """
    0. 自动归并北交所 83/87/43 -> 920 换码公司代码并清理跨码重复明细
    1. 根据当前日期自动刷新存续中 -> 已到期
    2. 如果某笔“本次新购”在同一上市公司、主机构、金额接近且起息日/产品匹配的前提下
       已出现对应的“到期赎回”记录：
       - 若原定到期日仍在未来（> today）或实际收回日早于原到期日 >= 7 天，标记为“已提前收回”；
       - 否则标记为“已到期”。
    """
    consolidate_bse_code_migrations(db_path)
    today_str = today_str or date.today().strftime("%Y-%m-%d")
    with get_conn(db_path) as conn:
        # 保障重扫/新增明细自动继承 companies 表中已缓存的省市区域，避免区域列出现空白
        conn.execute(
            """
            UPDATE records
            SET province = COALESCE(NULLIF((SELECT c.province FROM companies c WHERE c.sec_code = records.sec_code), ''), province, ''),
                city     = COALESCE(NULLIF((SELECT c.city     FROM companies c WHERE c.sec_code = records.sec_code), ''), city, '')
            WHERE (province IS NULL OR province = '' OR province = '未知')
              AND EXISTS (
                  SELECT 1 FROM companies c
                  WHERE c.sec_code = records.sec_code AND c.province IS NOT NULL AND c.province != '' AND c.province != '未知'
              )
            """
        )
        conn.create_function("has_explicit_end_date", 2, _has_explicit_end_date, deterministic=True)
        # 已入库的旧解析结果可能把“不可随时赎回”当成了灵活赎回。
        denied_flex = conn.execute(
            """SELECT id, record_type, end_date, end_date_iso, term_raw FROM records
               WHERE record_type = '本次新购' AND maturity_status = '随时可转让/赎回'
                 AND (term_raw LIKE '%不可随时赎回%' OR end_date LIKE '%不可随时赎回%')"""
        ).fetchall()
        today = date.fromisoformat(today_str)
        for row in denied_flex:
            state = compute_maturity_status(
                row["record_type"], (row["end_date"] or "").replace("不可随时赎回", ""),
                row["end_date_iso"], (row["term_raw"] or "").replace("不可随时赎回", ""), today,
            )
            conn.execute("UPDATE records SET maturity_status = ? WHERE id = ?", (state, row["id"]))
        # Step 1: Date-based maturity refresh
        conn.execute(
            """
            UPDATE records
            SET maturity_status = '已到期'
            WHERE record_type = '本次新购'
              AND (
                  maturity_status IN ('存续中', '未知')
                  OR (
                      maturity_status = '随时可转让/赎回'
                      AND has_explicit_end_date(end_date, end_date_iso)
                      AND SUBSTR(end_date_iso, 1, 4) != '0000'
                      AND DATE(end_date_iso, '+0 days') = end_date_iso
                  )
              )
              AND end_date_iso IS NOT NULL
              AND end_date_iso != ''
              AND end_date_iso <= ?
            """,
            (today_str,),
        )
        conn.execute(
            """
            UPDATE records
            SET maturity_status = '存续中'
            WHERE record_type = '本次新购'
              AND maturity_status IN ('已到期', '已提前收回')
              AND end_date_iso IS NOT NULL
              AND end_date_iso != ''
              AND end_date_iso > ?
            """,
            (today_str,),
        )
        # Step 2: Cross-match redeemed records to mark matching purchase records as 已提前收回 / 已到期
        # 严格校验：
        # 1) 赎回公告必须严格晚于购买公告（r2.announce_date > records.announce_date），杜绝“同一份到期赎回并继续购买公告”把刚新买的2027年产品误判为已到期
        # 2) 若双方均有起息日，必须起息日完全一致且到期日不冲突
        # 3) 若缺起息日，仅当产品名称含具体期号/编码数字（排除“人民币结构性存款产品”这类通用名）且到期日在赎回公告之前/附近才匹配
        pairs = conn.execute(
            """
            SELECT records.id AS buy_id, r2.id AS redeem_id,
                   records.end_date_iso AS buy_end_iso,
                   r2.end_date_iso AS redeem_end_iso
            FROM records JOIN records r2
                  WHERE r2.record_type = '到期赎回'
                    AND records.record_type = '本次新购'
                    AND r2.sec_code = records.sec_code
                    AND r2.institution_main = records.institution_main
                    AND COALESCE(NULLIF(TRIM(r2.currency), ''), '人民币') =
                        COALESCE(NULLIF(TRIM(records.currency), ''), '人民币')
                    AND (TRIM(COALESCE(records.product_name, '')) IN ('', '未披露')
                         OR TRIM(COALESCE(r2.product_name, '')) IN ('', '未披露')
                         OR TRIM(records.product_name) = TRIM(r2.product_name))
                    AND r2.announce_date > records.announce_date
                    AND (
                        (
                            records.start_date IS NOT NULL AND records.start_date != ''
                            AND r2.start_date IS NOT NULL AND r2.start_date != ''
                            AND r2.start_date = records.start_date
                            AND (
                                records.end_date_iso IS NULL OR records.end_date_iso = ''
                                OR r2.end_date_iso IS NULL OR r2.end_date_iso = ''
                                OR r2.end_date_iso = records.end_date_iso
                                OR (
                                    r2.product_name = records.product_name
                                    AND r2.product_name NOT IN ('', '未披露')
                                    AND r2.end_date = r2.end_date_iso
                                    AND r2.end_date_iso >= records.start_date
                                    AND r2.end_date_iso < records.end_date_iso
                                    AND r2.end_date_iso <= r2.announce_date
                                    AND r2.announce_date <= ?
                                )
                            )
                        )
                        OR (
                            (records.start_date IS NULL OR records.start_date = '' OR r2.start_date IS NULL OR r2.start_date = '')
                            AND records.product_name IS NOT NULL AND LENGTH(records.product_name) >= 12
                            AND records.product_name GLOB '*[0-9][0-9][0-9]*'
                            AND r2.product_name = records.product_name
                            AND r2.end_date_iso BETWEEN records.announce_date AND r2.announce_date
                            AND (records.end_date_iso IS NULL OR records.end_date_iso = ''
                                 OR records.end_date_iso = r2.end_date_iso)
                        )
                    )
                    AND r2.announce_date <= ?
                    AND (
                        records.amount_wan IS NULL OR r2.amount_wan IS NULL
                        OR ABS(records.amount_wan - r2.amount_wan) <= MAX(1.0, records.amount_wan * 0.02)
                    )
            ORDER BY
                CASE WHEN records.product_name = r2.product_name AND records.product_name NOT IN ('', '未披露') THEN 0 ELSE 1 END,
                CASE WHEN records.entrusting_party = r2.entrusting_party THEN 0 ELSE 1 END,
                ABS(records.amount_wan - r2.amount_wan) NULLS LAST,
                r2.announce_date, r2.id, records.id
            """,
            (today_str, today_str),
        ).fetchall()
        buys, redeems = set(), set()
        early_ids: List[int] = []
        matured_ids: List[int] = []
        for pair in pairs:
            buy_id, redeem_id = pair["buy_id"], pair["redeem_id"]
            if buy_id not in buys and redeem_id not in redeems:
                buys.add(buy_id)
                redeems.add(redeem_id)
                b_end = (pair["buy_end_iso"] or "").strip()
                r_end = (pair["redeem_end_iso"] or "").strip()
                is_early = False
                if b_end and b_end > today_str:
                    is_early = True
                elif b_end and r_end and len(b_end) == 10 and len(r_end) == 10 and r_end < b_end:
                    try:
                        if (date.fromisoformat(b_end) - date.fromisoformat(r_end)).days >= 7:
                            is_early = True
                    except ValueError:
                        pass
                if is_early:
                    early_ids.append(buy_id)
                else:
                    matured_ids.append(buy_id)
        if matured_ids:
            conn.executemany("UPDATE records SET maturity_status = '已到期' WHERE id = ?", ((i,) for i in matured_ids))
        if early_ids:
            conn.executemany("UPDATE records SET maturity_status = '已提前收回' WHERE id = ?", ((i,) for i in early_ids))


def deduplicate_and_normalize_records(db_path: Path = DB_PATH) -> Dict[str, int]:
    """
    全库幂等清洗（同步后自动执行）：
      1) 资金来源严格归一化为 5 个标准值（自有资金 / 募集资金 / 超募资金 / 募集与自有混合 / 未注明）；
      2) 同公告日硬去重（定死规则：同公司 + 同机构 + 同金额 + 同起止日 + 同公告日只留信息最完整的一条，
         仅对明确标注了不同产品代码/期号的分笔产品予以保留）；
      3) 跨公告精确日期去重（同公司 + 同交易类型 + 同机构 + 同金额 + 同起息日 + 同精确到期日，无冲突产品编码时只留一条主记录并回填缺失字段）。
    """
    fund_updated = 0
    same_date_removed = 0
    cross_ann_removed = 0

    def _pm_prio(pm: str) -> int:
        s = str(pm or "")
        if s == "prose_regex":
            return 3
        if s.endswith("_summary12m"):
            return 2
        if s.endswith("_special"):
            return 1
        return 0

    def _row_richness(r: sqlite3.Row, prefer_redeem: bool = False) -> Tuple[int, int, int, int, int, int]:
        is_red = (1 if r["record_type"] == "到期赎回" else 0) if prefer_redeem else 0
        is_corr = 1 if ("更正" in (r["ann_title"] or "")) else 0
        pm_rank = -_pm_prio(r["parse_method"] or "")
        info_cnt = (
            (1 if r["actual_income_wan"] is not None else 0)
            + (1 if (r["branch_name"] and r["branch_name"] != "未披露") else 0)
            + (1 if (r["yield_rate_raw"] or "").strip() else 0)
            + (1 if (r["risk_level"] and r["risk_level"] != "未披露") else 0)
            + (1 if (r["end_date_iso"] or "").strip() else 0)
        )
        return (is_red, is_corr, pm_rank, info_cnt, len(r["product_name"] or ""), -int(r["id"]))

    def _cluster_and_dedup(
        conn: sqlite3.Connection,
        rows_in: List[sqlite3.Row],
        require_exact_prod_when_dateless: bool,
        prefer_redeem: bool,
    ) -> Tuple[int, set]:
        removed = 0
        touched_anns: set = set()
        # 将当前桶内可归并的记录聚类
        clusters: List[List[sqlite3.Row]] = []
        for row in rows_in:
            s_dt = (row["start_date"] or "").strip()
            e_eff = (row["end_date_iso"] or row["end_date"] or "").strip()
            placed = False
            for cl in clusters:
                rep = cl[0]
                if require_exact_prod_when_dateless and not s_dt and not e_eff:
                    if normalize_product_key(rep["product_name"]) != normalize_product_key(row["product_name"]):
                        continue
                    if (
                        rep["actual_income_wan"] is not None
                        and row["actual_income_wan"] is not None
                        and abs(float(rep["actual_income_wan"]) - float(row["actual_income_wan"])) > 0.05
                    ):
                        continue
                else:
                    if products_conflict_explicit_codes(rep["product_name"], row["product_name"]):
                        continue
                cl.append(row)
                placed = True
                break
            if not placed:
                clusters.append([row])

        for cl in clusters:
            if len(cl) <= 1:
                continue
            cl.sort(key=lambda x: _row_richness(x, prefer_redeem=prefer_redeem), reverse=True)
            winner = cl[0]
            losers = cl[1:]
            # 将 losers 中的高完整度字段回填到 winner
            for loser in losers:
                _enrich_existing_row(conn, winner, dict(loser))
                conn.execute("DELETE FROM records WHERE id = ?", (loser["id"],))
                touched_anns.add(loser["announcement_id"])
                removed += 1
            touched_anns.add(winner["announcement_id"])
        return removed, touched_anns

    with get_conn(db_path) as conn:
        # 1. 资金来源严格归一化（records + announcements）
        legacy_map = [
            ("自有资金", ("闲置自有资金", "自有闲置资金", "暂时闲置自有资金", "自筹资金", "闲置自筹资金")),
            ("募集资金", ("闲置募集资金", "暂时闲置募集资金", "可转债募集资金", "定增募集资金")),
            ("超募资金", ("闲置超募资金", "暂时闲置超募资金")),
            ("募集与自有混合", ("募集+自有资金", "募集 + 自有资金", "募集及自有资金", "自有及募集资金", "自有+募集资金")),
        ]
        for std_val, old_vals in legacy_map:
            ph = ",".join(["?"] * len(old_vals))
            cur = conn.execute(
                f"UPDATE records SET fund_source = ? WHERE fund_source IN ({ph})",
                (std_val, *old_vals),
            )
            fund_updated += cur.rowcount
            conn.execute(
                f"UPDATE announcements SET fund_source_hint = ? WHERE fund_source_hint IN ({ph})",
                (std_val, *old_vals),
            )
        # 兜底扫描任何非常规写法
        for r in conn.execute(
            "SELECT DISTINCT fund_source FROM records WHERE fund_source NOT IN ('自有资金','募集资金','超募资金','募集与自有混合','未注明')"
        ).fetchall():
            raw_fs = r["fund_source"]
            norm_fs = normalize_fund_source(raw_fs or "")
            cur = conn.execute(
                "UPDATE records SET fund_source = ? WHERE COALESCE(fund_source, '') = ?",
                (norm_fs, raw_fs or ""),
            )
            fund_updated += cur.rowcount

        all_touched_anns: set = set()

        # 2. 同公告日硬去重：同公司 + 同机构 + 同金额 + 同起止日 + 同公告日
        dup_keys_same_day = conn.execute(
            """
            SELECT sec_code,
                   TRIM(COALESCE(institution_main, '')) AS inst_k,
                   ROUND(COALESCE(amount_wan, 0), 2) AS amt_k,
                   COALESCE(NULLIF(TRIM(currency), ''), '人民币') AS curr_k,
                   TRIM(COALESCE(start_date, '')) AS s_k,
                   TRIM(COALESCE(NULLIF(end_date_iso, ''), end_date, '')) AS e_k,
                   TRIM(COALESCE(announce_date, '')) AS ad_k
            FROM records
            GROUP BY sec_code, inst_k, amt_k, curr_k, s_k, e_k, ad_k
            HAVING COUNT(*) > 1
            """
        ).fetchall()
        for dk in dup_keys_same_day:
            grp = conn.execute(
                """
                SELECT * FROM records
                WHERE sec_code = ?
                  AND TRIM(COALESCE(institution_main, '')) = ?
                  AND ROUND(COALESCE(amount_wan, 0), 2) = ?
                  AND COALESCE(NULLIF(TRIM(currency), ''), '人民币') = ?
                  AND TRIM(COALESCE(start_date, '')) = ?
                  AND TRIM(COALESCE(NULLIF(end_date_iso, ''), end_date, '')) = ?
                  AND TRIM(COALESCE(announce_date, '')) = ?
                ORDER BY id ASC
                """,
                (dk["sec_code"], dk["inst_k"], dk["amt_k"], dk["curr_k"], dk["s_k"], dk["e_k"], dk["ad_k"]),
            ).fetchall()
            rem, t_anns = _cluster_and_dedup(
                conn, grp, require_exact_prod_when_dateless=True, prefer_redeem=True
            )
            same_date_removed += rem
            all_touched_anns.update(t_anns)

        # 3. 跨公告精确日期去重（同公司 + 同交易类型 + 同机构 + 同金额 + 同起息日 + 同精确到期日，跨不同公告日）
        dup_keys_cross = conn.execute(
            """
            SELECT sec_code,
                   record_type,
                   TRIM(COALESCE(institution_main, '')) AS inst_k,
                   ROUND(COALESCE(amount_wan, 0), 2) AS amt_k,
                   COALESCE(NULLIF(TRIM(currency), ''), '人民币') AS curr_k,
                   TRIM(start_date) AS s_k,
                   TRIM(end_date_iso) AS e_k
            FROM records
            WHERE TRIM(COALESCE(start_date, '')) != ''
              AND TRIM(COALESCE(end_date_iso, '')) != ''
            GROUP BY sec_code, record_type, inst_k, amt_k, curr_k, s_k, e_k
            HAVING COUNT(DISTINCT announcement_id) > 1
            """
        ).fetchall()
        for dk in dup_keys_cross:
            grp = conn.execute(
                """
                SELECT * FROM records
                WHERE sec_code = ?
                  AND record_type = ?
                  AND TRIM(COALESCE(institution_main, '')) = ?
                  AND ROUND(COALESCE(amount_wan, 0), 2) = ?
                  AND COALESCE(NULLIF(TRIM(currency), ''), '人民币') = ?
                  AND TRIM(start_date) = ?
                  AND TRIM(end_date_iso) = ?
                ORDER BY announce_date ASC, id ASC
                """,
                (dk["sec_code"], dk["record_type"], dk["inst_k"], dk["amt_k"], dk["curr_k"], dk["s_k"], dk["e_k"]),
            ).fetchall()
            rem, t_anns = _cluster_and_dedup(
                conn, grp, require_exact_prod_when_dateless=False, prefer_redeem=False
            )
            cross_ann_removed += rem
            all_touched_anns.update(t_anns)

        for aid in all_touched_anns:
            conn.execute(
                "UPDATE announcements SET record_count = (SELECT COUNT(*) FROM records WHERE announcement_id = ?) WHERE announcement_id = ?",
                (aid, aid),
            )

    return {
        "fund_updated": fund_updated,
        "same_date_removed": same_date_removed,
        "cross_ann_removed": cross_ann_removed,
    }


def _contains_pattern(value: str) -> str:
    literal = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{literal}%"


def build_where_clause(filters: Dict[str, Any]) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []

    q = (filters.get("q") or "").strip()
    if q:
        search_columns = (
            "company_name", "sec_name", "sec_code", "province", "city",
            "institution_main", "branch_name", "institution_raw", "product_name",
        )
        clauses.append("(" + " OR ".join(f"{col} LIKE ? ESCAPE '\\'" for col in search_columns) + ")")
        params.extend([_contains_pattern(q)] * len(search_columns))

    for col, key in [
        ("market", "market"),
        ("province", "province"),
        ("city", "city"),
        ("record_type", "record_type"),
        ("institution_type", "institution_type"),
        ("institution_main", "institution_main"),
        ("product_type", "product_type"),
        ("sec_code", "sec_code"),
    ]:
        val = (filters.get(key) or "").strip()
        if val:
            clauses.append(f"{col} = ?")
            params.append(val)

    fund_src = (filters.get("fund_source") or "").strip()
    if fund_src:
        if fund_src == "__OWN_ALL__":
            clauses.append("fund_source IN ('自有资金', '募集与自有混合')")
        elif fund_src == "__RAISE_ALL__":
            clauses.append("fund_source IN ('募集资金', '超募资金', '募集与自有混合')")
        else:
            clauses.append("fund_source = ?")
            params.append(fund_src)

    risk = (filters.get("risk_level") or "").strip()
    if risk:
        clauses.append("COALESCE(NULLIF(risk_level, ''), '未披露') = ?")
        params.append(risk)

    sec_codes_raw = (filters.get("sec_codes") or "").strip()
    if sec_codes_raw:
        if sec_codes_raw == "__NONE__":
            clauses.append("1 = 0")
        else:
            codes = [c.strip() for c in sec_codes_raw.split(",") if c.strip()]
            if codes:
                placeholders = ",".join(["?"] * len(codes))
                clauses.append(f"sec_code IN ({placeholders})")
                params.extend(codes)
            else:
                clauses.append("1 = 0")

    branch = (filters.get("branch_name") or "").strip()
    if branch:
        if branch == "__HAS_BRANCH__":
            clauses.append("branch_name IS NOT NULL AND branch_name != '' AND branch_name != '未披露'")
        else:
            clauses.append("branch_name LIKE ? ESCAPE '\\'")
            params.append(_contains_pattern(branch))

    status = (filters.get("maturity_status") or "").strip()
    if status:
        if status == "已到期合集":
            clauses.append("maturity_status IN ('已到期', '已提前收回', '已到期赎回')")
        elif status == "即将30天到期":
            today_str = date.today().strftime("%Y-%m-%d")
            from datetime import timedelta
            plus30 = (date.today() + timedelta(days=30)).strftime("%Y-%m-%d")
            clauses.append(
                "record_type = '本次新购' AND maturity_status = '存续中' AND end_date_iso >= ? AND end_date_iso <= ?"
            )
            params.extend([today_str, plus30])
        elif status == "即将7天到期":
            today_str = date.today().strftime("%Y-%m-%d")
            from datetime import timedelta
            plus7 = (date.today() + timedelta(days=7)).strftime("%Y-%m-%d")
            clauses.append(
                "record_type = '本次新购' AND maturity_status = '存续中' AND end_date_iso >= ? AND end_date_iso <= ?"
            )
            params.extend([today_str, plus7])
        else:
            clauses.append("maturity_status = ?")
            params.append(status)

    if filters.get("min_amount") is not None and str(filters.get("min_amount")).strip() != "":
        clauses.append("amount_wan >= ?")
        params.append(float(filters["min_amount"]))
    if filters.get("max_amount") is not None and str(filters.get("max_amount")).strip() != "":
        clauses.append("amount_wan <= ?")
        params.append(float(filters["max_amount"]))

    if filters.get("min_yield") is not None and str(filters.get("min_yield")).strip() != "":
        clauses.append("COALESCE(yield_max, yield_min) >= ?")
        params.append(float(filters["min_yield"]))
    if filters.get("max_yield") is not None and str(filters.get("max_yield")).strip() != "":
        clauses.append("COALESCE(yield_min, yield_max) <= ?")
        params.append(float(filters["max_yield"]))

    for col, key, op in [
        ("announce_date", "ann_from", ">="),
        ("announce_date", "ann_to", "<="),
        ("start_date", "start_from", ">="),
        ("start_date", "start_to", "<="),
        ("end_date_iso", "end_from", ">="),
        ("end_date_iso", "end_to", "<="),
    ]:
        val = (filters.get(key) or "").strip()
        if val:
            clauses.append(f"NULLIF({col}, '') {op} ?")
            params.append(val)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


ALLOWED_SORT_COLS = {
    "announce_date": "announce_date",
    "amount_wan": "amount_wan",
    "holding_days": "holding_days",
    "yield_max": "COALESCE(yield_max, yield_min)",
    "yield_min": "COALESCE(yield_min, yield_max)",
    "actual_income_wan": "actual_income_wan",
    "start_date": "start_date",
    "end_date_iso": "end_date_iso",
    "company_name": "company_name",
    "province": "province",
    "record_type": "record_type",
    "maturity_status": "maturity_status",
    "institution_main": "institution_main",
    "branch_name": "branch_name",
    "product_type": "product_type",
    "risk_level": "risk_level",
    "fund_source": "fund_source",
    "id": "id",
}


def _build_order_sql(sort_by: str, sort_dir: str) -> str:
    col = sort_by if sort_by in ALLOWED_SORT_COLS else "announce_date"
    d = "ASC" if str(sort_dir).lower() == "asc" else "DESC"
    if col == "id":
        return f"ORDER BY id {d}"
    if col == "risk_level":
        rank_expr = (
            "CASE risk_level "
            "WHEN 'R1(低风险)' THEN 1 "
            "WHEN 'R2(中低风险)' THEN 2 "
            "WHEN 'R3(中风险)' THEN 3 "
            "WHEN 'R4(中高风险)' THEN 4 "
            "WHEN 'R5(高风险)' THEN 5 "
            "ELSE 99 END"
        )
        return f"ORDER BY (CASE WHEN risk_level IS NULL OR risk_level = '' OR risk_level = '未披露' THEN 1 ELSE 0 END) ASC, {rank_expr} {d}, id DESC"
    if col == "actual_income_wan":
        return f"ORDER BY (CASE WHEN actual_income_wan IS NULL THEN 1 ELSE 0 END) ASC, actual_income_wan {d}, id DESC"
    if col == "amount_wan":
        return f"ORDER BY (CASE WHEN amount_wan IS NULL THEN 1 ELSE 0 END) ASC, amount_wan {d}, id DESC"
    if col == "holding_days":
        return f"ORDER BY (CASE WHEN holding_days IS NULL THEN 1 ELSE 0 END) ASC, holding_days {d}, id DESC"
    if col == "yield_max":
        expr = "COALESCE(yield_max, yield_min)"
        return f"ORDER BY (CASE WHEN {expr} IS NULL THEN 1 ELSE 0 END) ASC, {expr} {d}, id DESC"
    if col == "yield_min":
        expr = "COALESCE(yield_min, yield_max)"
        return f"ORDER BY (CASE WHEN {expr} IS NULL THEN 1 ELSE 0 END) ASC, {expr} {d}, id DESC"
    if col == "province":
        return f"ORDER BY (CASE WHEN province IS NULL OR province = '' OR province = '未知' THEN 1 ELSE 0 END) ASC, province {d}, city {d}, id DESC"
    if col == "branch_name":
        return f"ORDER BY (CASE WHEN branch_name IS NULL OR branch_name = '' OR branch_name = '未披露' THEN 1 ELSE 0 END) ASC, branch_name {d}, id DESC"
    if col == "institution_main":
        return f"ORDER BY (CASE WHEN institution_main IS NULL OR institution_main = '' OR institution_main = '未披露' THEN 1 ELSE 0 END) ASC, institution_main {d}, id DESC"
    if col == "product_type":
        return f"ORDER BY (CASE WHEN product_type IS NULL OR product_type = '' THEN 1 ELSE 0 END) ASC, product_type {d}, product_name {d}, id DESC"
    if col == "fund_source":
        return f"ORDER BY (CASE WHEN fund_source IS NULL OR fund_source = '' OR fund_source = '未注明' THEN 1 ELSE 0 END) ASC, fund_source {d}, id DESC"
    if col in ("start_date", "end_date_iso"):
        return (
            f"ORDER BY (CASE WHEN {col} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' THEN 0 ELSE 1 END) ASC, "
            f"{col} {d}, id DESC"
        )
    return f"ORDER BY (CASE WHEN {col} IS NULL OR {col} = '' THEN 1 ELSE 0 END) ASC, {col} {d}, id DESC"


def query_records(
    filters: Dict[str, Any],
    sort_by: str = "announce_date",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 50,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    where_sql, params = build_where_clause(filters)
    order_sql = _build_order_sql(sort_by, sort_dir)
    record_select = """SELECT records.*,
            (SELECT parse_status FROM announcements WHERE announcement_id = records.announcement_id) AS source_parse_status
            FROM records"""

    with get_conn(db_path) as conn:
        summary_row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN currency = '人民币' OR currency IS NULL OR currency = '' THEN amount_wan ELSE 0 END), 0) AS total_amount_wan,
                COUNT(CASE WHEN currency IS NOT NULL AND currency != '' AND currency != '人民币' THEN 1 END) AS foreign_count,
                COUNT(DISTINCT sec_code) AS unique_companies,
                COUNT(DISTINCT CASE WHEN TRIM(institution_main) NOT IN ('', '未披露') THEN TRIM(institution_main) END) AS unique_institutions,
                AVG(COALESCE(yield_max, yield_min)) AS avg_yield_max
            FROM records
            {where_sql}
            """,
            params,
        ).fetchone()
        foreign_breakdown = ""
        if (summary_row["foreign_count"] or 0) > 0:
            fc_where = (f"{where_sql} AND " if where_sql else "WHERE ") + "currency IS NOT NULL AND currency != '' AND currency != '人民币'"
            fc_rows = conn.execute(
                f"SELECT currency, COUNT(*) c FROM records {fc_where} GROUP BY currency ORDER BY c DESC",
                params,
            ).fetchall()
            foreign_breakdown = " · ".join(f"{r['currency']} {r['c']}笔" for r in fc_rows)

        offset = max(0, (page - 1) * page_size)
        if page_size > 0:
            rows = conn.execute(
                f"{record_select} {where_sql} {order_sql} LIMIT ? OFFSET ?",
                params + [page_size, offset],
            ).fetchall()
        else:
            rows = conn.execute(
                f"{record_select} {where_sql} {order_sql}",
                params,
            ).fetchall()

        return {
            "total": summary_row["total"],
            "total_amount_wan": round(summary_row["total_amount_wan"] or 0.0, 2),
            "foreign_count": summary_row["foreign_count"] or 0,
            "foreign_breakdown": foreign_breakdown,
            "unique_companies": summary_row["unique_companies"],
            "unique_institutions": summary_row["unique_institutions"],
            "avg_yield_max": round(summary_row["avg_yield_max"], 2) if summary_row["avg_yield_max"] is not None else None,
            "items": [dict(r) for r in rows],
        }


def get_overview_stats(db_path: Path = DB_PATH, today_str: Optional[str] = None) -> Dict[str, Any]:
    from datetime import timedelta
    base_day = date.fromisoformat(today_str) if today_str else date.today()
    today_str = base_day.strftime("%Y-%m-%d")
    plus30 = (base_day + timedelta(days=30)).strftime("%Y-%m-%d")

    with get_conn(db_path) as conn:
        rec_stats = dict(
            conn.execute(
                """
                SELECT
                    COUNT(*) AS total_records,
                    COUNT(CASE WHEN record_type = '本次新购' THEN 1 END) AS buy_records,
                    COUNT(CASE WHEN record_type = '到期赎回' THEN 1 END) AS redeem_records,
                    COUNT(CASE WHEN maturity_status = '存续中' THEN 1 END) AS active_records,
                    COUNT(CASE WHEN maturity_status IN ('已到期', '已提前收回', '已到期赎回') THEN 1 END) AS matured_records,
                    COUNT(CASE WHEN maturity_status = '随时可转让/赎回' THEN 1 END) AS flexible_records,
                    COUNT(CASE WHEN maturity_status = '未知' OR maturity_status IS NULL OR maturity_status = '' THEN 1 END) AS unknown_records,
                    COUNT(CASE WHEN currency IS NOT NULL AND currency != '' AND currency != '人民币' THEN 1 END) AS foreign_currency_records,
                    COUNT(CASE WHEN record_type = '本次新购' AND maturity_status = '存续中' AND end_date_iso >= ? AND end_date_iso <= ? THEN 1 END) AS expiring_30d_count,
                    COALESCE(SUM(CASE WHEN record_type = '本次新购' AND maturity_status = '存续中' AND end_date_iso >= ? AND end_date_iso <= ? AND (currency IN ('人民币', '') OR currency IS NULL) THEN amount_wan ELSE 0 END), 0) AS expiring_30d_amount_wan,
                    COALESCE(SUM(CASE WHEN record_type = '本次新购' AND (currency IN ('人民币', '') OR currency IS NULL) THEN amount_wan ELSE 0 END), 0) AS total_buy_amount_wan,
                    COALESCE(SUM(CASE WHEN record_type = '到期赎回' AND (currency IN ('人民币', '') OR currency IS NULL) THEN amount_wan ELSE 0 END), 0) AS total_redeem_amount_wan,
                    COUNT(DISTINCT sec_code) AS unique_companies,
                    COUNT(DISTINCT CASE WHEN TRIM(institution_main) NOT IN ('', '未披露') THEN TRIM(institution_main) END) AS unique_institutions,
                    MIN(announce_date) AS min_date,
                    MAX(announce_date) AS max_date
                FROM records
                """,
                (today_str, plus30, today_str, plus30),
            ).fetchone()
        )
        ann_stats = dict(
            conn.execute(
                """
                SELECT
                    COUNT(*) AS total_announcements,
                    COUNT(CASE WHEN parse_status = 'parsed' THEN 1 END) AS parsed_announcements,
                    COUNT(CASE WHEN parse_status = 'quota_only' THEN 1 END) AS quota_only_announcements,
                    COUNT(CASE WHEN parse_status = 'needs_review' THEN 1 END) AS needs_review_announcements,
                    COUNT(CASE WHEN parse_status = 'skipped' THEN 1 END) AS skipped_announcements,
                    COUNT(CASE WHEN parse_status = 'error' THEN 1 END) AS error_announcements
                FROM announcements
                """
            ).fetchone()
        )
        last_sync = conn.execute(
            "SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prospect_summary: Optional[Dict[str, Any]] = None
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prospect_scores'").fetchone():
            pcols = {r[1] for r in conn.execute("PRAGMA table_info(prospect_scores)").fetchall()}
            has_ov = "exchange_region" in pcols and "is_primary_listing" in pcols
            exch_expr = "COALESCE(NULLIF(exchange_region, ''), 'A股')" if has_ov else "'A股'"
            prim_expr = "COALESCE(is_primary_listing, 1)" if has_ov else "1"
            no_red = "(red_flags IS NULL OR red_flags = '' OR red_flags = '[]')"
            prow = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS raw_total,
                    SUM(CASE WHEN {prim_expr} = 1 THEN 1 ELSE 0 END) AS total,
                    SUM(CASE WHEN {prim_expr} = 0 THEN 1 ELSE 0 END) AS dual_cnt,
                    SUM(CASE WHEN {exch_expr} = 'A股' THEN 1 ELSE 0 END) AS a_cnt,
                    SUM(CASE WHEN {exch_expr} = '港股' THEN 1 ELSE 0 END) AS hk_cnt,
                    SUM(CASE WHEN {exch_expr} = '美股' THEN 1 ELSE 0 END) AS us_cnt,
                    SUM(CASE WHEN {exch_expr} = '新交所' THEN 1 ELSE 0 END) AS sg_cnt,
                    SUM(CASE WHEN {exch_expr} != 'A股' AND {prim_expr} = 1 THEN 1 ELSE 0 END) AS overseas_primary_cnt,
                    SUM(CASE WHEN has_own_fund = 1 THEN 1 ELSE 0 END) AS own_fund_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND ocf_latest_yi > 0 THEN 1 ELSE 0 END) AS own_ocf_pos_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND ocf_latest_yi > 0 AND ocf_2yr_pos = 1 THEN 1 ELSE 0 END) AS own_ocf_2yr_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND ent_category = '民营企业' THEN 1 ELSE 0 END) AS own_priv_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND cash_short_debt_ratio >= 2 THEN 1 ELSE 0 END) AS own_cs2_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND COALESCE(expiring_60d_cnt, 0) > 0 THEN 1 ELSE 0 END) AS own_exp60_cnt,
                    SUM(CASE WHEN has_own_fund = 1 AND {no_red} THEN 1 ELSE 0 END) AS own_no_rf_cnt,
                    SUM(CASE WHEN {prim_expr} = 1 AND ocf_latest_yi > 0 THEN 1 ELSE 0 END) AS all_ocf_pos_cnt,
                    SUM(CASE WHEN {prim_expr} = 1 AND ocf_latest_yi > 0 AND ocf_2yr_pos = 1 THEN 1 ELSE 0 END) AS all_ocf_2yr_cnt,
                    MAX(CASE WHEN {exch_expr} = 'A股' THEN fin_period ELSE '' END) AS fin_period,
                    MAX(updated_at) AS updated_at
                FROM prospect_scores
                WHERE ocf_latest_yi IS NOT NULL OR latest_cash_yi >= 0.25 OR trough_cash_yi >= 0.25 OR has_own_fund = 1 OR only_raise_fund = 1
                """
            ).fetchone()
            if prow and (prow["total"] or 0) > 0:
                prospect_summary = {
                    "total": int(prow["total"] or 0),
                    "raw_total": int(prow["raw_total"] or 0),
                    "dual_cnt": int(prow["dual_cnt"] or 0),
                    "a_cnt": int(prow["a_cnt"] or 0),
                    "hk_cnt": int(prow["hk_cnt"] or 0),
                    "us_cnt": int(prow["us_cnt"] or 0),
                    "sg_cnt": int(prow["sg_cnt"] or 0),
                    "overseas_primary_cnt": int(prow["overseas_primary_cnt"] or 0),
                    "own_fund_cnt": int(prow["own_fund_cnt"] or 0),
                    "own_ocf_pos_cnt": int(prow["own_ocf_pos_cnt"] or 0),
                    "own_ocf_2yr_cnt": int(prow["own_ocf_2yr_cnt"] or 0),
                    "own_priv_cnt": int(prow["own_priv_cnt"] or 0),
                    "own_cs2_cnt": int(prow["own_cs2_cnt"] or 0),
                    "own_exp60_cnt": int(prow["own_exp60_cnt"] or 0),
                    "own_no_rf_cnt": int(prow["own_no_rf_cnt"] or 0),
                    "all_ocf_pos_cnt": int(prow["all_ocf_pos_cnt"] or 0),
                    "all_ocf_2yr_cnt": int(prow["all_ocf_2yr_cnt"] or 0),
                    "fin_period": prow["fin_period"] or "",
                    "updated_at": prow["updated_at"] or "",
                }
        return {
            "records": rec_stats,
            "announcements": ann_stats,
            "last_sync": dict(last_sync) if last_sync else None,
            "prospect_summary": prospect_summary,
        }


def get_rankings(
    record_type_filter: str = "本次新购",
    inst_type_filter: str = "",
    limit: int = 30,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    clauses = ["(currency = '人民币' OR currency IS NULL OR currency = '')"]
    params: List[Any] = []
    if record_type_filter and record_type_filter != "全部":
        clauses.append("record_type = ?")
        params.append(record_type_filter)
    if inst_type_filter:
        clauses.append("institution_type = ?")
        params.append(inst_type_filter)
    where_sql = "WHERE " + " AND ".join(clauses)

    with get_conn(db_path) as conn:
        by_institution = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT
                    institution_main,
                    MAX(institution_type) AS institution_type,
                    COUNT(*) AS deal_count,
                    COUNT(DISTINCT sec_code) AS company_count,
                    ROUND(COALESCE(SUM(amount_wan), 0), 2) AS total_amount_wan,
                    ROUND(AVG(COALESCE(yield_max, yield_min)), 2) AS avg_yield_max,
                    ROUND(AVG(COALESCE(yield_min, yield_max)), 2) AS avg_yield_min
                FROM records
                {where_sql}
                  AND TRIM(institution_main) NOT IN ('', '未披露')
                GROUP BY institution_main
                ORDER BY total_amount_wan DESC
                LIMIT ?
                """,
                params + [limit],
            ).fetchall()
        ]

        by_company = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT
                    sec_code,
                    MAX(sec_name) AS sec_name,
                    MAX(company_name) AS company_name,
                    MAX(market) AS market,
                    MAX(province) AS province,
                    MAX(city) AS city,
                    COUNT(*) AS deal_count,
                    COUNT(DISTINCT CASE WHEN TRIM(institution_main) NOT IN ('', '未披露') THEN TRIM(institution_main) END) AS inst_count,
                    ROUND(COALESCE(SUM(amount_wan), 0), 2) AS total_amount_wan,
                    ROUND(AVG(COALESCE(yield_max, yield_min)), 2) AS avg_yield_max
                FROM records
                {where_sql}
                GROUP BY sec_code
                ORDER BY total_amount_wan DESC
                LIMIT ?
                """,
                params + [limit],
            ).fetchall()
        ]

        by_product_type = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT
                    COALESCE(NULLIF(product_type,''), '其他') AS product_type,
                    COUNT(*) AS deal_count,
                    ROUND(COALESCE(SUM(amount_wan), 0), 2) AS total_amount_wan,
                    ROUND(AVG(COALESCE(yield_min, yield_max)), 2) AS avg_yield_min,
                    ROUND(AVG(COALESCE(yield_max, yield_min)), 2) AS avg_yield_max
                FROM records
                {where_sql}
                GROUP BY COALESCE(NULLIF(product_type,''), '其他')
                ORDER BY total_amount_wan DESC
                """,
                params,
            ).fetchall()
        ]

        by_inst_type = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT
                    COALESCE(NULLIF(institution_type,''), '其他') AS institution_type,
                    COUNT(*) AS deal_count,
                    ROUND(COALESCE(SUM(amount_wan), 0), 2) AS total_amount_wan,
                    ROUND(AVG(COALESCE(yield_max, yield_min)), 2) AS avg_yield_max
                FROM records
                {where_sql}
                GROUP BY COALESCE(NULLIF(institution_type,''), '其他')
                ORDER BY total_amount_wan DESC
                """,
                params,
            ).fetchall()
        ]

        by_branch = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT
                    institution_main,
                    branch_name,
                    MAX(institution_type) AS institution_type,
                    COUNT(*) AS deal_count,
                    COUNT(DISTINCT sec_code) AS company_count,
                    ROUND(COALESCE(SUM(amount_wan), 0), 2) AS total_amount_wan,
                    ROUND(AVG(COALESCE(yield_max, yield_min)), 2) AS avg_yield_max
                FROM records
                {where_sql}
                  AND TRIM(institution_main) NOT IN ('', '未披露')
                  AND branch_name IS NOT NULL AND branch_name != '' AND branch_name != '未披露'
                GROUP BY institution_main, branch_name
                ORDER BY total_amount_wan DESC
                LIMIT ?
                """,
                params + [limit],
            ).fetchall()
        ]

        return {
            "by_institution": by_institution,
            "by_company": by_company,
            "by_product_type": by_product_type,
            "by_inst_type": by_inst_type,
            "by_branch": by_branch,
        }


def get_filter_options(filters: Optional[Dict[str, Any]] = None, db_path: Path = DB_PATH) -> Dict[str, Any]:
    # 1. 主机构动态联动笔数（应用除 institution_main 本身之外的所有当前筛选条件）
    inst_filters = dict(filters or {})
    inst_filters.pop("institution_main", None)
    where_sql, params = build_where_clause(inst_filters)
    extra_cond = "institution_main IS NOT NULL AND institution_main != '' AND institution_main != '未披露' AND INSTR(institution_main, '%') = 0"
    inst_where = f"{where_sql} AND {extra_cond}" if where_sql else f"WHERE {extra_cond}"

    # 2. 省份动态联动笔数（应用除 province/city 之外的所有当前筛选条件）
    prov_filters = dict(filters or {})
    prov_filters.pop("province", None)
    prov_filters.pop("city", None)
    p_where_sql, p_params = build_where_clause(prov_filters)
    p_extra = "province IS NOT NULL AND province != '' AND province != '未知'"
    prov_where = f"{p_where_sql} AND {p_extra}" if p_where_sql else f"WHERE {p_extra}"

    # 3. 城市动态联动笔数（应用包含 province 在内、除 city 本身之外的所有当前筛选条件 -> 选省份后城市自动级联！）
    city_filters = dict(filters or {})
    city_filters.pop("city", None)
    c_where_sql, c_params = build_where_clause(city_filters)
    c_extra = "city IS NOT NULL AND city != '' AND city != '其他/未注明'"
    city_where = f"{c_where_sql} AND {c_extra}" if c_where_sql else f"WHERE {c_extra}"

    # 4. 产品风险级别动态联动笔数（应用除 risk_level 本身之外的所有当前筛选条件，按 R1->R5->未披露 固定顺序排列）
    risk_filters = dict(filters or {})
    risk_filters.pop("risk_level", None)
    r_where_sql, r_params = build_where_clause(risk_filters)

    with get_conn(db_path) as conn:
        def distinct_list(sql: str) -> List[str]:
            return [r[0] for r in conn.execute(sql).fetchall() if r[0]]

        risk_cnt_map = {
            r[0]: r[1]
            for r in conn.execute(
                f"""SELECT COALESCE(NULLIF(risk_level, ''), '未披露') AS level, COUNT(*) c
                    FROM records {r_where_sql} GROUP BY level""",
                r_params,
            ).fetchall()
        }
        risk_levels = [
            {"name": rl, "count": risk_cnt_map.get(rl, 0)}
            for rl in RISK_LEVEL_ORDER
            if risk_cnt_map.get(rl, 0) > 0 or rl in ("R1(低风险)", "R2(中低风险)", "R3(中风险)", "R4(中高风险)", "R5(高风险)")
        ]

        return {
            "markets": distinct_list("SELECT DISTINCT market FROM records WHERE market != '' ORDER BY market"),
            "institution_types": distinct_list("SELECT DISTINCT institution_type FROM records WHERE institution_type != '' ORDER BY institution_type"),
            "product_types": distinct_list("SELECT DISTINCT product_type FROM records WHERE product_type != '' ORDER BY product_type"),
            "risk_levels": risk_levels,
            "fund_sources": distinct_list("SELECT DISTINCT fund_source FROM records WHERE fund_source != '' ORDER BY fund_source"),
            "provinces": [
                {"name": r[0], "count": r[1]}
                for r in conn.execute(
                    f"SELECT province, COUNT(*) c FROM records {prov_where} GROUP BY province ORDER BY c DESC",
                    p_params,
                ).fetchall()
            ],
            "cities": [
                {"name": r[0], "province": r[1], "count": r[2]}
                for r in conn.execute(
                    f"SELECT city, MAX(province), COUNT(*) c FROM records {city_where} GROUP BY city ORDER BY c DESC LIMIT 400",
                    c_params,
                ).fetchall()
            ],
            "top_institutions": [
                {"name": r[0], "count": r[1]}
                for r in conn.execute(
                    f"""
                    SELECT institution_main, COUNT(*) c
                    FROM records
                    {inst_where}
                    GROUP BY institution_main
                    ORDER BY c DESC
                    LIMIT 1000
                    """,
                    params,
                ).fetchall()
            ],
        }


def get_review_queue(page: int = 1, page_size: int = 50, db_path: Path = DB_PATH) -> Dict[str, Any]:
    offset = max(0, (page - 1) * page_size)
    with get_conn(db_path) as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM announcements WHERE parse_status IN ('needs_review', 'error')"
        ).fetchone()[0]
        rows = conn.execute(
            """
            SELECT * FROM announcements
            WHERE parse_status IN ('needs_review', 'error')
            ORDER BY announce_date DESC, announcement_id DESC
            LIMIT ? OFFSET ?
            """,
            (page_size if page_size > 0 else -1, offset),
        ).fetchall()
        return {"total": total, "items": [dict(r) for r in rows]}


def get_prospect_dataset(db_path: Path = DB_PATH, min_cash_yi: float = 0.25) -> Dict[str, Any]:
    """Return objective A-share + HK/US/SG China operating cash flow dataset ordered by OCF (TTM) DESC."""
    import json as _json
    with get_conn(db_path) as conn:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='prospect_scores'"
        ).fetchone()
        if not tbl:
            return {
                "summary": {
                    "total": 0, "raw_total": 0, "dual_cnt": 0,
                    "a_cnt": 0, "hk_cnt": 0, "us_cnt": 0, "sg_cnt": 0, "overseas_primary_cnt": 0,
                    "own_fund_cnt": 0, "own_ocf_pos_cnt": 0,
                    "own_ocf_2yr_cnt": 0, "own_priv_cnt": 0, "own_cs2_cnt": 0,
                    "own_exp60_cnt": 0, "own_no_rf_cnt": 0,
                    "all_ocf_pos_cnt": 0, "all_ocf_2yr_cnt": 0,
                    "fin_period": "", "updated_at": "",
                },
                "items": [],
            }
        rows = conn.execute(
            """
            SELECT * FROM prospect_scores
            WHERE ocf_latest_yi IS NOT NULL OR latest_cash_yi >= ? OR trough_cash_yi >= ? OR has_own_fund = 1 OR only_raise_fund = 1
            ORDER BY
                CASE WHEN ocf_latest_yi IS NULL THEN 1 ELSE 0 END ASC,
                ocf_latest_yi DESC,
                COALESCE(latest_cash_yi, 0) DESC
            """,
            (min_cash_yi, min_cash_yi),
        ).fetchall()
        items = []
        own_fund_cnt = own_ocf_pos_cnt = own_ocf_2yr_cnt = 0
        own_priv_cnt = own_cs2_cnt = own_exp60_cnt = own_no_rf_cnt = 0
        all_ocf_pos_cnt = all_ocf_2yr_cnt = 0
        primary_total = dual_cnt = a_cnt = hk_cnt = us_cnt = sg_cnt = overseas_primary_cnt = 0
        fin_period = ""
        updated_at = ""
        for r in rows:
            d = dict(r)
            exch = d.get("exchange_region") or "A股"
            is_prim = 1 if d.get("is_primary_listing") in (None, 1, True) else 0
            d["exchange_region"] = exch
            d["fin_currency"] = d.get("fin_currency") or "CNY"
            d["fx_to_cny"] = d.get("fx_to_cny") if d.get("fx_to_cny") is not None else 1.0
            d["dual_markets"] = d.get("dual_markets") or ""
            d["is_primary_listing"] = is_prim
            d["primary_sec_code"] = d.get("primary_sec_code") or ""
            d["data_source"] = d.get("data_source") or "tushare"
            d.pop("org_code", None)

            if exch == "A股" and d.get("fin_period") and d["fin_period"] > fin_period:
                fin_period = d["fin_period"]
            if d.get("updated_at") and d["updated_at"] > updated_at:
                updated_at = d["updated_at"]
            for jf in ("red_flags", "soft_notes"):
                raw_v = d.get(jf)
                if isinstance(raw_v, str):
                    try:
                        d[jf] = _json.loads(raw_v)
                    except Exception:
                        d[jf] = []
                elif raw_v is None:
                    d[jf] = []
            # Drop subjective scoring fields from API payload
            for drop_k in ("total_score", "grade", "s_cash", "s_flow", "s_behavior", "s_yield", "s_gov", "s_window", "pitch_points"):
                d.pop(drop_k, None)
            dj = d.get("detail_json")
            if isinstance(dj, str) and dj:
                try:
                    d["detail"] = _json.loads(dj)
                except Exception:
                    d["detail"] = {}
            else:
                d["detail"] = {}
            d.pop("detail_json", None)

            if exch == "A股":
                a_cnt += 1
            elif exch == "港股":
                hk_cnt += 1
            elif exch == "美股":
                us_cnt += 1
            elif exch == "新交所":
                sg_cnt += 1

            ocf_val = d.get("ocf_latest_yi")
            ocf_pos = ocf_val is not None and ocf_val > 0
            ocf_2yr = bool(d.get("ocf_2yr_pos")) and ocf_pos

            if is_prim:
                primary_total += 1
                if exch != "A股":
                    overseas_primary_cnt += 1
                if ocf_pos:
                    all_ocf_pos_cnt += 1
                if ocf_2yr:
                    all_ocf_2yr_cnt += 1
            else:
                dual_cnt += 1

            if d.get("has_own_fund"):
                own_fund_cnt += 1
                if ocf_pos:
                    own_ocf_pos_cnt += 1
                if ocf_2yr:
                    own_ocf_2yr_cnt += 1
                if d.get("ent_category") == "民营企业":
                    own_priv_cnt += 1
                if (d.get("cash_short_debt_ratio") or 0) >= 2:
                    own_cs2_cnt += 1
                if (d.get("expiring_60d_cnt") or 0) > 0:
                    own_exp60_cnt += 1
                if not d["red_flags"]:
                    own_no_rf_cnt += 1
            items.append(d)

        return {
            "summary": {
                "total": primary_total,
                "raw_total": len(items),
                "dual_cnt": dual_cnt,
                "a_cnt": a_cnt,
                "hk_cnt": hk_cnt,
                "us_cnt": us_cnt,
                "sg_cnt": sg_cnt,
                "overseas_primary_cnt": overseas_primary_cnt,
                "own_fund_cnt": own_fund_cnt,
                "own_ocf_pos_cnt": own_ocf_pos_cnt,
                "own_ocf_2yr_cnt": own_ocf_2yr_cnt,
                "own_priv_cnt": own_priv_cnt,
                "own_cs2_cnt": own_cs2_cnt,
                "own_exp60_cnt": own_exp60_cnt,
                "own_no_rf_cnt": own_no_rf_cnt,
                "all_ocf_pos_cnt": all_ocf_pos_cnt,
                "all_ocf_2yr_cnt": all_ocf_2yr_cnt,
                "fin_period": fin_period,
                "updated_at": updated_at,
            },
            "items": items,
        }
