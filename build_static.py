import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import BASE_DIR, DB_PATH, WEB_DIR
from app.db import deduplicate_and_normalize_records, get_conn, get_overview_stats, get_prospect_dataset, get_review_queue, init_db, refresh_maturity_statuses
from app.exporter import export_excel_to_file
from app.prospect_scorer import refresh_prospect_behaviors

BJ_TZ = timezone(timedelta(hours=8))
DIST_DIR = BASE_DIR / "dist"
DIST_DATA_DIR = DIST_DIR / "data"
DIST_SHARDS_DIR = DIST_DATA_DIR / "shards"
SHARD_MAX_ROWS = 5000

COMPACT_FIELDS = [
    "sec_code",
    "sec_name",
    "company_name",
    "market",
    "province",
    "city",
    "announce_date",
    "entrusting_party",
    "record_type",
    "maturity_status",
    "institution_type",
    "institution_main",
    "branch_name",
    "product_name",
    "product_type",
    "product_type_raw",
    "risk_level",
    "amount_wan",
    "currency",
    "yield_rate_raw",
    "yield_min",
    "yield_max",
    "actual_income_wan",
    "start_date",
    "end_date",
    "end_date_iso",
    "term_raw",
    "fund_source",
    "pdf_url",
    "institution_raw",
]


