import threading
from datetime import date
from typing import Annotated, Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, BeforeValidator, FiniteFloat, field_validator, model_validator

from app.config import WEB_DIR
from app.db import (
    get_filter_options,
    get_overview_stats,
    get_prospect_dataset,
    get_rankings,
    get_review_queue,
    init_db,
    query_records,
    refresh_maturity_statuses,
)
from app.exporter import export_excel_bytes, export_excel_to_file
from app.sync_service import SYNC_STATE, run_sync

app = FastAPI(title="A股上市公司现金管理监测平台", version="1.0.0")
_maturity_lock = threading.Lock()
_sync_start_lock = threading.Lock()
_maturity_refreshed_on = None


def _blank_as_none(value):
    return None if isinstance(value, str) and not value.strip() else value


NumericFilter = Annotated[Optional[FiniteFloat], BeforeValidator(_blank_as_none)]


def _refresh_maturity_for_today() -> None:
    global _maturity_refreshed_on
    with _maturity_lock:
        today = date.today()
        if _maturity_refreshed_on != today:
            refresh_maturity_statuses(today_str=today.isoformat())
            _maturity_refreshed_on = today


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    _refresh_maturity_for_today()


@app.get("/")
def serve_index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/overview", dependencies=[Depends(_refresh_maturity_for_today)])
def api_overview():
    return get_overview_stats()


@app.get("/api/filters", dependencies=[Depends(_refresh_maturity_for_today)])
def api_filters(
    q: str = "",
    market: str = "",
    province: str = "",
    city: str = "",
    record_type: str = "",
    maturity_status: str = "",
    institution_type: str = "",
    institution_main: str = "",
    branch_name: str = "",
    product_type: str = "",
    risk_level: str = "",
    fund_source: str = "",
    sec_code: str = "",
    sec_codes: str = "",
    min_amount: NumericFilter = None,
    max_amount: NumericFilter = None,
    min_yield: NumericFilter = None,
    max_yield: NumericFilter = None,
    ann_from: str = "",
    ann_to: str = "",
    start_from: str = "",
    start_to: str = "",
    end_from: str = "",
    end_to: str = "",
):
    filters = {
        "q": q,
        "market": market,
        "province": province,
        "city": city,
        "record_type": record_type,
        "maturity_status": maturity_status,
        "institution_type": institution_type,
        "institution_main": institution_main,
        "branch_name": branch_name,
        "product_type": product_type,
        "risk_level": risk_level,
        "fund_source": fund_source,
        "sec_code": sec_code,
        "sec_codes": sec_codes,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "min_yield": min_yield,
        "max_yield": max_yield,
        "ann_from": ann_from,
        "ann_to": ann_to,
        "start_from": start_from,
        "start_to": start_to,
        "end_from": end_from,
        "end_to": end_to,
    }
    return get_filter_options(filters=filters)


