"""Phase E Consolidated Executive PDF (ReportLab) & 11-Sheet Excel (openpyxl) export service."""

import io
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.infrastructure import MonitoredLocation
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.analytics_service import (
    _safe_csv_cell,
    build_deterministic_insights,
    build_executive_overview,
)
from app.services.search_intelligence.competitor_service import (
    build_competitor_intelligence_snapshot,
)

FOREST_HEX = "174B37"
GOLD_HEX = "B69A65"
ORANGE_HEX = "E88B32"
LIGHT_BG_HEX = "F4F7F5"
SLATE_HEX = "475569"


def _fmt_num(val: Any, decimals: int = 0) -> str:
    if val is None or val == "":
        return "Unavailable"
    try:
        num = float(val)
        if decimals == 0:
            return f"{int(round(num)):,}"
        return f"{num:,.{decimals}f}"
    except (TypeError, ValueError):
        return str(val)


def _fmt_pct(val: Any, signed: bool = False) -> str:
    if val is None or val == "":
        return "Unavailable"
    try:
        num = float(val)
        if signed:
            return f"{num:+.2f}%"
        return f"{num:.2f}%"
    except (TypeError, ValueError):
        return str(val)


def _is_branded_category(category: str) -> bool:
    low = (category or "").lower()
    return any(tok in low for tok in ("competitor", "developer", "promoter", "brand"))


def _confidence_label(coverage_pct: float, valid_kw_count: int) -> str:
    if valid_kw_count == 0 or coverage_pct <= 0:
        return "Insufficient"
    if coverage_pct >= 80 and valid_kw_count >= 5:
        return "High"
    if coverage_pct >= 50 and valid_kw_count >= 3:
        return "Moderate"
    return "Low"