def _encode_shard(shard_id: str, shard_rows: list, pdf_prefix: str) -> bytes:
    comp_map = {}
    comp_list = []
    str_map = {}
    str_list = []

    def intern_str(v):
        if not v:
            return ""
        idx_s = str_map.get(v)
        if idx_s is None:
            idx_s = len(str_list)
            str_map[v] = idx_s
            str_list.append(v)
        return idx_s

    compact_rows = []
    for r in shard_rows:
        sc = r["sec_code"] or ""
        ci = comp_map.get(sc)
        if ci is None:
            ci = len(comp_list)
            comp_map[sc] = ci
            comp_list.append([
                sc,
                r["sec_name"] or "",
                r["company_name"] or "",
                r["market"] or "",
                r["province"] or "",
                r["city"] or "",
            ])
        pdf_val = r["pdf_url"] or ""
        if pdf_val.startswith(pdf_prefix):
            pdf_val = pdf_val[len(pdf_prefix):]
        ent_val = r["entrusting_party"] or ""
        if ent_val == (r["company_name"] or ""):
            ent_val = ""
        end_d = r["end_date"] or ""
        end_iso = r["end_date_iso"] or ""
        # 仅当 end_date_iso 与 end_date 相同且非空时简写为 ""；若不同或无标准 ISO 日期，传 None/具体值避免还原错位
        end_iso_enc = "" if (end_iso and end_iso == end_d) else (end_iso if end_iso else None)
        compact_rows.append([
            ci,
            r["announce_date"] or "",
            ent_val,
            intern_str(r["record_type"]),
            intern_str(r["maturity_status"]),
            intern_str(r["institution_type"]),
            intern_str(r["institution_main"]),
            intern_str(r["branch_name"]),
            r["product_name"] or "",
            intern_str(r["product_type"]),
            intern_str(r["product_type_raw"]),
            r["amount_wan"],
            "" if (r["currency"] in (None, "", "人民币")) else r["currency"],
            r["yield_rate_raw"] or "",
            r["yield_min"],
            r["yield_max"],
            r["actual_income_wan"],
            r["start_date"] or "",
            end_d,
            end_iso_enc,
            r["term_raw"] or "",
            intern_str(r["fund_source"]),
            pdf_val,
            intern_str(r["risk_level"]),
            intern_str(r["institution_raw"]),
            intern_str(r["source_parse_status"] if r["source_parse_status"] in ("error", "needs_review") else ""),
        ])

    payload = {
        "v": 3,
        "id": shard_id,
        "companies": comp_list,
        "dict": str_list,
        "rows": compact_rows,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def build_static_site(db_path: Path = DB_PATH) -> dict:
    init_db(db_path)
    bj_now = datetime.now(BJ_TZ)
    bj_today = bj_now.strftime("%Y-%m-%d")
    deduplicate_and_normalize_records(db_path=db_path)
    refresh_maturity_statuses(db_path=db_path, today_str=bj_today)
    refresh_prospect_behaviors(db_path=db_path, today_str=bj_today)

    DIST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    DIST_SHARDS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 按公告月份导出 V3 自包含分片（单片上限 5000 条、压缩后约 30~180KB，适配国内直连并发拉取 + 哈希强缓存）
    cols_sql = ", ".join(COMPACT_FIELDS)
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""SELECT {cols_sql},
                (SELECT parse_status FROM announcements WHERE announcement_id = records.announcement_id) AS source_parse_status
                FROM records ORDER BY announce_date DESC, id DESC"""
        ).fetchall()

    pdf_prefix = "https://static.cninfo.com.cn/finalpage/"
    buckets = defaultdict(list)
    for r in rows:
        ad = r["announce_date"] or ""
        if len(ad) >= 7 and ad[:4].isdigit() and ad[4] == "-" and ad[5:7].isdigit():
            key = ad[:7]
        else:
            key = "other"
        buckets[key].append(r)

    ordered_keys = sorted((k for k in buckets if k != "other"), reverse=True)
    if "other" in buckets:
        ordered_keys.append("other")

    shard_manifest = []
    expected_files = set()
    total_shard_bytes = 0
    max_shard_bytes = 0

    for key in ordered_keys:
        b_rows = buckets[key]
        if len(b_rows) <= SHARD_MAX_ROWS:
            slices = [(key, b_rows)]
        else:
            slices = [
                (f"{key}-p{idx + 1}", b_rows[pos : pos + SHARD_MAX_ROWS])
                for idx, pos in enumerate(range(0, len(b_rows), SHARD_MAX_ROWS))
            ]
        for shard_id, s_rows in slices:
            raw_bytes = _encode_shard(shard_id, s_rows, pdf_prefix)
            short_hash = hashlib.sha256(raw_bytes).hexdigest()[:10]
            fname = f"{shard_id}.json"
            fpath = DIST_SHARDS_DIR / fname
            fpath.write_bytes(raw_bytes)
            expected_files.add(fname)
            sz = len(raw_bytes)
            total_shard_bytes += sz
            if sz > max_shard_bytes:
                max_shard_bytes = sz
            shard_manifest.append({
                "id": shard_id,
                "file": f"shards/{fname}",
                "h": short_hash,
                "rows": len(s_rows),
                "bytes": sz,
            })

    # 清理不再需要的旧分片文件与历史单大包 records.json
    for old_file in DIST_SHARDS_DIR.glob("*.json"):
        if old_file.name not in expected_files:
            old_file.unlink()
    legacy_records = DIST_DATA_DIR / "records.json"
    if legacy_records.exists():
        legacy_records.unlink()

    # 1.5 导出经营性现金流排行数据 prospects.json（V2 列式紧凑编码，按 OCF_TTM 客观排序，含 A股 + 港/美/新中资企业）
    prospect_ds = get_prospect_dataset(db_path=db_path)
    prospect_summary = dict(prospect_ds["summary"])
    p_items = prospect_ds["items"]
    p_q_periods = []
    for it in p_items:
        if it.get("exchange_region") == "A股" and (it.get("detail") or {}).get("q_periods"):
            p_q_periods = (it.get("detail") or {}).get("q_periods") or []
            break
    if not p_q_periods and p_items:
        p_q_periods = (p_items[0].get("detail") or {}).get("q_periods") or []
    p_skip = {
        "ts_code", "act_ent_type", "updated_at", "detail", "org_code",
        "total_score", "grade", "s_cash", "s_flow", "s_behavior", "s_yield", "s_gov", "s_window", "pitch_points",
    }
    p_fields = [k for k in p_items[0].keys() if k not in p_skip] + ["q_cash_yi", "q_periods_row"] if p_items else []
    p_rows = []
    for it in p_items:
        row_arr = [it.get(k) for k in p_fields[:-2]]
        det = it.get("detail") or {}
        row_arr.append(det.get("q_cash_yi") or [])
        qp = det.get("q_periods") or []
        row_arr.append(qp if qp and qp != p_q_periods else None)
        p_rows.append(row_arr)
    prospect_path = DIST_DATA_DIR / "prospects.json"
    prospect_bytes = json.dumps(
        {
            "v": 2,
            "generated_at": bj_now.strftime("%Y-%m-%d %H:%M"),
            "today": bj_today,
            "fin_period": prospect_summary.get("fin_period") or "",
            "q_periods": p_q_periods,
            "summary": prospect_summary,
            "fields": p_fields,
            "rows": p_rows,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    prospect_path.write_bytes(prospect_bytes)
    prospect_summary["h"] = hashlib.sha256(prospect_bytes).hexdigest()[:10]
    prospect_summary["kb"] = round(len(prospect_bytes) / 1024, 1)

    # 2. 导出 meta.json（首屏全量 KPI 概览 + 分片清单 + 公告统计 + 待复核清单 + 选客概览，秒开）
    ov = get_overview_stats(db_path=db_path, today_str=bj_today)
    rev = get_review_queue(page=1, page_size=0, db_path=db_path)
    meta_payload = {
        "v": 3,
        "generated_at": bj_now.strftime("%Y-%m-%d %H:%M"),
        "today": bj_today,
        "pdf_prefix": pdf_prefix,
        "total_rows": len(rows),
        "shards": shard_manifest,
        "overview": ov["records"],
        "announcements": ov["announcements"],
        "last_sync": ov["last_sync"],
        "prospect_summary": prospect_summary,
        "review_items": [
            {
                "announce_date": x["announce_date"],
                "sec_code": x["sec_code"],
                "sec_name": x["sec_name"],
                "company_name": x["company_name"] or x["sec_name"],
                "market": x["market"],
                "title": x["title"],
                "parse_status": x["parse_status"],
                "parse_note": x["parse_note"],
                "pdf_url": x["pdf_url"],
            }
            for x in rev["items"]
        ],
    }
    meta_path = DIST_DATA_DIR / "meta.json"
    meta_path.write_text(
        json.dumps(meta_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # 3. 同步生成全量5页样式化 Excel 供云端直接下载（仅保留单份 all.xlsx 减少仓库体积）
    xlsx_path = DIST_DATA_DIR / "all.xlsx"
    export_excel_to_file(output_path=xlsx_path, db_path=db_path)
    old_cn_xlsx = DIST_DATA_DIR / "A股现金管理汇总.xlsx"
    if old_cn_xlsx.exists():
        old_cn_xlsx.unlink()

    # 4. 生成静态版 dist/index.html（注入静态模式标记 + 防缓存版本号）
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    ver = bj_now.strftime("%Y%m%d%H%M")
    inject = f'<script>window.__STATIC_MODE__ = true; window.__DATA_VER__ = "{ver}";</script>\n</head>'
    if "</head>" in html:
        html = html.replace("</head>", inject, 1)
    (DIST_DIR / "index.html").write_text(html, encoding="utf-8")

    # 5. 生成 .nojekyll（兼容 GitHub Pages / EdgeOne Pages / Cloudflare Pages）
    (DIST_DIR / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "dist_dir": str(DIST_DIR),
        "records_count": len(rows),
        "shards_count": len(shard_manifest),
        "shards_total_kb": round(total_shard_bytes / 1024, 1),
        "max_shard_kb": round(max_shard_bytes / 1024, 1),
        "meta_json_kb": round(meta_path.stat().st_size / 1024, 1),
        "prospects_kb": prospect_summary["kb"],
        "prospects_own_cnt": prospect_summary.get("own_fund_cnt", 0),
        "prospects_total_cnt": prospect_summary.get("total", 0),
        "excel_kb": round(xlsx_path.stat().st_size / 1024, 1),
        "generated_at": meta_payload["generated_at"],
    }


if __name__ == "__main__":
    info = build_static_site()
    print("[STATIC BUILD OK]", info, flush=True)