@app.get("/api/records", dependencies=[Depends(_refresh_maturity_for_today)])
def api_records(
    q: str = "",
    market: str = "",
    province: str = "",
    city: str = "",
    record_type: str = "",
    maturity_status: str = "",
    institution_type: str = "",
    institution_main: str = "",
    branch_name: str = "",
    product_type: str = "",
    risk_level: str = "",
    fund_source: str = "",
    sec_code: str = "",
    sec_codes: str = "",
    min_amount: NumericFilter = None,
    max_amount: NumericFilter = None,
    min_yield: NumericFilter = None,
    max_yield: NumericFilter = None,
    ann_from: str = "",
    ann_to: str = "",
    start_from: str = "",
    start_to: str = "",
    end_from: str = "",
    end_to: str = "",
    sort_by: str = "announce_date",
    sort_dir: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    filters = {
        "q": q,
        "market": market,
        "province": province,
        "city": city,
        "record_type": record_type,
        "maturity_status": maturity_status,
        "institution_type": institution_type,
        "institution_main": institution_main,
        "branch_name": branch_name,
        "product_type": product_type,
        "risk_level": risk_level,
        "fund_source": fund_source,
        "sec_code": sec_code,
        "sec_codes": sec_codes,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "min_yield": min_yield,
        "max_yield": max_yield,
        "ann_from": ann_from,
        "ann_to": ann_to,
        "start_from": start_from,
        "start_to": start_to,
        "end_from": end_from,
        "end_to": end_to,
    }
    return query_records(filters=filters, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)


@app.get("/api/rankings")
def api_rankings(
    record_type: str = "本次新购",
    institution_type: str = "",
    limit: int = Query(40, ge=5, le=200),
):
    return get_rankings(record_type_filter=record_type, inst_type_filter=institution_type, limit=limit)


@app.get("/api/review")
def api_review(page: int = Query(1, ge=1), page_size: int = Query(50, ge=10, le=200)):
    return get_review_queue(page=page, page_size=page_size)


@app.get("/api/prospects", dependencies=[Depends(_refresh_maturity_for_today)])
def api_prospects():
    return get_prospect_dataset()


@app.get("/api/export", dependencies=[Depends(_refresh_maturity_for_today)])
def api_export(
    q: str = "",
    market: str = "",
    province: str = "",
    city: str = "",
    record_type: str = "",
    maturity_status: str = "",
    institution_type: str = "",
    institution_main: str = "",
    branch_name: str = "",
    product_type: str = "",
    risk_level: str = "",
    fund_source: str = "",
    sec_code: str = "",
    sec_codes: str = "",
    min_amount: NumericFilter = None,
    max_amount: NumericFilter = None,
    min_yield: NumericFilter = None,
    max_yield: NumericFilter = None,
    ann_from: str = "",
    ann_to: str = "",
    start_from: str = "",
    start_to: str = "",
    end_from: str = "",
    end_to: str = "",
    sort_by: str = "announce_date",
    sort_dir: str = "desc",
    full: bool = False,
):
    filters = {} if full else {
        "q": q,
        "market": market,
        "province": province,
        "city": city,
        "record_type": record_type,
        "maturity_status": maturity_status,
        "institution_type": institution_type,
        "institution_main": institution_main,
        "branch_name": branch_name,
        "product_type": product_type,
        "risk_level": risk_level,
        "fund_source": fund_source,
        "sec_code": sec_code,
        "sec_codes": sec_codes,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "min_yield": min_yield,
        "max_yield": max_yield,
        "ann_from": ann_from,
        "ann_to": ann_to,
        "start_from": start_from,
        "start_to": start_to,
        "end_from": end_from,
        "end_to": end_to,
    }
    has_any_filter = any(v is not None and str(v).strip() != "" for v in filters.values())
    data = export_excel_bytes(
        filters=filters,
        sort_by=sort_by,
        sort_dir=sort_dir,
        include_extra_sheets=not has_any_filter,
    )
    tag = "全量汇总" if not has_any_filter else "筛选导出"
    filename = f"A股现金管理_{tag}_{date.today().strftime('%Y%m%d')}.xlsx"
    encoded = quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


class SyncRequest(BaseModel):
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    incremental: bool = True

    @field_validator("date_from", "date_to")
    @classmethod
    def validate_iso_date(cls, value):
        if not value:
            return None
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("日期格式须为 YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def validate_date_range(self):
        today = date.today()
        start = self.date_from or date(today.year, 1, 1).isoformat()
        end = self.date_to or today.isoformat()
        if start > end:
            raise ValueError("起始日期不可晚于结束日期")
        return self


@app.post("/api/sync")
def api_start_sync(req: SyncRequest):
    if not _sync_start_lock.acquire(blocking=False):
        return JSONResponse({"ok": False, "message": "已有同步任务正在运行", "state": SYNC_STATE.snapshot()}, status_code=409)
    if SYNC_STATE.snapshot()["running"]:
        _sync_start_lock.release()
        return JSONResponse({"ok": False, "message": "已有同步任务正在运行", "state": SYNC_STATE.snapshot()}, status_code=409)

    def _worker():
        try:
            result = run_sync(
                date_from=req.date_from or None,
                date_to=req.date_to or None,
                incremental=req.incremental,
                verbose=False,
            )
            if result["ok"]:
                try:
                    export_excel_to_file()
                except Exception as exc:
                    errors = SYNC_STATE.snapshot()["errors"] + 1
                    SYNC_STATE.update(phase="error", errors=errors, message=f"导出异常：{exc}")
        except Exception:
            pass
        finally:
            _sync_start_lock.release()

    t = threading.Thread(target=_worker, daemon=True)
    try:
        t.start()
    except Exception:
        _sync_start_lock.release()
        raise
    return {"ok": True, "message": "已启动后台同步任务", "state": api_sync_status()}


@app.get("/api/sync/status")
def api_sync_status():
    reserved = _sync_start_lock.locked()
    status = SYNC_STATE.snapshot()
    if reserved and not status["running"]:
        status["running"] = True
    return status