def _build_property_category_rows(
    all_kws: list[KeywordMaster],
    metrics_by_kw: dict[int, list[KeywordMetric]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute exact category-level metrics, separating branded keywords from property demand."""
    buckets: dict[str, list[KeywordMaster]] = {}
    for kw in all_kws:
        buckets.setdefault(kw.category, []).append(kw)

    generic_rows: list[dict[str, Any]] = []
    branded_rows: list[dict[str, Any]] = []

    for cat, kws in sorted(buckets.items()):
        tracked = len(kws)
        kw_avgs: list[float] = []
        period_totals: dict[str, int] = {}
        available = 0

        for kw in kws:
            monthly = [
                m
                for m in metrics_by_kw.get(kw.id, [])
                if m.search_period != "rolling_12m" and m.average_monthly_searches is not None
            ]
            if monthly:
                available += 1
                vols = [m.average_monthly_searches for m in monthly if m.average_monthly_searches is not None]
                kw_avgs.append(sum(vols) / len(vols))
                for m in monthly:
                    if m.average_monthly_searches is not None:
                        period_totals[m.search_period] = (
                            period_totals.get(m.search_period, 0) + m.average_monthly_searches
                        )

        unavailable = tracked - available
        cov_pct = (available / tracked) * 100.0 if tracked > 0 else 0.0
        avg_per_kw = (sum(kw_avgs) / len(kw_avgs)) if kw_avgs else None

        sorted_periods = sorted(period_totals.keys())
        growth_pct: float | None = None
        if len(sorted_periods) >= 2:
            first_tot = period_totals[sorted_periods[0]]
            last_tot = period_totals[sorted_periods[-1]]
            if first_tot > 0:
                growth_pct = ((last_tot - first_tot) / first_tot) * 100.0

        row = {
            "category": cat,
            "tracked_keywords": tracked,
            "available_keywords": available,
            "unavailable_keywords": unavailable,
            "coverage_pct": cov_pct,
            "avg_monthly_per_kw": avg_per_kw,
            "growth_pct": growth_pct,
            "confidence": _confidence_label(cov_pct, available),
        }
        if _is_branded_category(cat):
            branded_rows.append(row)
        else:
            generic_rows.append(row)

    generic_rows.sort(
        key=lambda r: (r["avg_monthly_per_kw"] is not None, r["avg_monthly_per_kw"] or -1),
        reverse=True,
    )
    branded_rows.sort(
        key=lambda r: (r["avg_monthly_per_kw"] is not None, r["avg_monthly_per_kw"] or -1),
        reverse=True,
    )
    return generic_rows, branded_rows


def generate_consolidated_pdf_bytes(db: Session) -> bytes:
    """Generate StepsStone — Chennai Real Estate Search & Market Intelligence Report PDF."""
    ov = build_executive_overview(db)
    ins = build_deterministic_insights(db)
    comp = build_competitor_intelligence_snapshot(db)
    now_label = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    all_kws = list(db.scalars(select(KeywordMaster).where(KeywordMaster.is_active.is_(True))).all())
    all_metrics = list(db.scalars(select(KeywordMetric).order_by(KeywordMetric.search_period.asc())).all())
    metrics_by_kw: dict[int, list[KeywordMetric]] = {}
    all_periods: set[str] = set()
    for m in all_metrics:
        metrics_by_kw.setdefault(m.keyword_id, []).append(m)
        if m.search_period and m.search_period != "rolling_12m":
            all_periods.add(m.search_period)
    period_label = _format_period_range(list(all_periods))
    generic_cats, branded_cats = _build_property_category_rows(all_kws, metrics_by_kw)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="StepsStone — Chennai Real Estate Search & Market Intelligence Report",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SSTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=25,
        textColor=colors.HexColor(f"#{FOREST_HEX}"),
        spaceAfter=8,
    )
    h1_style = ParagraphStyle(
        "SSH1",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=12.5,
        leading=16,
        textColor=colors.HexColor(f"#{FOREST_HEX}"),
        spaceBefore=12,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "SSBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#1E293B"),
    )
    small_style = ParagraphStyle(
        "SSSmall",
        parent=body_style,
        fontSize=7.4,
        leading=10,
        textColor=colors.HexColor(f"#{SLATE_HEX}"),
    )

    def make_table(data: list[list[Any]], col_widths: list[float]) -> Table:
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{FOREST_HEX}")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 7.6),
                    ("FONTSIZE", (0, 1), (-1, -1), 7.2),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        return tbl

    story: list[Any] = []

    # Page 1: Cover Page
    story.append(Spacer(1, 30 * mm))
    story.append(Paragraph("STEPSSTONE PROMOTERS PVT. LTD.", ParagraphStyle("Tag", parent=body_style, fontName="Helvetica-Bold", fontSize=10, textColor=colors.HexColor(f"#{ORANGE_HEX}"), spaceAfter=10)))
    story.append(Paragraph("StepsStone — Chennai Real Estate Search & Market Intelligence Report", title_style))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"Reporting Period: <b>{period_label}</b> | Generated: {now_label}", body_style))
    story.append(Paragraph("Source: Google Ads Keyword Planner (Historical Monthly Estimates, INR)", body_style))
    story.append(Spacer(1, 14 * mm))

    dq = ov.get("data_quality") or {}
    monthly_kw_cov = ((ov["active_keywords"] - dq.get("unavailable_keywords", 0)) / ov["active_keywords"]) * 100 if ov["active_keywords"] else 0.0
    cover_kpi = [
        ["Metric", "Value", "Metric", "Value"],
        ["Active Keywords", f"{ov['active_keywords']:,}", "Keywords Processed", f"{ov['keywords_with_data']:,} (100.00%)"],
        ["Historical Data Coverage", _fmt_pct(monthly_kw_cov), "Unavailable Volume Keywords", f"{dq.get('unavailable_keywords', 0):,}"],
        ["Total Historical Records", f"{ov['total_metric_records']:,}", "Monitored Corridors", f"{ov['corridors_with_data']} / {ov['total_corridors']}"],
        ["Rising Keywords", f"{ov['rising_keywords_count']:,}", "Declining Keywords", f"{ov['declining_keywords_count']:,}"],
    ]
    story.append(make_table(cover_kpi, [46 * mm, 44 * mm, 48 * mm, 44 * mm]))
    story.append(Spacer(1, 12 * mm))
    story.append(
        Paragraph(
            "Note: This report summarizes validated historical monthly search estimates from Google Ads. "
            "It does not represent live real-time search activity, actual buyer enquiries, property sales, or market share.",
            small_style,
        )
    )
    story.append(PageBreak())

    # Page 2: Executive Summary & Data Quality + Category Demand
    story.append(Paragraph("1. Executive Summary & Data Quality", h1_style))
    for obs in ins.get("observations") or []:
        story.append(Paragraph(f"• {obs}", body_style))
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("2. Property Category Demand (Generic Property Keywords Only)", h1_style))
    story.append(
        Paragraph(
            "Competitor and developer branded keywords are reported separately below so they do not distort generic property category demand.",
            small_style,
        )
    )
    cat_header = ["Property Category", "Tracked", "Avail.", "Unavail.", "Coverage %", "Avg / Kw", "Growth %", "Confidence"]
    cat_rows = [cat_header]
    for c in generic_cats:
        cat_rows.append([
            c["category"],
            str(c["tracked_keywords"]),
            str(c["available_keywords"]),
            str(c["unavailable_keywords"]),
            _fmt_pct(c["coverage_pct"]),
            _fmt_num(c["avg_monthly_per_kw"], 0),
            _fmt_pct(c["growth_pct"], signed=True),
            c["confidence"],
        ])
    story.append(make_table(cat_rows, [46 * mm, 16 * mm, 14 * mm, 16 * mm, 22 * mm, 22 * mm, 22 * mm, 24 * mm]))
    if branded_cats:
        story.append(Spacer(1, 3 * mm))
        b_rows = [cat_header]
        for c in branded_cats:
            b_rows.append([
                f"{c['category']} (Branded)",
                str(c["tracked_keywords"]),
                str(c["available_keywords"]),
                str(c["unavailable_keywords"]),
                _fmt_pct(c["coverage_pct"]),
                _fmt_num(c["avg_monthly_per_kw"], 0),
                _fmt_pct(c["growth_pct"], signed=True),
                c["confidence"],
            ])
        story.append(make_table(b_rows, [46 * mm, 16 * mm, 14 * mm, 16 * mm, 22 * mm, 22 * mm, 22 * mm, 24 * mm]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("3. Chennai Corridor Intelligence (Geographic Scopes Separated)", h1_style))
    story.append(
        Paragraph(
            "Note: Chennai City and Tamil Nadu State search audiences are distinct geographic scopes and are displayed separately for accurate comparison.",
            small_style,
        )
    )
    loc_rows = [["Corridor", "Scope", "Cov. %", "Generic Avg", "Brand Avg", "Opp.", "Conf."]]
    for c in ov.get("corridors") or []:
        geo_short = "Chennai" if "1007809" in (c.get("geo_scope") or {}).get("geo_target", "") else "Tamil Nadu"
        loc_rows.append(
            [
                c["location_name"],
                geo_short,
                _fmt_pct(c.get("data_coverage_pct")),
                _fmt_num(c.get("generic_mean_monthly_searches"), 0),
                _fmt_num(c.get("competitor_mean_monthly_searches"), 0),
                _fmt_num(c.get("opportunity_score"), 1),
                _fmt_num(c.get("confidence_score"), 2),
            ]
        )
    story.append(make_table(loc_rows, [38 * mm, 24 * mm, 20 * mm, 26 * mm, 24 * mm, 24 * mm, 26 * mm]))
    story.append(PageBreak())

    # Page 3: Trends, Rising/Declining, Competitor Intelligence
    story.append(Paragraph("4. Monthly Search Trends", h1_style))
    tr_rows = [["Period", "Keywords", "Avg Searches / Kw", "Total Volume"]]
    for pt in ov.get("monthly_trends") or []:
        tr_rows.append(
            [pt["search_period"], f"{pt['keyword_count']:,}", _fmt_num(pt["avg_monthly_searches"], 0), _fmt_num(pt["total_monthly_searches"], 0)]
        )
    story.append(make_table(tr_rows, [40 * mm, 36 * mm, 52 * mm, 54 * mm]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("5. Top Rising & Declining Keywords (Observed Period)", h1_style))
    rd_rows = [["Direction", "Keyword", "Scope", "Growth %", "Latest / Mo", "Low Vol"]]
    for r in (ov.get("rising_keywords") or [])[:6]:
        rd_rows.append(["Rising", r["keyword"], r["location_name"], _fmt_pct(r["observed_period_growth_pct"], signed=True), _fmt_num(r["latest_avg_monthly_searches"], 0), "Yes" if r.get("is_low_volume_volatile") else "No"])
    for d in (ov.get("declining_keywords") or [])[:6]:
        rd_rows.append(["Declining", d["keyword"], d["location_name"], _fmt_pct(d["observed_period_growth_pct"], signed=True), _fmt_num(d["latest_avg_monthly_searches"], 0), "Yes" if d.get("is_low_volume_volatile") else "No"])
    story.append(make_table(rd_rows, [20 * mm, 64 * mm, 34 * mm, 22 * mm, 24 * mm, 18 * mm]))
    story.append(PageBreak())

    # Page 4: Competitor Intelligence, Own-Brand Visibility & Simplified Methodology
    story.append(Paragraph("6. Competitor Brand Intelligence & StepsStone Visibility", h1_style))
    cb_rows = [["Brand", "Type", "Kw (Valid)", "Calc. Avg", "Google Avg", "Ad Comp.", "Conf."]]
    for b in comp.get("brands") or []:
        cb_rows.append(
            [
                b["name"],
                "Own Brand" if b["is_own_brand"] else "Competitor",
                f"{b['tracked_keyword_count']} ({b['keywords_with_valid_data']})",
                _fmt_num(b["calculated_avg_monthly_searches"], 0),
                _fmt_num(b["google_reported_avg_searches"], 0),
                b["advertising_competition"] or "Unavailable",
                _fmt_num(b["confidence_score"], 2),
            ]
        )
    story.append(make_table(cb_rows, [40 * mm, 22 * mm, 22 * mm, 26 * mm, 24 * mm, 26 * mm, 22 * mm]))
    story.append(Spacer(1, 3 * mm))
    own = comp.get("own_brand_summary") or {}
    story.append(Paragraph(f"<b>StepsStone Brand Note:</b> {own.get('note', '')}", small_style))
    story.append(Spacer(1, 6 * mm))

    story.append(Paragraph("7. Data Sources, Methodology & Limitations", h1_style))
    plain_notes = [
        f"Data Source & Period: All search figures come from Google Ads Keyword Planner historical monthly estimates covering {period_label}. They are not real-time live searches.",
        "Rounding & Missing Values: Exact values are preserved in our database. Search volumes are rounded to whole numbers with thousands separators for readability, and growth/coverage figures show two decimal places. Keywords without reported monthly volume are shown as Unavailable rather than zero.",
        "Property Categories vs. Branded Searches: Generic property categories (apartments, plots, villas, commercial) are separated from competitor and developer brand searches to avoid distorting category demand.",
        "Geographic Audience: Chennai City and Tamil Nadu State search audiences are tracked separately and should not be treated as equivalent geographies. A location mentioned inside a keyword does not mean the searcher is physically located there.",
        "Advertising Competition vs. SEO: Google Ads competition reflects paid auction bidding intensity for advertisements, not organic search ranking difficulty.",
        "Business Interpretation: Higher search volume indicates stronger public search interest, not guaranteed buyer enquiries, property sales, or market share. Branded search share reflects only the tracked developer keywords in this report.",
    ]
    for note in plain_notes:
        story.append(Paragraph(f"• {note}", body_style))

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.2)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(14 * mm, 8 * mm, "StepsStone Intelligence Platform | Module 2 Search Intelligence (Confidential)")
        canvas.drawRightString(A4[0] - 14 * mm, 8 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()


def _format_period_range(periods: list[str]) -> str:
    valid = sorted(p for p in periods if p and p != "rolling_12m" and "-" in p)
    if not valid:
        return "N/A"
    months = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    def _lbl(p: str) -> str:
        try:
            y, m = p.split("-", 1)
            return f"{months[int(m) - 1]} {y}"
        except Exception:
            return p
    return f"{_lbl(valid[0])} to {_lbl(valid[-1])}"


def _style_sheet(ws, headers: list[str], header_row: int = 1) -> None:
    fill = PatternFill(start_color=FOREST_HEX, end_color=FOREST_HEX, fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=text)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
    ws.row_dimensions[header_row].height = 24
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{header_row}"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _apply_zebra(ws, start_row: int = 2) -> None:
    zebra = PatternFill(start_color=LIGHT_BG_HEX, end_color=LIGHT_BG_HEX, fill_type="solid")
    for r in range(start_row, ws.max_row + 1):
        if r % 2 == 0:
            for c in range(1, ws.max_column + 1):
                ws.cell(row=r, column=c).fill = zebra


def _autofit(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(48, max(12, max_len + 3))


def generate_management_excel_bytes(db: Session) -> bytes:
    """Generate professional 11-sheet formula-injection-safe StepsStone Excel Report."""
    from openpyxl.chart import BarChart, Reference
    from openpyxl.formatting.rule import CellIsRule

    ov = build_executive_overview(db)
    ins = build_deterministic_insights(db)
    comp = build_competitor_intelligence_snapshot(db)
    dq = ov.get("data_quality") or {}

    loc_map = {l.id: l.name for l in db.scalars(select(MonitoredLocation)).all()}
    all_kws = list(db.scalars(select(KeywordMaster).where(KeywordMaster.is_active.is_(True))).all())
    all_metrics = list(db.scalars(select(KeywordMetric).order_by(KeywordMetric.search_period.asc())).all())
    metrics_by_kw: dict[int, list[KeywordMetric]] = {}
    all_periods: set[str] = set()
    for m in all_metrics:
        metrics_by_kw.setdefault(m.keyword_id, []).append(m)
        if m.search_period and m.search_period != "rolling_12m":
            all_periods.add(m.search_period)

    period_label = _format_period_range(list(all_periods))
    generated_label = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    wb = Workbook()

    # 01. Executive Summary
    ws1 = wb.active
    ws1.title = "Executive Summary"
    ws1.merge_cells("A1:C1")
    title_cell = ws1["A1"]
    title_cell.value = "StepsStone — Chennai Real Estate Search & Market Intelligence Report"
    title_cell.fill = PatternFill(start_color=FOREST_HEX, end_color=FOREST_HEX, fill_type="solid")
    title_cell.font = Font(color="FFFFFF", bold=True, size=14)
    title_cell.alignment = Alignment(vertical="center", horizontal="left")
    ws1.row_dimensions[1].height = 30

    ws1.merge_cells("A2:C2")
    sub_cell = ws1["A2"]
    sub_cell.value = f"Reporting Period: {period_label} | Generated: {generated_label} | Source: Google Ads REST API v26 (Historical Monthly)"
    sub_cell.fill = PatternFill(start_color=GOLD_HEX, end_color=GOLD_HEX, fill_type="solid")
    sub_cell.font = Font(color="FFFFFF", bold=True, size=10)
    ws1.row_dimensions[2].height = 20

    _style_sheet(ws1, ["Key Metric", "Value", "Business Context / Notes"], header_row=4)
    monthly_kw_count = sum(
        1
        for k in all_kws
        if any(m.search_period != "rolling_12m" and m.average_monthly_searches is not None for m in metrics_by_kw.get(k.id, []))
    )
    unavail_kw_count = sum(
        1
        for k in all_kws
        if metrics_by_kw.get(k.id)
        and not any(m.search_period != "rolling_12m" and m.average_monthly_searches is not None for m in metrics_by_kw.get(k.id, []))
    )
    pending_kw_count = max(0, len(all_kws) - monthly_kw_count - unavail_kw_count)
    cov_pct = round((monthly_kw_count / len(all_kws)) * 100, 1) if all_kws else 0.0

    for row in [
        ["Reporting Period", period_label, "Historical monthly Google Ads search volumes (not live real-time searches)"],
        ["Total Active Keywords", len(all_kws), "Includes curated and custom tracked keywords"],
        ["Collected Keywords", monthly_kw_count, "Keywords with valid monthly historical volume"],
        ["Unavailable Keywords", unavail_kw_count, "Researched; Google Ads did not return monthly volume (preserved as NULL)"],
        ["Pending Keywords", pending_kw_count, "Keywords awaiting initial collection"],
        ["Monthly Data Coverage %", cov_pct / 100.0, "Collected / Total Active Keywords"],
        ["Total Metric Records", len(all_metrics), "PostgreSQL historical + rolling placeholder records"],
        ["Monitored Locations", ov["total_corridors"], "12 Chennai corridors tracked"],
        ["Rising Keywords", ov["rising_keywords_count"], "Observed-period growth >= +10%"],
        ["Declining Keywords", ov["declining_keywords_count"], "Observed-period growth <= -10%"],
    ]:
        ws1.append([_safe_csv_cell(x) for x in row])
    ws1.cell(row=10, column=2).number_format = "0.00%"
    _apply_zebra(ws1, start_row=5)
    _autofit(ws1)

    # 02. Location Intelligence
    ws2 = wb.create_sheet("Location Intelligence")
    _style_sheet(ws2, ["Corridor", "Geo Target", "Assigned", "Collected", "Coverage %", "Generic Mean", "Competitor Mean", "Combined Mean", "Opportunity", "Confidence", "Ranked"])
    for c in ov.get("corridors") or []:
        ws2.append([
            _safe_csv_cell(c["location_name"]), _safe_csv_cell((c.get("geo_scope") or {}).get("geo_target")),
            c.get("assigned_keyword_count"), c.get("collected_keyword_count"), c.get("data_coverage_pct"),
            c.get("generic_mean_monthly_searches"), c.get("competitor_mean_monthly_searches"),
            c.get("mean_monthly_searches"), c.get("opportunity_score"), c.get("confidence_score"),
            "Yes" if c.get("is_ranked") else "No",
        ])
    _apply_zebra(ws2)
    _autofit(ws2)

    # 03. Customer Search Demand (Collected first, sorted by Avg Monthly descending)
    ws3 = wb.create_sheet("Customer Search Demand")
    _style_sheet(ws3, ["Rank", "Search Keyword", "Property Category", "Associated Location", "Search Audience", "Avg Monthly Searches", "Latest Monthly Searches", "Growth %", "Ad Competition", "Low Bid (INR)", "High Bid (INR)", "Collection Status", "Last Updated"])
    demand_rows = []
    for kw in all_kws:
        ms = metrics_by_kw.get(kw.id, [])
        monthly = sorted(
            [m for m in ms if m.search_period != "rolling_12m" and m.average_monthly_searches is not None],
            key=lambda x: x.search_period,
        )
        if not ms:
            st = "Pending"
        elif not monthly:
            st = "Unavailable"
        else:
            st = "Collected"
        vols = [m.average_monthly_searches for m in monthly if m.average_monthly_searches is not None]
        avg_v = round(sum(vols) / len(vols), 1) if vols else None
        latest_v = vols[-1] if vols else None
        growth = round(((vols[-1] - vols[0]) / vols[0]) * 100, 1) / 100.0 if len(vols) >= 2 and vols[0] > 0 else None
        latest_m = monthly[-1] if monthly else (ms[-1] if ms else None)
        demand_rows.append((
            0 if st == "Collected" else (1 if st == "Unavailable" else 2),
            -(avg_v if avg_v is not None else -1),
            kw, avg_v, latest_v, growth, latest_m, st,
        ))
    demand_rows.sort(key=lambda r: (r[0], r[1], r[2].keyword.lower()))
    rank = 1
    for _ord, _neg, kw, avg_v, latest_v, growth, latest_m, st in demand_rows:
        ws3.append([
            rank if st == "Collected" else "—",
            _safe_csv_cell(kw.keyword),
            _safe_csv_cell(kw.category),
            _safe_csv_cell(loc_map.get(kw.location_id) if kw.location_id else "Chennai (City-Wide)"),
            _safe_csv_cell(kw.target_geo_constant or "geoTargetConstants/1007809"),
            avg_v,
            latest_v,
            growth,
            _safe_csv_cell(latest_m.competition_level if latest_m else "Not Reported"),
            round(latest_m.low_top_of_page_bid_micros / 1_000_000, 2) if latest_m and latest_m.low_top_of_page_bid_micros is not None else None,
            round(latest_m.high_top_of_page_bid_micros / 1_000_000, 2) if latest_m and latest_m.high_top_of_page_bid_micros is not None else None,
            st,
            latest_m.collected_at.strftime("%Y-%m-%d") if latest_m and latest_m.collected_at else "",
        ])
        r_idx = ws3.max_row
        if avg_v is not None:
            ws3.cell(row=r_idx, column=6).number_format = "#,##0"
        if latest_v is not None:
            ws3.cell(row=r_idx, column=7).number_format = "#,##0"
        if growth is not None:
            ws3.cell(row=r_idx, column=8).number_format = "+0.00%;-0.00%;0.00%"
        if st == "Collected":
            rank += 1
    # Conditional formatting for positive/negative growth
    ws3.conditional_formatting.add(
        f"H2:H{ws3.max_row}",
        CellIsRule(operator="greaterThan", formula=["0"], font=Font(color="15803D", bold=True)),
    )
    ws3.conditional_formatting.add(
        f"H2:H{ws3.max_row}",
        CellIsRule(operator="lessThan", formula=["0"], font=Font(color="DC2626", bold=True)),
    )
    _apply_zebra(ws3)
    _autofit(ws3)

    # 04. Property Categories (New executive schema, branded separated)
    generic_cats, branded_cats = _build_property_category_rows(all_kws, metrics_by_kw)
    ws4 = wb.create_sheet("Property Categories")
    _style_sheet(
        ws4,
        [
            "Property Category",
            "Tracked Keywords",
            "Keywords with Available Data",
            "Keywords with Unavailable Data",
            "Historical Data Coverage (%)",
            "Average Monthly Searches per Keyword",
            "Search Growth (%)",
            "Data Confidence",
        ],
    )
    for c in generic_cats:
        ws4.append([
            _safe_csv_cell(c["category"]),
            c["tracked_keywords"],
            c["available_keywords"],
            c["unavailable_keywords"],
            c["coverage_pct"] / 100.0,
            c["avg_monthly_per_kw"],
            (c["growth_pct"] / 100.0) if c["growth_pct"] is not None else None,
            c["confidence"],
        ])
        ri = ws4.max_row
        ws4.cell(row=ri, column=5).number_format = "0.00%"
        if c["avg_monthly_per_kw"] is not None:
            ws4.cell(row=ri, column=6).number_format = "#,##0"
        if c["growth_pct"] is not None:
            ws4.cell(row=ri, column=7).number_format = "+0.00%;-0.00%;0.00%"
    if branded_cats:
        for c in branded_cats:
            ws4.append([
                _safe_csv_cell(f"{c['category']} (Branded — Separate)"),
                c["tracked_keywords"],
                c["available_keywords"],
                c["unavailable_keywords"],
                c["coverage_pct"] / 100.0,
                c["avg_monthly_per_kw"],
                (c["growth_pct"] / 100.0) if c["growth_pct"] is not None else None,
                c["confidence"],
            ])
            ri = ws4.max_row
            ws4.cell(row=ri, column=5).number_format = "0.00%"
            if c["avg_monthly_per_kw"] is not None:
                ws4.cell(row=ri, column=6).number_format = "#,##0"
            if c["growth_pct"] is not None:
                ws4.cell(row=ri, column=7).number_format = "+0.00%;-0.00%;0.00%"
    ws4.conditional_formatting.add(
        f"G2:G{ws4.max_row}",
        CellIsRule(operator="greaterThan", formula=["0"], font=Font(color="15803D", bold=True)),
    )
    ws4.conditional_formatting.add(
        f"G2:G{ws4.max_row}",
        CellIsRule(operator="lessThan", formula=["0"], font=Font(color="DC2626", bold=True)),
    )
    _apply_zebra(ws4)
    _autofit(ws4)

    # Native Excel Bar Chart on Executive Summary showing Generic Property Category demand
    generic_chart_end = min(1 + len(generic_cats), 11)
    if generic_chart_end >= 3:
        chart = BarChart()
        chart.type = "col"
        chart.title = "Average Monthly Searches per Keyword (Generic Categories)"
        chart.y_axis.title = "Avg Searches / Keyword"
        data_ref = Reference(ws4, min_col=6, min_row=1, max_row=generic_chart_end)
        cats_ref = Reference(ws4, min_col=1, min_row=2, max_row=generic_chart_end)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.legend = None
        chart.height = 10
        chart.width = 20
        ws1.add_chart(chart, "E4")

    # 05. Monthly Search Trends (fixed exact keys from build_executive_overview)
    ws5 = wb.create_sheet("Monthly Search Trends")
    _style_sheet(ws5, ["Period", "Mean Monthly Searches", "Total Observed Volume", "Keywords Reporting"])
    for t in ov.get("monthly_trends") or []:
        ws5.append([
            _safe_csv_cell(t.get("search_period")),
            t.get("avg_monthly_searches"),
            t.get("total_monthly_searches"),
            t.get("keyword_count"),
        ])
        ri = ws5.max_row
        if t.get("avg_monthly_searches") is not None:
            ws5.cell(row=ri, column=2).number_format = "#,##0"
        if t.get("total_monthly_searches") is not None:
            ws5.cell(row=ri, column=3).number_format = "#,##0"
    _apply_zebra(ws5)
    _autofit(ws5)

    # 06. Rising and Declining
    ws6 = wb.create_sheet("Rising and Declining")
    _style_sheet(ws6, ["Direction", "Keyword", "Location", "Category", "Latest Avg / Mo", "Observed Growth %"])
    for k in ov.get("rising_keywords") or []:
        ws6.append(["Rising", _safe_csv_cell(k.get("keyword")), _safe_csv_cell(k.get("location_name")), _safe_csv_cell(k.get("category")), k.get("latest_avg_monthly_searches"), k.get("observed_period_growth_pct")])
    for k in ov.get("declining_keywords") or []:
        ws6.append(["Declining", _safe_csv_cell(k.get("keyword")), _safe_csv_cell(k.get("location_name")), _safe_csv_cell(k.get("category")), k.get("latest_avg_monthly_searches"), k.get("observed_period_growth_pct")])
    _apply_zebra(ws6)
    _autofit(ws6)

    # 07. Competitor Intelligence
    ws7 = wb.create_sheet("Competitor Intelligence")
    _style_sheet(ws7, ["Brand", "Own Brand", "Segment", "Tracked Kws", "Valid Data Kws", "Coverage %", "Calc Avg", "Google Avg", "Ad Comp.", "Confidence"])
    for b in comp.get("brands") or []:
        ws7.append([
            _safe_csv_cell(b["name"]), "Yes" if b["is_own_brand"] else "No", _safe_csv_cell(b["segment_focus"]),
            b["tracked_keyword_count"], b["keywords_with_valid_data"], b["data_coverage_pct"],
            b["calculated_avg_monthly_searches"], b["google_reported_avg_searches"],
            _safe_csv_cell(b["advertising_competition"]), b["confidence_score"],
        ])
    _apply_zebra(ws7)
    _autofit(ws7)

    # 08. StepsStone Brand Analysis
    ws8 = wb.create_sheet("StepsStone Brand Analysis")
    _style_sheet(ws8, ["Metric", "Value"])
    own = comp.get("own_brand_summary") or {}
    for k, v in own.items():
        ws8.append([_safe_csv_cell(k), _safe_csv_cell(v)])
    _apply_zebra(ws8)
    _autofit(ws8)

    # 09. Business Opportunities
    ws9 = wb.create_sheet("Business Opportunities")
    _style_sheet(ws9, ["Keyword", "Category", "Scope", "Mean / Mo", "Ad Competition", "Comp Index", "Low Bid", "High Bid", "Currency"])
    for s in ins.get("advertising_opportunities") or []:
        ws9.append([
            _safe_csv_cell(s["keyword"]), _safe_csv_cell(s["category"]), _safe_csv_cell(s["location_name"]),
            s["mean_monthly_searches"], _safe_csv_cell(s["competition_level"]), s["competition_index"],
            s["low_bid_amount"], s["high_bid_amount"], _safe_csv_cell(s["currency_code"]),
        ])
    _apply_zebra(ws9)
    _autofit(ws9)

    # 10. Data Quality
    ws10 = wb.create_sheet("Data Quality")
    _style_sheet(ws10, ["Metric", "Value"])
    for k, v in dq.items():
        ws10.append([_safe_csv_cell(k), _safe_csv_cell(v)])
    _apply_zebra(ws10)
    _autofit(ws10)

    # 11. Source and Methodology
    ws11 = wb.create_sheet("Source and Methodology")
    _style_sheet(ws11, ["Topic", "Description"])
    ws11.append(["Reporting Period", period_label])
    ws11.append(["Generated At", generated_label])
    ws11.append(["Google Ads Source", "Google Ads REST API v26 (KeywordPlanIdeaService, Read-Only Historical Monthly)"])
    ws11.append(["Advertising vs SEO", "Competition level & index reflect paid Google Ads auction intensity, NOT organic SEO difficulty."])
    ws11.append(["Null Value Policy", "Unavailable search volumes are preserved as NULL / blank and never converted to zero."])
    ws11.append(["Audience Separation", "Chennai City (geoTargetConstants/1007809) and Tamil Nadu State (geoTargetConstants/20469) are maintained separately."])
    for lim in ins.get("limitations") or []:
        ws11.append(["Limitation", _safe_csv_cell(lim)])
    _apply_zebra(ws11)
    _autofit(ws11)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
