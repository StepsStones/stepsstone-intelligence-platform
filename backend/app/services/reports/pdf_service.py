"""Professional ReportLab PDF generator for individual and consolidated intelligence reports."""

import io
from datetime import datetime, timezone
from typing import Any, Sequence
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectLocationMapping,
)
from app.models.research_engine import ProjectEvidenceClaim, ProjectMedia


class _NumberedCanvas(canvas.Canvas):
    """Adds corporate StepsStone headers and 'Page X of Y' footers across PDF pages."""

    def __init__(
        self,
        *args: Any,
        footer_label: str = "StepsStone Intelligence Platform",
        header_label: str = "STEPSSTONE PROMOTERS PVT. LTD. | CHENNAI INFRASTRUCTURE INTELLIGENCE",
        generated_label: str = "",
        **kwargs: Any,
    ):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._footer_label = _winansi_safe(footer_label)
        self._header_label = _winansi_safe(header_label)
        self._generated_label = _winansi_safe(generated_label)

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, page_count: int) -> None:
        self.saveState()
        width, height = getattr(self, "_pagesize", A4)
        margin_x = 12 * mm
        if self._pageNumber > 1:
            self.setFont("Helvetica-Bold", 7.4)
            self.setFillColor(colors.HexColor("#0F294A"))
            self.drawString(margin_x, height - 9.0 * mm, self._header_label)
            if self._generated_label:
                self.setFont("Helvetica", 7.4)
                self.setFillColor(colors.HexColor("#475569"))
                self.drawRightString(width - margin_x, height - 9.0 * mm, self._generated_label)
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(margin_x, height - 10.6 * mm, width - margin_x, height - 10.6 * mm)

        self.setFont("Helvetica", 7.4)
        self.setFillColor(colors.HexColor("#64748B"))
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(margin_x, 10.5 * mm, width - margin_x, 10.5 * mm)
        self.drawString(margin_x, 6.5 * mm, self._footer_label[:105])
        self.drawRightString(width - margin_x, 6.5 * mm, f"Page {self._pageNumber} of {page_count}")
        self.restoreState()


def _winansi_safe(text: Any) -> str:
    """Normalize characters absent from Helvetica WinAnsi so tofu glyphs never render."""
    raw = str(text or "")
    replacements = {
        "\u20b9": "Rs. ",
        "\ufffd": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "--",
        "\u2192": "->",
        "\u2022": "*",
        "\u00a0": " ",
        "\u200b": "",
    }
    for src, dst in replacements.items():
        raw = raw.replace(src, dst)
    return raw.encode("latin-1", errors="replace").decode("latin-1")


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    safe = escape(_winansi_safe(text)).replace("\n", "<br/>")
    return Paragraph(safe, style)


def _markup_p(xml_text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_winansi_safe(xml_text), style)


def _link_p(label: Any, url: str, style: ParagraphStyle, *, suffix: str = "") -> Paragraph:
    clean_url = (url or "").strip()
    if clean_url.startswith(("http://", "https://")):
        href_attr = escape(clean_url, {'"': "&quot;"})
        lbl = escape(_winansi_safe(label or clean_url))
        suf = escape(_winansi_safe(suffix)) if suffix else ""
        return Paragraph(f'<link href="{href_attr}" color="#1D4ED8"><u>{lbl}</u></link>{suf}', style)
    return _p(f"{label}{suffix}", style)


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle(
            "BrandTag",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            textColor=colors.HexColor("#93C5FD"),
            spaceAfter=4,
        ),
        "cover_banner_title": ParagraphStyle(
            "CoverBannerTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=24,
            textColor=colors.white,
            spaceAfter=4,
        ),
        "cover_banner_sub": ParagraphStyle(
            "CoverBannerSub",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=13,
            textColor=colors.HexColor("#E2E8F0"),
        ),
        "cover_title": ParagraphStyle(
            "CoverTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=19,
            leading=24,
            textColor=colors.HexColor("#0F294A"),
            spaceAfter=6,
        ),
        "cover_sub": ParagraphStyle(
            "CoverSub",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#475569"),
            spaceAfter=10,
        ),
        "h2": ParagraphStyle(
            "SectionH2",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=16,
            textColor=colors.HexColor("#0F294A"),
            spaceBefore=10,
            spaceAfter=5,
        ),
        "h3": ParagraphStyle(
            "SectionH3",
            parent=base["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13.5,
            textColor=colors.HexColor("#1E3A8A"),
            spaceBefore=7,
            spaceAfter=3,
        ),
        "proj_banner": ParagraphStyle(
            "ProjectBannerTitle",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14.5,
            textColor=colors.white,
        ),
        "proj_meta": ParagraphStyle(
            "ProjectBannerMeta",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.2,
            leading=11,
            textColor=colors.HexColor("#DBEAFE"),
        ),
        "body": ParagraphStyle(
            "BodyText",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.0,
            leading=13,
            textColor=colors.HexColor("#1E293B"),
            spaceAfter=5,
        ),
        "muted": ParagraphStyle(
            "MutedNote",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.2,
            leading=11.5,
            textColor=colors.HexColor("#64748B"),
            spaceAfter=5,
        ),
        "warn_box": ParagraphStyle(
            "WarnBox",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.4,
            leading=11.5,
            textColor=colors.HexColor("#92400E"),
        ),
        "th": ParagraphStyle(
            "TableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.3,
            leading=11,
            textColor=colors.white,
        ),
        "td": ParagraphStyle(
            "TableCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=11,
            textColor=colors.HexColor("#1E293B"),
        ),
        "td_bold": ParagraphStyle(
            "TableCellBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=11,
            textColor=colors.HexColor("#0F294A"),
        ),
        "th_compact": ParagraphStyle(
            "TableHeaderCompact",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.0,
            leading=8.8,
            textColor=colors.white,
        ),
        "td_compact": ParagraphStyle(
            "TableCellCompact",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=6.8,
            leading=8.5,
            textColor=colors.HexColor("#1E293B"),
        ),
        "td_compact_bold": ParagraphStyle(
            "TableCellCompactBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=6.8,
            leading=8.5,
            textColor=colors.HexColor("#0F294A"),
        ),
        "td_tight": ParagraphStyle(
            "TableCellTight",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=6.4,
            leading=7.8,
            textColor=colors.HexColor("#1E293B"),
        ),
        "td_tight_bold": ParagraphStyle(
            "TableCellTightBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=6.4,
            leading=7.8,
            textColor=colors.HexColor("#0F294A"),
        ),
        "td_reg": ParagraphStyle(
            "TableCellReg",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=5.8,
            leading=7.0,
            textColor=colors.HexColor("#1E293B"),
        ),
        "td_reg_bold": ParagraphStyle(
            "TableCellRegBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=5.8,
            leading=7.0,
            textColor=colors.HexColor("#0F294A"),
        ),
        "td_url": ParagraphStyle(
            "TableCellUrl",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=5.7,
            leading=6.8,
            textColor=colors.HexColor("#1E293B"),
            wordWrap="CJK",
        ),
    }


def _styled_table(
    data: list[list[Any]],
    col_widths: list[float],
    *,
    repeat_rows: int = 1,
    header_bg: str = "#0F294A",
    pad_x: float = 6,
    pad_y: float = 4.5,
) -> Table:
    tbl = Table(data, colWidths=col_widths, repeatRows=repeat_rows)
    style_cmds: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("LEFTPADDING", (0, 0), (-1, -1), pad_x),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad_x),
        ("TOPPADDING", (0, 0), (-1, -1), pad_y),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_y),
    ]
    if repeat_rows > 0:
        style_cmds.extend(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_bg)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    else:
        style_cmds.append(("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]))
    tbl.setStyle(TableStyle(style_cmds))
    return tbl


def generate_project_report_pdf(
    *,
    project: InfrastructureProject,
    report: AIAnalysis,
    sources: Sequence[InfrastructureSource],
    claims: Sequence[ProjectEvidenceClaim],
    media_items: Sequence[ProjectMedia],
    location_mappings: Sequence[ProjectLocationMapping],
) -> bytes:
    """Render an individual infrastructure intelligence report (vN) to PDF bytes."""
    buf = io.BytesIO()
    styles = _build_styles()
    ver = getattr(report, "version_number", 1) or 1
    gen_ts = (
        report.created_at.strftime("%Y-%m-%d %H:%M UTC")
        if getattr(report, "created_at", None)
        else datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=20 * mm,
        title=report.report_title or f"{project.project_name} (v{ver})",
        author="StepsStone Intelligence Platform",
    )

    story: list[Any] = []

    # ------------------------------------------------------------------
    # Cover Page
    # ------------------------------------------------------------------
    story.append(Spacer(1, 14 * mm))
    story.append(_p("STEPSSTONE PROMOTERS PVT. LTD. • INFRASTRUCTURE INTELLIGENCE ENGINE", styles["brand"]))
    story.append(_p(report.report_title or project.project_name, styles["cover_title"]))
    story.append(
        _p(
            f"Category: {project.category}  |  Report Version: v{ver}  |  Generated: {gen_ts}",
            styles["cover_sub"],
        )
    )

    cost_display = (
        f"${report.estimated_cost_usd:.4f} USD"
        if getattr(report, "estimated_cost_usd", None) is not None
        else "Unavailable (rate not configured)"
    )
    tok_display = str(report.total_tokens) if getattr(report, "total_tokens", None) is not None else "Unavailable"

    cover_rows = [
        [_p("Attribute", styles["th"]), _p("Recorded Value", styles["th"])],
        [_p("Project Name", styles["td"]), _p(project.project_name, styles["td"])],
        [_p("Infrastructure Category", styles["td"]), _p(project.category, styles["td"])],
        [_p("Current Status / Verification", styles["td"]), _p(f"{project.status} / {project.verification_status}", styles["td"])],
        [_p("Implementing Authority", styles["td"]), _p(project.announcing_authority or "Not available", styles["td"])],
        [_p("Primary Location / District", styles["td"]), _p(f"{project.primary_location or 'N/A'} / {project.district or 'N/A'}", styles["td"])],
        [_p("Estimated Cost", styles["td"]), _p(project.estimated_cost or "Not available", styles["td"])],
        [_p("Expected Completion", styles["td"]), _p(project.expected_completion_date or "Not available", styles["td"])],
        [_p("Report Version / Confidence", styles["td"]), _p(f"v{ver} • {report.confidence_level.upper()} ({report.confidence_score})", styles["td"])],
        [_p("AI Model / Tokens / Est. Cost", styles["td"]), _p(f"{report.model_used or 'N/A'} • {tok_display} tokens • {cost_display}", styles["td"])],
    ]
    story.append(_styled_table(cover_rows, [52 * mm, 122 * mm]))
    story.append(Spacer(1, 8 * mm))
    story.append(_p("Executive Summary", styles["h2"]))
    story.append(_p(report.executive_summary, styles["body"]))
    story.append(Spacer(1, 6 * mm))
    story.append(_p(f"Notice & Disclaimer: {report.disclaimer}", styles["muted"]))
    story.append(PageBreak())

    # ------------------------------------------------------------------
    # Dynamic Report Sections
    # ------------------------------------------------------------------
    sections: list[dict[str, Any]] = list(getattr(report, "sections_json", None) or [])
    if not sections:
        sections = [
            {"title": "Executive Summary", "content": report.executive_summary},
            {"title": "Infrastructure Details", "content": report.infrastructure_details},
            {"title": "Geographic Relevance", "content": report.geographic_relevance},
            {"title": "Connectivity Benefits", "content": report.connectivity_benefits},
            {"title": "Real Estate Opportunities", "content": report.real_estate_opportunities},
            {"title": "Risks and Limitations", "content": report.risks_and_limitations},
            {"title": "Recommended Monitoring Action", "content": report.recommended_monitoring_action},
        ]

    for idx, sec in enumerate(sections, start=1):
        title = sec.get("title") or f"Section {idx}"
        content = sec.get("content") or "Not available."
        story.append(_p(f"{idx}. {title}", styles["h2"]))
        story.append(_p(content, styles["body"]))

    # ------------------------------------------------------------------
    # Geographic Impact Table
    # ------------------------------------------------------------------
    story.append(_p("StepsStone Monitored Corridor Impact Matrix", styles["h2"]))
    if location_mappings:
        geo_data = [
            [
                _p("Location", styles["th"]),
                _p("Impact Classification", styles["th"]),
                _p("Evidence Basis", styles["th"]),
            ]
        ]
        for m in location_mappings:
            loc_name = m.location.name if getattr(m, "location", None) else f"Location #{m.location_id}"
            cls_label = getattr(m, "impact_classification", None) or m.relevance_type
            basis = getattr(m, "evidence_basis", None) or m.distance_note or m.impact_summary or "Corridor association"
            geo_data.append([_p(loc_name, styles["td"]), _p(cls_label, styles["td"]), _p(basis, styles["td"])])
        story.append(_styled_table(geo_data, [34 * mm, 44 * mm, 96 * mm]))
    else:
        story.append(_p("No monitored StepsStone location mapping established for this project.", styles["muted"]))

    # ------------------------------------------------------------------
    # Verified Visual Media Attribution Table (Zero Fake Photos)
    # ------------------------------------------------------------------
    verified_media = [m for m in media_items if m.is_verified]
    story.append(_p("Verified Images, Designs & Route Maps", styles["h2"]))
    if verified_media:
        media_data = [
            [
                _p("Type & Status", styles["th"]),
                _p("Title & Attribution", styles["th"]),
                _p("Source Organization & URL", styles["th"]),
            ]
        ]
        for m in verified_media:
            date_str = f" ({m.published_or_captured_date.isoformat()})" if m.published_or_captured_date else ""
            media_data.append(
                [
                    _p(f"{m.media_type} [{m.verification_status}]", styles["td"]),
                    _p(f"{m.title or 'Visual item'}{date_str}\n{m.attribution_note or ''}", styles["td"]),
                    _p(f"{m.source_organization or 'Attributed'}\n{m.media_url}", styles["td"]),
                ]
            )
        story.append(_styled_table(media_data, [38 * mm, 64 * mm, 72 * mm]))
    else:
        story.append(
            _p(
                "No verified construction photographs or official alignment maps are stored. Fake or unverified visuals are excluded.",
                styles["muted"],
            )
        )

    # ------------------------------------------------------------------
    # Sources & Evidence Claims Audit Table
    # ------------------------------------------------------------------
    story.append(_p("Sources & Evidence Audit References", styles["h2"]))
    if sources:
        src_data = [
            [
                _p("Organization / Domain", styles["th"]),
                _p("Verification", styles["th"]),
                _p("Title & URL", styles["th"]),
            ]
        ]
        for s in sources:
            src_data.append(
                [
                    _p(getattr(s, "source_organization", None) or s.source_domain or "Unknown", styles["td"]),
                    _p(getattr(s, "verification_status", None) or ("verified" if s.is_official else "unverified"), styles["td"]),
                    _p(f"{s.source_title or 'Source'}\n{s.source_url}", styles["td"]),
                ]
            )
        story.append(_styled_table(src_data, [42 * mm, 28 * mm, 104 * mm]))
    else:
        story.append(_p("No sources recorded yet.", styles["muted"]))

    if claims:
        story.append(_p("Granular Evidence & Conflicting Claims Log", styles["h2"]))
        claim_data = [
            [
                _p("Category", styles["th"]),
                _p("Claim & Attribution", styles["th"]),
                _p("Verification / Conflict", styles["th"]),
            ]
        ]
        for c in claims:
            flag = f"{c.verification_status}" + (f" | CONFLICT: {c.conflict_explanation or 'yes'}" if c.is_conflicting else "")
            claim_data.append(
                [
                    _p(c.claim_category, styles["td"]),
                    _p(f"{c.claim_text}\n({c.source_organization or c.source_url})", styles["td"]),
                    _p(flag, styles["td"]),
                ]
            )
        story.append(_styled_table(claim_data, [30 * mm, 92 * mm, 52 * mm]))

    footer_text = f"StepsStone Intelligence Platform • Project #{project.id} Report v{ver}"
    doc.build(
        story,
        canvasmaker=lambda *a, **kw: _NumberedCanvas(*a, footer_label=footer_text, **kw),
    )
    return buf.getvalue()


_NEWS_DOMAINS_LOCAL = {
    "dtnext.in",
    "newindianexpress.com",
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "deccanherald.com",
    "livemint.com",
    "business-standard.com",
    "moneycontrol.com",
    "economictimes.indiatimes.com",
    "ndtv.com",
    "thenewsminute.com",
    "news18.com",
    "indiatoday.in",
    "financialexpress.com",
    "businesstoday.in",
}

_GENERIC_PATHS_LOCAL = {
    "",
    "/index.html",
    "/index.htm",
    "/index.php",
    "/index.aspx",
    "/default.aspx",
    "/home",
    "/tender",
    "/tenders",
    "/cmrl-profile",
    "/sector",
    "/nit-project/consultancy",
    "/projects",
    "/about",
    "/welcome",
}

_GENERIC_TITLES_LOCAL = {
    "",
    "official source",
    "source",
    "source link",
    "home",
    "welcome",
    "homepage",
    "website",
    "consultancy",
    "tender | cmrl - welcome to chennai metro rail",
    "cmrl profile | cmrl - welcome to chennai metro rail",
    "sipcot | state industries promotion corporation of tamil nadu",
}


def _trim(val: Any, max_len: int) -> str:
    txt = " ".join(str(val or "").split())
    if len(txt) <= max_len:
        return txt
    return txt[: max(0, max_len - 3)].rstrip() + "..."


def _classify_source_item(src: Any) -> tuple[bool, bool, bool, str]:
    """Return (eff_is_official, is_project_specific_official, is_generic_portal, label)."""
    from urllib.parse import urlparse

    url = (getattr(src, "source_url", None) or "").strip()
    title = (getattr(src, "source_title", None) or "").strip()
    domain = (getattr(src, "source_domain", None) or "").strip().lower()
    st = (getattr(src, "source_type", None) or "").strip().lower()
    parsed = urlparse(url)
    dom = domain or parsed.netloc.lower()
    dom = dom[4:] if dom.startswith("www.") else dom

    is_news = st in {"news", "media", "press_article", "news_aggregator"} or any(
        dom == nd or dom.endswith(f".{nd}") for nd in _NEWS_DOMAINS_LOCAL
    )
    eff_off = bool(getattr(src, "is_official", False)) and not is_news
    path = (parsed.path or "/").rstrip("/").lower()
    norm_t = " ".join(title.lower().split())
    is_gen = (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or (path in _GENERIC_PATHS_LOCAL and not parsed.query)
        or (
            norm_t in _GENERIC_TITLES_LOCAL
            and not (
                path.endswith(".pdf")
                or "prid=" in (parsed.query or "").lower()
                or "/nit/" in path
            )
        )
    )
    is_spec = eff_off and not is_gen and bool(title) and norm_t not in _GENERIC_TITLES_LOCAL
    if is_spec:
        lbl = "Official"
    elif eff_off and is_gen:
        lbl = "Official (General Portal)"
    elif eff_off:
        lbl = "Official (Unverified Title)"
    else:
        lbl = "Secondary News"
    return eff_off, is_spec, is_gen, lbl


def _build_detailed_project_dict(proj: InfrastructureProject) -> dict[str, Any]:
    """Fallback adapter if caller supplies raw ORM projects without detailed_projects dict."""
    from app.services.intelligence.business_impact_service import build_project_business_impact

    imp = build_project_business_impact(proj)
    return {
        "id": proj.id,
        "project_name": proj.project_name,
        "category": proj.category,
        "cycle_tag": "Tracked Portfolio",
        "primary_location": proj.primary_location or "Not specified",
        "district": proj.district or "Not specified",
        "related_corridors": imp["impact_area"]["direct_corridors"] + imp["impact_area"]["corridor_associations"],
        "announcing_authority": proj.announcing_authority or "Not specified",
        "description": proj.description or "No detailed technical description stored.",
        "status": proj.status,
        "previous_status": None,
        "verification_status": proj.verification_status,
        "confidence_label": (
            f"{imp['ai_confidence_level']} ({int(round(imp['ai_confidence_score'] * 100))}%)"
            if imp.get("ai_confidence_score") is not None
            else (imp.get("ai_confidence_level") or "Unassessed")
        ),
        "last_updated": proj.last_researched_at.strftime("%Y-%m-%d %H:%M UTC") if proj.last_researched_at else "Unavailable",
        "announcement_date": proj.announcement_date.isoformat() if proj.announcement_date else "Not available",
        "expected_completion_date": proj.expected_completion_date or "Not available",
        "latest_progress": proj.latest_lifecycle_event or "No separate progress milestone logged",
        "status_transitions": [],
        "estimated_cost": proj.estimated_cost or "Not available",
        "approved_budget": "Not separately recorded",
        "tender_value": "No linked tender award/value recorded",
        "funding_authority": proj.announcing_authority or "Not separately attributed",
        "financial_source": imp["official_source_url"] or (imp["all_sources"][0]["url"] if imp["all_sources"] else None),
        "direct_locations": imp["impact_area"]["direct_corridors"],
        "corridor_associations": imp["impact_area"]["corridor_associations"],
        "nearby_locations": imp["impact_area"]["nearby_locations"],
        "location_mapping_details": [],
        "connectivity_benefits": imp["impact_area"]["connectivity_impact"],
        "real_estate_relevance": proj.real_estate_impact or imp["stepsstone_relevance"]["residential_plot_opportunities"],
        "has_conflicting_claims": bool(proj.has_conflicting_claims),
        "has_official_project_specific_source": imp["has_official_project_specific_source"],
        "official_source_title": imp["official_source_title"],
        "official_source_url": imp["official_source_url"],
        "official_source_authority": imp.get("official_source_authority"),
        "official_source_date": imp.get("official_source_date"),
        "official_source_classification": imp.get("official_source_classification"),
        "official_source_verification": imp.get("official_source_verification"),
        "official_sources": imp["official_sources"],
        "generic_portal_sources": imp["generic_portal_sources"],
        "secondary_sources": imp["secondary_sources"],
        "missing_fields": imp["missing_fields"],
        "sources": imp["all_sources"],
        "ai_summary_source": imp["ai_summary_source"],
        "ai_summary_label": imp["ai_summary_label"],
        "ai_summary_text": imp["ai_summary_text"],
        "ai_analyst_assessment": imp["ai_analyst_assessment"],
        "impact_area": imp["impact_area"],
        "stepsstone_relevance": imp["stepsstone_relevance"],
        "next_milestone": imp["next_milestone"],
    }


def _make_bar_chart_drawing(
    title: str,
    items: list[tuple[str, int, str]],
    *,
    width_mm: float = 90.0,
    height_mm: float = 44.0,
) -> Drawing:
    """Crisp vector horizontal bar chart rendered strictly from real database counts."""
    w = width_mm * mm
    h = height_mm * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=colors.HexColor("#F8FAFC"), strokeColor=colors.HexColor("#CBD5E1"), strokeWidth=0.6))
    d.add(String(6, h - 12, _winansi_safe(title), fontName="Helvetica-Bold", fontSize=7.5, fillColor=colors.HexColor("#0F294A")))
    d.add(Line(6, h - 16, w - 6, h - 16, strokeColor=colors.HexColor("#E2E8F0"), strokeWidth=0.5))

    rows = items[:7]
    max_val = max([v for _, v, _ in rows] or [1]) or 1
    top_y = h - 22
    row_h = min(14.0, max(9.5, (top_y - 6) / max(1, len(rows))))
    label_w = w * 0.54
    bar_x = label_w + 4
    bar_max_w = w - bar_x - 20

    for idx, (lbl, val, hex_col) in enumerate(rows):
        y = top_y - idx * row_h - 8
        d.add(String(6, y + 1.5, _winansi_safe(_trim(lbl, 34)), fontName="Helvetica", fontSize=6.0, fillColor=colors.HexColor("#1E293B")))
        d.add(Rect(bar_x, y, bar_max_w, row_h - 4, fillColor=colors.HexColor("#E2E8F0"), strokeColor=None))
        bw = (val / max_val) * bar_max_w if val > 0 else 0
        if bw > 0:
            d.add(Rect(bar_x, y, max(2.0, bw), row_h - 4, fillColor=colors.HexColor(hex_col), strokeColor=None))
        d.add(String(bar_x + bar_max_w + 4, y + 1.5, str(val), fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#0F294A")))
    return d


def _make_location_stacked_chart(
    location_rows: list[dict[str, Any]],
    *,
    width_mm: float = 186.0,
    height_mm: float = 54.0,
) -> Drawing:
    """Crisp vector stacked chart: Direct Scope vs Corridor Association across all 12 locations."""
    w = width_mm * mm
    h = height_mm * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=colors.HexColor("#F8FAFC"), strokeColor=colors.HexColor("#CBD5E1"), strokeWidth=0.6))
    d.add(String(8, h - 12, "Location Coverage Across All 12 Monitored Corridors (Direct Scope vs. Corridor Association)", fontName="Helvetica-Bold", fontSize=7.8, fillColor=colors.HexColor("#0F294A")))
    # Legend
    d.add(Rect(w - 135, h - 12, 7, 6, fillColor=colors.HexColor("#0F294A"), strokeColor=None))
    d.add(String(w - 125, h - 11, "Direct Scope", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#1E293B")))
    d.add(Rect(w - 72, h - 12, 7, 6, fillColor=colors.HexColor("#60A5FA"), strokeColor=None))
    d.add(String(w - 62, h - 11, "Corridor Assoc.", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#1E293B")))
    d.add(Line(8, h - 16, w - 8, h - 16, strokeColor=colors.HexColor("#E2E8F0"), strokeWidth=0.5))

    rows = location_rows[:12]
    max_total = max([int(r.get("total", r.get("project_count", 0)) or 0) for r in rows] or [1]) or 1
    top_y = h - 22
    row_h = max(9.5, (top_y - 6) / max(1, len(rows)))
    label_w = 88.0
    bar_x = label_w + 8
    bar_max_w = w - bar_x - 38

    for idx, lr in enumerate(rows):
        name = lr.get("label") or lr.get("location_name") or "Location"
        direct_v = int(lr.get("direct", lr.get("direct_scope_count", 0)) or 0)
        corr_v = int(lr.get("corridor", lr.get("corridor_association_count", 0)) or 0)
        tot_v = direct_v + corr_v
        y = top_y - idx * row_h - 7.5
        d.add(String(8, y + 1.2, _winansi_safe(_trim(name, 19)), fontName="Helvetica-Bold", fontSize=6.3, fillColor=colors.HexColor("#0F294A")))
        d.add(Rect(bar_x, y, bar_max_w, row_h - 3.5, fillColor=colors.HexColor("#E2E8F0"), strokeColor=None))
        dw = (direct_v / max_total) * bar_max_w if direct_v > 0 else 0
        cw = (corr_v / max_total) * bar_max_w if corr_v > 0 else 0
        if dw > 0:
            d.add(Rect(bar_x, y, dw, row_h - 3.5, fillColor=colors.HexColor("#0F294A"), strokeColor=None))
        if cw > 0:
            d.add(Rect(bar_x + dw, y, cw, row_h - 3.5, fillColor=colors.HexColor("#60A5FA"), strokeColor=None))
        d.add(String(bar_x + bar_max_w + 4, y + 1.2, f"{tot_v} ({direct_v}D)", fontName="Helvetica-Bold", fontSize=6.1, fillColor=colors.HexColor("#334155")))
    return d


def _make_project_impact_diagram(
    project_id: int,
    primary_loc: str,
    direct_locs: list[str],
    corridor_locs: list[str],
    *,
    width_mm: float = 178.0,
) -> Drawing:
    """Compact vector relationship diagram mapping Project -> Direct Scope -> Corridor Associations."""
    w = width_mm * mm
    h = 15 * mm
    d = Drawing(w, h)
    box_w = w * 0.30
    gap = w * 0.05

    # Box 1: Project Scope Anchor
    d.add(Rect(0, 2, box_w, h - 4, rx=3, ry=3, fillColor=colors.HexColor("#0F294A"), strokeColor=None))
    d.add(String(6, h - 13, f"Project #{project_id} Location Scope", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#93C5FD")))
    d.add(String(6, 7, _winansi_safe(_trim(primary_loc, 32)), fontName="Helvetica", fontSize=6.4, fillColor=colors.white))

    # Arrow 1 -> 2
    x2 = box_w + gap
    d.add(Line(box_w + 2, h / 2, x2 - 2, h / 2, strokeColor=colors.HexColor("#1D4ED8"), strokeWidth=1.0))

    # Box 2: Direct Scope Corridors
    d.add(Rect(x2, 2, box_w, h - 4, rx=3, ry=3, fillColor=colors.HexColor("#EFF6FF"), strokeColor=colors.HexColor("#1D4ED8"), strokeWidth=0.7))
    d.add(String(x2 + 6, h - 13, f"Direct Scope ({len(direct_locs)})", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#1E3A8A")))
    d.add(String(x2 + 6, 7, _winansi_safe(_trim(", ".join(direct_locs) or "None confirmed", 32)), fontName="Helvetica", fontSize=6.4, fillColor=colors.HexColor("#0F172A")))

    # Arrow 2 -> 3
    x3 = x2 + box_w + gap
    d.add(Line(x2 + box_w + 2, h / 2, x3 - 2, h / 2, strokeColor=colors.HexColor("#64748B"), strokeWidth=0.9))

    # Box 3: Corridor Associations
    d.add(Rect(x3, 2, box_w, h - 4, rx=3, ry=3, fillColor=colors.HexColor("#F8FAFC"), strokeColor=colors.HexColor("#94A3B8"), strokeWidth=0.7))
    d.add(String(x3 + 6, h - 13, f"Corridor Association ({len(corridor_locs)})", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#334155")))
    d.add(String(x3 + 6, 7, _winansi_safe(_trim(", ".join(corridor_locs) or "None mapped", 32)), fontName="Helvetica", fontSize=6.4, fillColor=colors.HexColor("#334155")))
    return d


def _kpi_card(
    label: str,
    headline: str,
    subtext: str,
    styles: dict[str, ParagraphStyle],
    *,
    accent: str = "#0F294A",
    width: float = 45.5 * mm,
) -> Table:
    tbl = Table(
        [
            [_p(label.upper(), styles["td_tight_bold"])],
            [_markup_p(f'<font size="11" color="{accent}"><b>{escape(_winansi_safe(headline))}</b></font>', styles["body"])],
            [_p(subtext, styles["td_tight"])],
        ],
        colWidths=[width],
    )
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("LINEABOVE", (0, 0), (-1, 0), 2.0, colors.HexColor(accent)),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
            ]
        )
    )
    return tbl


def _na(val: Any) -> str:
    txt = str(val or "").strip()
    low = txt.lower()
    if not txt or low in {"not available", "not specified", "unavailable", "none", "n/a", "unrecorded"}:
        return "Not available in current records."
    return txt


def _sentence_clip(val: Any, max_len: int) -> str:
    txt = " ".join(str(val or "").split())
    if len(txt) <= max_len:
        return txt
    cut = txt[:max_len]
    last_dot = max(cut.rfind(". "), cut.rfind("; "))
    if last_dot >= int(max_len * 0.45):
        return cut[: last_dot + 1].strip()
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > 0 else cut).rstrip(" ,;") + "."


def _friendly_status(val: Any) -> str:
    mapping = {
        "ongoing": "Ongoing",
        "proposed": "Proposed",
        "new": "Newly Announced",
        "awaiting_approval": "Awaiting Approval",
        "completed": "Completed",
    }
    raw = str(val or "").strip().lower()
    return mapping.get(raw, raw.replace("_", " ").title() if raw else "Not available in current records.")


def _friendly_ver(val: Any) -> str:
    mapping = {
        "verified": "Verified",
        "partially_verified": "Partially Verified",
        "unverified": "Unverified",
    }
    raw = str(val or "").strip().lower()
    return mapping.get(raw, raw.replace("_", " ").title() if raw else "Unverified")


def _render_compact_management_pdf(
    *,
    projects: Sequence[InfrastructureProject],
    management_summary: dict[str, Any],
    priority_cap: int = 5,
    density_level: int = 0,
) -> tuple[bytes, int]:
    """Render StepsStone Management Project Brief PDF (strict <= 10 Portrait A4 pages)."""
    import re
    from collections import Counter

    buf = io.BytesIO()
    styles = _build_styles()
    gen_ts = (
        management_summary.get("generated_at")
        or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )
    snapshot_ts = management_summary.get("data_snapshot_date") or gen_ts
    report_title = "Chennai Infrastructure Intelligence - Management Project Brief"
    cov = management_summary.get("coverage_summary") or {}
    ver_sum = management_summary.get("verification_summary") or {}
    detailed_projects: list[dict[str, Any]] = list(management_summary.get("detailed_projects") or [])
    if not detailed_projects and projects:
        detailed_projects = [_build_detailed_project_dict(p) for p in projects]

    for dp in detailed_projects:
        dp.setdefault("ai_summary_source", "database_fallback")
        dp.setdefault("ai_summary_label", "Database-based summary — AI analysis unavailable.")
        dp.setdefault("ai_summary_text", f"Database-based summary — AI analysis unavailable. {dp.get('description', '')}")
        dp.setdefault(
            "impact_area",
            {
                "primary_impact_location": dp.get("primary_location", "Not available in current records."),
                "direct_corridors": dp.get("direct_locations") or [],
                "corridor_associations": dp.get("corridor_associations") or [],
                "nearby_locations": dp.get("nearby_locations") or [],
                "affected_places_and_nodes": dp.get("primary_location", "Not available in current records."),
                "connectivity_impact": dp.get("connectivity_benefits", "Not available in current records."),
                "geographic_evidence": [dp.get("primary_location", "Stored database location")],
            },
        )
        dp.setdefault(
            "stepsstone_relevance",
            {
                "classification": "Medium Business Relevance" if dp.get("direct_locations") else "Low Business Relevance",
                "classification_rationale": "Derived from stored corridor mappings.",
                "disclaimer": "Analytical relevance interpretation — NOT an investment guarantee.",
                "residential_plot_opportunities": dp.get("real_estate_relevance", "Corridor plot monitoring."),
                "apartment_development_opportunities": dp.get("connectivity_benefits", "Transit apartment catchment monitoring."),
                "senior_living_aalam": "Accessibility screening subject to separate healthcare/civic audit.",
                "industrial_and_employment_growth": "Regional industrial connectivity context.",
                "property_acquisition_intelligence": "Verify official approvals prior to acquisition diligence.",
            },
        )
        dp.setdefault(
            "ai_analyst_assessment",
            {
                "what_evidence_confirms": dp["ai_summary_text"],
                "potential_stepsstone_relevance": dp["stepsstone_relevance"]["classification_rationale"],
                "what_remains_unconfirmed": (
                    f"Missing in current records: {', '.join(dp.get('missing_fields') or []) or 'execution timeline'}."
                ),
                "what_to_monitor": dp.get("next_milestone") or "Monitor next official authority notice.",
            },
        )
        dp.setdefault("next_milestone", dp.get("expected_completion_date") or "Not available in current records.")

    valid_bookmark_ids = {dp["id"] for dp in detailed_projects if dp.get("id") is not None}
    intel = management_summary.get("intelligence_overview") or {}
    loc_rows_data = management_summary.get("monitored_locations_12") or []
    attr_esc = {'"': "&quot;"}

    # Portrait A4 usable width: 210mm - 22mm margins = 188mm
    body_style = ParagraphStyle(
        "BriefBody",
        parent=styles["body"],
        fontSize=8.0,
        leading=10.8,
        spaceAfter=3.5,
    )
    cell_style = ParagraphStyle(
        "BriefCell",
        parent=styles["td_compact"],
        fontSize=6.8 if density_level == 0 else 6.4,
        leading=8.6 if density_level == 0 else 8.0,
    )
    cell_bold_style = ParagraphStyle(
        "BriefCellBold",
        parent=styles["td_compact_bold"],
        fontSize=6.8 if density_level == 0 else 6.4,
        leading=8.6 if density_level == 0 else 8.0,
    )
    th_style = styles["th_compact"]

    reg_font = 5.7 if density_level == 0 else (5.5 if density_level == 1 else 5.2)
    reg_lead = 6.7 if density_level == 0 else (6.4 if density_level == 1 else 6.0)
    reg_pad_y = 0.9 if density_level == 0 else (0.7 if density_level == 1 else 0.55)
    reg_style = ParagraphStyle(
        "BriefReg",
        parent=styles["td_reg"],
        fontSize=reg_font,
        leading=reg_lead,
    )
    reg_bold_style = ParagraphStyle(
        "BriefRegBold",
        parent=styles["td_reg_bold"],
        fontSize=reg_font,
        leading=reg_lead,
    )

    port_font = 5.6 if density_level == 0 else (5.4 if density_level == 1 else 5.2)
    port_lead = 6.4 if density_level == 0 else (6.1 if density_level == 1 else 5.9)
    port_pad_y = 0.65 if density_level == 0 else (0.5 if density_level == 1 else 0.4)
    port_style = ParagraphStyle(
        "BriefPort",
        parent=styles["td_reg"],
        fontSize=port_font,
        leading=port_lead,
    )
    port_bold_style = ParagraphStyle(
        "BriefPortBold",
        parent=styles["td_reg_bold"],
        fontSize=port_font,
        leading=port_lead,
    )

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=11 * mm,
        rightMargin=11 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=_winansi_safe(report_title),
        author="StepsStone Promoters Pvt. Ltd.",
    )

    def _proj_ref_xml(pid: Any, label: Any) -> str:
        safe_lbl = escape(_winansi_safe(label))
        if pid is not None and pid in valid_bookmark_ids:
            return f'<link href="#sec_proj_{pid}" color="#1D4ED8"><u>{safe_lbl}</u></link>'
        return f"<b>{safe_lbl}</b>"

    def _full_source_cell(dp: dict[str, Any], *, st_b: ParagraphStyle, st_n: ParagraphStyle, include_secondary_note: bool = False) -> Paragraph:
        if dp.get("has_official_project_specific_source") and dp.get("official_source_url"):
            full_t = str(dp.get("official_source_title") or "Official Document")
            u = str(dp["official_source_url"]).strip()
            return _link_p(full_t, u, st_b)
        base_msg = "Official project-specific document unavailable in current records."
        if include_secondary_note:
            sec_srcs = dp.get("secondary_sources") or []
            gen_srcs = dp.get("generic_portal_sources") or []
            if gen_srcs:
                gu = str(gen_srcs[0].get("url") or "").strip()
                gt = str(gen_srcs[0].get("title") or "General Portal").strip()
                if gu:
                    return _markup_p(
                        f"{base_msg}<br/><i>General Portal (not project-specific doc):</i> "
                        f'<link href="{escape(gu, attr_esc)}" color="#475569"><u>{escape(_winansi_safe(gt))}</u></link>',
                        st_n,
                    )
            elif sec_srcs:
                su = str(sec_srcs[0].get("url") or "").strip()
                sorg = str(sec_srcs[0].get("organization") or "Media")
                if su:
                    return _markup_p(
                        f"{base_msg}<br/><i>Secondary media ({escape(_winansi_safe(sorg))}, not official):</i> "
                        f'<link href="{escape(su, attr_esc)}" color="#475569"><u>{escape(_winansi_safe(str(sec_srcs[0].get("title") or su)))}</u></link>',
                        st_n,
                    )
        return _p(base_msg, st_n)

    story: list[Any] = []
    total_tracked = cov.get("projects_covered", len(detailed_projects) or len(projects))
    monitored_cnt = cov.get("locations_covered", len(loc_rows_data) or 12)
    off_cnt = sum(1 for dp in detailed_projects if dp.get("has_official_project_specific_source"))
    miss_off_cnt = len(detailed_projects) - off_cnt
    verified_cnt = sum(1 for dp in detailed_projects if dp.get("verification_status") == "verified")
    partial_cnt = sum(1 for dp in detailed_projects if dp.get("verification_status") == "partially_verified")
    unver_cnt = sum(1 for dp in detailed_projects if dp.get("verification_status") == "unverified")
    high_rel_cnt = sum(1 for dp in detailed_projects if dp["stepsstone_relevance"]["classification"] == "High Business Relevance")
    med_rel_cnt = sum(1 for dp in detailed_projects if dp["stepsstone_relevance"]["classification"] == "Medium Business Relevance")
    low_rel_cnt = sum(1 for dp in detailed_projects if dp["stepsstone_relevance"]["classification"] == "Low Business Relevance")
    insuff_rel_cnt = sum(1 for dp in detailed_projects if dp["stepsstone_relevance"]["classification"] == "Insufficient Evidence")
    stored_ai_cnt = sum(1 for dp in detailed_projects if dp.get("ai_summary_source") == "stored_ai_analysis")
    db_fb_cnt = len(detailed_projects) - stored_ai_cnt
    status_counts_all = Counter(dp["status"] for dp in detailed_projects)
    cat_counts_all = Counter(dp["category"] for dp in detailed_projects)

    # =========================================================================
    # PAGE 1 — MANAGEMENT DASHBOARD
    # =========================================================================
    cover_banner = Table(
        [
            [_p("STEPSSTONE PROMOTERS PVT. LTD.", styles["brand"])],
            [_p("Chennai Infrastructure Intelligence", styles["cover_banner_title"])],
            [
                _p(
                    f"Management Project Brief  |  Portfolio Snapshot Date: {snapshot_ts}  |  Generated: {gen_ts}",
                    styles["cover_banner_sub"],
                )
            ],
        ],
        colWidths=[188 * mm],
    )
    cover_banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F294A")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, 0), 8),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                ("TOPPADDING", (0, 1), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -2), 1.5),
            ]
        )
    )
    story.append(cover_banner)
    story.append(Spacer(1, 3.5 * mm))

    story.append(_markup_p('<a name="sec_dashboard"/><b>Portfolio Dashboard Overview</b>', styles["h3"]))
    kpi_grid = Table(
        [
            [
                _kpi_card(
                    "Total Tracked Projects",
                    f"{total_tracked}",
                    f"Ongoing: {status_counts_all.get('ongoing', 0)} · Proposed: {status_counts_all.get('proposed', 0)}",
                    styles,
                    accent="#0F294A",
                ),
                _kpi_card(
                    "Monitored Locations",
                    f"{monitored_cnt}",
                    "Active Chennai corridors",
                    styles,
                    accent="#1E3A8A",
                ),
                _kpi_card(
                    "Verified Projects",
                    f"{verified_cnt}",
                    f"{off_cnt} with official project doc",
                    styles,
                    accent="#047857",
                ),
                _kpi_card(
                    "Partially Verified",
                    f"{partial_cnt}",
                    "Require primary confirmation",
                    styles,
                    accent="#B45309",
                ),
            ],
            [
                _kpi_card(
                    "Unverified Projects",
                    f"{unver_cnt}",
                    "Secondary or uncorroborated",
                    styles,
                    accent="#B91C1C",
                ),
                _kpi_card(
                    "Missing Official Docs",
                    f"{miss_off_cnt}",
                    "No project-specific official URL",
                    styles,
                    accent="#92400E",
                ),
                _kpi_card(
                    "High Business Relevance",
                    f"{high_rel_cnt}",
                    f"Med: {med_rel_cnt} · Low: {low_rel_cnt} · Insuff: {insuff_rel_cnt}",
                    styles,
                    accent="#1D4ED8",
                ),
                _kpi_card(
                    "AI Summary Coverage",
                    f"{stored_ai_cnt} / {total_tracked}",
                    f"{db_fb_cnt} DB fallback (0 live Astra)",
                    styles,
                    accent="#0369A1",
                ),
            ],
        ],
        colWidths=[47 * mm, 47 * mm, 47 * mm, 47 * mm],
    )
    kpi_grid.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 1.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1.5),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(kpi_grid)
    story.append(Spacer(1, 3 * mm))

    ver_chart = _make_bar_chart_drawing(
        "Project Verification & Status Breakdown",
        [
            ("Verified", verified_cnt, "#047857"),
            ("Partially Verified", partial_cnt, "#D97706"),
            ("Unverified", unver_cnt, "#B91C1C"),
            ("Ongoing Projects", status_counts_all.get("ongoing", 0), "#1D4ED8"),
            ("Proposed Projects", status_counts_all.get("proposed", 0), "#2563EB"),
            ("Newly Announced", status_counts_all.get("new", 0), "#0284C7"),
            ("Awaiting Approval", status_counts_all.get("awaiting_approval", 0), "#64748B"),
        ],
        width_mm=93.0,
        height_mm=43.0,
    )
    cat_chart = _make_bar_chart_drawing(
        "Infrastructure Category Distribution",
        [(cat, cnt, "#0F294A") for cat, cnt in cat_counts_all.most_common(7)],
        width_mm=93.0,
        height_mm=43.0,
    )
    charts_tbl = Table([[ver_chart, cat_chart]], colWidths=[94 * mm, 94 * mm])
    charts_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(charts_tbl)
    story.append(Spacer(1, 2.5 * mm))

    story.append(_p("Reporting Standards & Confidentiality Note", styles["h3"]))
    story.append(
        _p(
            f"Prepared exclusively for StepsStone Promoters Pvt. Ltd. senior management from stored portfolio data ({total_tracked} projects "
            f"across {monitored_cnt} monitored locations). Zero live GPT-6.2 Astra API calls or external searches were executed during generation. "
            "Missing metadata fields are disclosed as unavailable and never fabricated.",
            body_style,
        )
    )

    priority_projects = detailed_projects[:priority_cap]
    remaining_projects = detailed_projects[priority_cap:]
    proj_page_range = f"Pages 3-{2 + len(priority_projects)}" if len(priority_projects) > 1 else "Page 3"

    story.append(_markup_p('<a name="sec_toc"/><b>Report Navigation (Clickable Sections)</b>', styles["h3"]))
    toc_rows = [
        [_p("Section", th_style), _p("Management Contents", th_style), _p("Location", th_style)],
        [_markup_p('<link href="#sec_exec" color="#1D4ED8"><u>1. Executive Intelligence Summary</u></link>', cell_bold_style), _p("Portfolio posture, 12 monitored Chennai corridors, signals & key evidence limitations", cell_style), _p("Page 2", cell_style)],
        [_markup_p('<link href="#sec_projects" color="#1D4ED8"><u>2. Project Intelligence Briefs (Sections A-E)</u></link>', cell_bold_style), _p("Detailed identification, impact areas, StepsStone segment matrix, AI assessment & official docs", cell_style), _p(proj_page_range, cell_style)],
    ]
    if remaining_projects:
        toc_rows.append(
            [_markup_p('<link href="#sec_remaining" color="#1D4ED8"><u>3. Portfolio Overview (Remaining Projects)</u></link>', cell_bold_style), _p(f"Complete unclipped register of all {len(remaining_projects)} remaining projects", cell_style), _p("Page 8", cell_style)]
        )
    toc_rows.extend([
        [_markup_p('<link href="#sec_sources" color="#1D4ED8"><u>4. Official Source Register</u></link>', cell_bold_style), _p(f"Full unclipped clickable audit of all {len(detailed_projects)} project official documents", cell_style), _p("Page 9", cell_style)],
        [_markup_p('<link href="#sec_recommendations" color="#1D4ED8"><u>5. Management Recommendations & Watchlist</u></link>', cell_bold_style), _p("Corridors to monitor, parcel access checks, watchlist & next management actions", cell_style), _p("Page 10", cell_style)],
    ])
    story.append(_styled_table(toc_rows, [62 * mm, 102 * mm, 24 * mm], pad_x=4, pad_y=1.9))

    # =========================================================================
    # PAGE 2 — EXECUTIVE INTELLIGENCE SUMMARY
    # =========================================================================
    story.append(PageBreak())
    story.append(_markup_p('<a name="sec_exec"/><b>1. Executive Intelligence Summary</b>', styles["h2"]))

    principle_box = Table(
        [[_markup_p('<b>Core Decision Principle:</b> "Infrastructure activity is a reason to investigate a location, not proof of property appreciation."', styles["warn_box"])]],
        colWidths=[188 * mm],
    )
    principle_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF")),
                ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#1D4ED8")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ]
        )
    )
    story.append(principle_box)
    story.append(Spacer(1, 2.5 * mm))

    hl = management_summary.get("management_highlights") or {}
    major_devs = hl.get("major_developments") or []
    st_chg = management_summary.get("status_changes") or []
    chg_txt = (
        "; ".join(f"#{c['project_id']} ({_friendly_status(c.get('previous_status'))} -> {_friendly_status(c.get('new_status'))})" for c in st_chg[:4])
        if st_chg
        else "No status transitions logged in the current snapshot."
    )
    top_dev_txt = "; ".join(f"#{m['project_id']} {m['project_name']}" for m in major_devs[:3]) or "Ongoing metro and highway corridors."

    story.append(
        _markup_p(
            f"<b>Overall Infrastructure Portfolio:</b> The platform tracks <b>{total_tracked} infrastructure projects</b> across "
            f"<b>{monitored_cnt} monitored Chennai corridors</b> ({status_counts_all.get('ongoing', 0)} Ongoing, "
            f"{status_counts_all.get('proposed', 0)} Proposed, {status_counts_all.get('new', 0)} Newly Announced, "
            f"{status_counts_all.get('awaiting_approval', 0)} Awaiting Approval, {status_counts_all.get('completed', 0)} Completed). "
            f"Currently, <b>{verified_cnt}</b> projects carry Verified status and <b>{off_cnt}</b> have direct project-specific official documents, "
            f"while <b>{miss_off_cnt}</b> lack a project-specific official document.<br/><br/>"
            f"<b>Confirmed Physical Footprint vs. Corridor Associations:</b> Projects marked <i>Direct Scope</i> involve verified physical works or alignments "
            f"inside the named corridor. Projects marked <i>Corridor Association</i> reflect indirect regional connectivity (feeder links, parallel belts, or terminal endpoints) "
            f"and do <u>not</u> necessarily mean construction is taking place inside that location.<br/><br/>"
            f"<b>Major Developments & Changes:</b> Key active works include {escape(_winansi_safe(top_dev_txt))}. "
            f"Recorded lifecycle status transitions: {escape(_winansi_safe(chg_txt))}<br/><br/>"
            f"<b>Business-Relevant Signals & Evidence Limitations:</b> <b>{high_rel_cnt}</b> projects classify as High Business Relevance across western/southern "
            f"Metro, rail, expressway, and industrial corridors, while <b>{ver_sum.get('incomplete_projects_count', 0)}</b> projects still carry incomplete cost/completion metadata "
            f"and <b>{miss_off_cnt}</b> rely on non-specific portals or media coverage requiring primary authority verification.",
            body_style,
        )
    )

    story.append(_markup_p('<a name="sec_locations"/><b>Important Monitored Chennai Corridors (All 12 Monitored Locations)</b>', styles["h3"]))
    if loc_rows_data:
        loc_tbl = [[
            _p("Monitored Corridor", th_style),
            _p("Direct Scope", th_style),
            _p("Corridor Assoc.", th_style),
            _p("Total", th_style),
            _p("Key Corridor Developments & Verification Notes", th_style),
        ]]
        for lr in loc_rows_data:
            top_names = "; ".join(f"#{lp['project_id']} {lp['project_name']}" for lp in (lr.get("projects") or [])[:2])
            loc_tbl.append([
                _p(f"{lr.get('location_name', '')}", reg_bold_style),
                _p(str(lr.get("direct_scope_count", 0)), reg_bold_style),
                _p(str(lr.get("corridor_association_count", 0)), reg_style),
                _p(str(lr.get("project_count", 0)), reg_style),
                _p(f"{top_names or lr.get('summary', '')}", reg_style),
            ])
        story.append(_styled_table(loc_tbl, [34 * mm, 18 * mm, 21 * mm, 13 * mm, 102 * mm], pad_x=3.0, pad_y=1.4))

    bud_usage = management_summary.get("budget_and_api_usage") or {}
    if bud_usage:
        story.append(Spacer(1, 2.5 * mm))
        story.append(_p("Budget & Astra API Usage Summary", styles["h3"]))
        est_inr_str = f"Rs. {bud_usage['estimated_cost_inr']}" if bud_usage.get("estimated_cost_inr") is not None else "Unavailable"
        cap_str = f"Rs. {bud_usage['budget_cap_inr']}" if bud_usage.get("budget_cap_inr") is not None else "Rs. 50.00"
        bud_rows = [
            [_p("Trigger / Budget", th_style), _p("Requests & Search", th_style), _p("Tokens", th_style), _p("Cost vs Cap", th_style)],
            [
                _p(f"{bud_usage.get('trigger_category', 'N/A')} ({bud_usage.get('budget_scope', 'N/A')})", cell_style),
                _p(f"{bud_usage.get('astra_requests_used', 0)} Astra | {bud_usage.get('web_search_tool_calls') or 0} search", cell_style),
                _p(f"Total: {bud_usage.get('total_tokens') or 'Unavail.'}", cell_style),
                _p(f"{est_inr_str} / {cap_str}", cell_style),
            ],
        ]
        story.append(_styled_table(bud_rows, [54 * mm, 46 * mm, 44 * mm, 44 * mm], pad_x=4, pad_y=2.0))

    # =========================================================================
    # PAGES 3-7 — PROJECT INTELLIGENCE (1 DEDICATED READABLE PAGE PER PROJECT)
    # =========================================================================
    for idx, dp in enumerate(priority_projects):
        story.append(PageBreak())
        pid = dp["id"]
        imp_area = dp["impact_area"]
        rel = dp["stepsstone_relevance"]
        assess = dp.get("ai_analyst_assessment") or {}
        if idx == 0:
            story.append(_markup_p('<a name="sec_projects"/><b>2. Project Intelligence Briefs (Priority Projects)</b>', styles["h2"]))

        status_disp = _friendly_status(dp["status"])
        if dp.get("previous_status"):
            status_disp += f" (previously {_friendly_status(dp['previous_status'])})"
        ver_disp = _friendly_ver(dp["verification_status"])

        banner = Table(
            [
                [
                    _markup_p(
                        f'<a name="sec_proj_{pid}"/><b>Project #{pid} — {escape(_winansi_safe(dp["project_name"]))}</b>',
                        styles["proj_banner"],
                    ),
                    _p(f"{rel['classification']}", styles["proj_meta"]),
                ]
            ],
            colWidths=[140 * mm, 48 * mm],
        )
        banner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F294A")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(banner)

        id_tbl = Table(
            [
                [
                    _markup_p(f"<b>Project ID:</b> #{pid}", cell_style),
                    _markup_p(f"<b>Category:</b> {escape(_winansi_safe(dp['category']))}", cell_style),
                    _markup_p(f"<b>Project Status:</b> {escape(_winansi_safe(status_disp))}", cell_style),
                ],
                [
                    _markup_p(f"<b>Full Project Name:</b> {escape(_winansi_safe(dp['project_name']))}", cell_style),
                    _markup_p(f"<b>Primary Location:</b> {escape(_winansi_safe(_na(dp['primary_location'])))}", cell_style),
                    _markup_p(f"<b>Verification Status:</b> {escape(_winansi_safe(ver_disp))}", cell_style),
                ],
                [
                    _markup_p(f"<b>Estimated Cost:</b> {escape(_winansi_safe(_na(dp['estimated_cost'])))}", cell_style),
                    _markup_p(f"<b>Announcement Date:</b> {escape(_winansi_safe(_na(dp['announcement_date'])))}", cell_style),
                    _markup_p(f"<b>Expected Completion:</b> {escape(_winansi_safe(_na(dp['expected_completion_date'])))}", cell_style),
                ],
                [
                    _markup_p(f"<b>Implementing Authority:</b> {escape(_winansi_safe(_na(dp['announcing_authority'])))}", cell_style),
                    _markup_p(f"<b>Business Relevance:</b> {escape(_winansi_safe(rel['classification']))}", cell_bold_style),
                    _markup_p(f"<b>AI Coverage:</b> {escape(_winansi_safe(dp['ai_summary_label']))}", cell_style),
                ],
            ],
            colWidths=[70 * mm, 60 * mm, 58 * mm],
        )
        id_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
                ]
            )
        )
        story.append(id_tbl)
        story.append(Spacer(1, 2.5 * mm))

        story.append(_p("A. What is happening?", styles["h3"]))
        raw_desc = str(dp.get("description") or "No detailed overview recorded in current database.").strip().rstrip(".")
        raw_prog = str(_na(dp.get("latest_progress"))).strip().rstrip(".")
        what_happening = (
            f"{raw_desc}. "
            f"Responsible authority: {_na(dp['announcing_authority']).rstrip('.')}. "
            f"Estimated cost: {_na(dp['estimated_cost']).rstrip('.')}. "
            f"Latest recorded progress: {raw_prog}."
        )
        story.append(_p(_sentence_clip(what_happening, 680), body_style))

        story.append(_p("B. Project impact area", styles["h3"]))
        direct_str = ", ".join(imp_area.get("direct_corridors") or []) or "None confirmed in current records."
        corr_str = ", ".join(imp_area.get("corridor_associations") or []) or "None recorded."
        impact_tbl = Table(
            [
                [_p("Direct Scope Corridors", cell_bold_style), _p(direct_str, cell_style)],
                [_p("Corridor Association Locations", cell_bold_style), _p(corr_str, cell_style)],
                [
                    _p("Interpretation Boundary", cell_bold_style),
                    _p(
                        "Corridor association indicates indirect regional connectivity and does not necessarily mean the project is physically located within that corridor.",
                        cell_style,
                    ),
                ],
            ],
            colWidths=[48 * mm, 140 * mm],
        )
        impact_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF6FF")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ]
            )
        )
        story.append(impact_tbl)

        story.append(_p("C. Why this matters to StepsStone", styles["h3"]))
        seg_tbl = Table(
            [
                [_p("Business Segment", th_style), _p("Evidence-Based Management Implication", th_style)],
                [_p("1. Residential Plots", cell_bold_style), _p(rel["residential_plot_opportunities"], cell_style)],
                [_p("2. Apartments", cell_bold_style), _p(rel["apartment_development_opportunities"], cell_style)],
                [_p("3. Senior Living / Aalam", cell_bold_style), _p(rel["senior_living_aalam"], cell_style)],
                [_p("4. Industrial / Jobs", cell_bold_style), _p(rel["industrial_and_employment_growth"], cell_style)],
                [_p("5. Land Acquisition", cell_bold_style), _p(rel["property_acquisition_intelligence"], cell_style)],
            ],
            colWidths=[46 * mm, 142 * mm],
        )
        seg_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F294A")),
                    ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#F8FAFC")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                ]
            )
        )
        story.append(seg_tbl)

        story.append(_p(f"D. AI analyst's assessment ({dp['ai_summary_label']})", styles["h3"]))
        story.append(
            _markup_p(
                f"<b>What the evidence confirms:</b> {escape(_winansi_safe(_sentence_clip(assess.get('what_evidence_confirms') or dp['ai_summary_text'], 450)))}<br/>"
                f"<b>Potential StepsStone relevance:</b> {escape(_winansi_safe(_sentence_clip(assess.get('potential_stepsstone_relevance') or rel['classification_rationale'], 380)))}<br/>"
                f"<b>What remains unconfirmed:</b> {escape(_winansi_safe(_sentence_clip(assess.get('what_remains_unconfirmed') or 'Execution timeline and site access remain unverified.', 340)))}<br/>"
                f"<b>What management should monitor:</b> {escape(_winansi_safe(_sentence_clip(assess.get('what_to_monitor') or dp['next_milestone'], 340)))}",
                cell_style,
            )
        )

        story.append(_p("E. Official project document", styles["h3"]))
        if dp.get("has_official_project_specific_source") and dp.get("official_source_url"):
            off_list = dp.get("official_sources") or []
            p_src = off_list[0] if off_list else {}
            off_title_full = str(p_src.get("title") or dp.get("official_source_title") or "Official Project Document")
            off_url = str(p_src.get("url") or dp.get("official_source_url"))
            raw_org = p_src.get("organization") or dp.get("official_source_authority") or ""
            if not raw_org or ("." in str(raw_org) and " " not in str(raw_org)):
                off_auth = f"{_na(dp['announcing_authority'])} ({raw_org})" if raw_org else _na(dp["announcing_authority"])
            else:
                off_auth = raw_org
            off_dt = p_src.get("published_date") or dp.get("official_source_date")
            off_cls = "Project-Specific Official Government / Agency Document"
            off_ver = _friendly_ver(dp["verification_status"])
            doc_tbl = Table(
                [
                    [_p("Official Source Title (Clickable)", cell_bold_style), _link_p(off_title_full, off_url, cell_bold_style)],
                    [_p("Issuing Authority", cell_bold_style), _p(_na(off_auth), cell_style)],
                    [_p("Publication / Announcement Date", cell_bold_style), _p(_na(off_dt), cell_style)],
                    [_p("Source Classification & Verification", cell_bold_style), _p(f"{off_cls} | {off_ver}", cell_style)],
                ],
                colWidths=[54 * mm, 134 * mm],
            )
        else:
            sec_srcs = dp.get("secondary_sources") or []
            gen_srcs = dp.get("generic_portal_sources") or []
            sec_note = "None recorded."
            if gen_srcs:
                gu = str(gen_srcs[0].get("url") or "").strip()
                gt = str(gen_srcs[0].get("title") or "General Portal").strip()
                sec_note = f'General authority portal (not a project-specific document): <link href="{escape(gu, attr_esc)}" color="#475569"><u>{escape(_winansi_safe(gt))}</u></link>' if gu else gt
            elif sec_srcs:
                su = str(sec_srcs[0].get("url") or "").strip()
                sorg = str(sec_srcs[0].get("organization") or "Media")
                stitle = str(sec_srcs[0].get("title") or su)
                sec_note = f'Secondary media reference ({escape(_winansi_safe(sorg))}, not an official project document): <link href="{escape(su, attr_esc)}" color="#475569"><u>{escape(_winansi_safe(stitle))}</u></link>' if su else stitle
            doc_tbl = Table(
                [
                    [_p("Official Project Document", cell_bold_style), _p("No project-specific official document recorded.", cell_bold_style)],
                    [_p("Secondary / Portal Reference", cell_bold_style), _markup_p(sec_note, cell_style)],
                ],
                colWidths=[54 * mm, 134 * mm],
            )
        doc_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8FAFC")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                ]
            )
        )
        story.append(doc_tbl)

    # =========================================================================
    # PAGE 8 — PORTFOLIO OVERVIEW (ALL REMAINING PROJECTS, ZERO CLIPPING)
    # =========================================================================
    if remaining_projects:
        story.append(PageBreak())
        story.append(
            _markup_p(
                f'<a name="sec_remaining"/><b>3. Portfolio Overview ({len(remaining_projects)} Remaining Projects)</b>',
                styles["h2"],
            )
        )
        port_rows = [[
            _p("Project ID and Name", th_style),
            _p("Status", th_style),
            _p("Primary Location", th_style),
            _p("Impact Corridors", th_style),
            _p("Business Relevance", th_style),
            _p("Verification", th_style),
        ]]
        for dp in remaining_projects:
            pid = dp["id"]
            d_locs = dp.get("direct_locations") or []
            c_locs = dp.get("corridor_associations") or []
            impact_str = (
                f"Direct: {', '.join(d_locs)}" if d_locs else ""
            ) + (
                (" | " if d_locs and c_locs else "") + f"Assoc: {', '.join(c_locs[:3])}" if c_locs else ""
            )
            if not impact_str:
                impact_str = _na(dp.get("primary_location"))
            port_rows.append([
                _markup_p(f'<a name="sec_proj_{pid}"/><b>#{pid}</b> {escape(_winansi_safe(dp["project_name"]))}', port_bold_style),
                _p(_friendly_status(dp["status"]), port_style),
                _p(_na(dp.get("primary_location")), port_style),
                _p(impact_str, port_style),
                _p(dp["stepsstone_relevance"]["classification"].replace(" Business Relevance", ""), port_style),
                _p(_friendly_ver(dp["verification_status"]), port_style),
            ])
        story.append(_styled_table(port_rows, [58 * mm, 16 * mm, 37 * mm, 44 * mm, 16 * mm, 17 * mm], pad_x=1.8, pad_y=port_pad_y))

    # =========================================================================
    # PAGE 9 — OFFICIAL SOURCE REGISTER (ALL PROJECTS, UNCLIPPED TITLES)
    # =========================================================================
    story.append(PageBreak())
    story.append(_markup_p('<a name="sec_sources"/><b>4. Official Source Register (Project-Wise Audit)</b>', styles["h2"]))

    reg_rows = [[
        _p("Project ID", th_style),
        _p("Project Name", th_style),
        _p("Official Source Title", th_style),
        _p("Issuing Authority", th_style),
        _p("Source Date", th_style),
        _p("Verification Status", th_style),
    ]]
    for dp in detailed_projects:
        pid = dp["id"]
        if dp.get("has_official_project_specific_source") and dp.get("official_source_url"):
            off_list = dp.get("official_sources") or []
            p_src = off_list[0] if off_list else {}
            prim_auth = p_src.get("organization") or dp.get("official_source_authority") or dp.get("announcing_authority") or "Not available in current records."
            src_dt = p_src.get("published_date") or dp.get("official_source_date") or dp.get("announcement_date") or "Unavailable"
            if src_dt == "Not available":
                src_dt = "Unavailable"
            ver_txt = f"Official ({_friendly_ver(dp['verification_status'])})"
        else:
            prim_auth = dp.get("announcing_authority") or "Not available in current records."
            src_dt = dp.get("announcement_date") if dp.get("announcement_date") not in (None, "Not available", "Not specified") else "Unavailable"
            if dp.get("generic_portal_sources"):
                ver_txt = "Portal Only (Unverified)"
            elif dp.get("secondary_sources"):
                ver_txt = "Secondary Media Only"
            else:
                ver_txt = "No Official Doc"

        reg_rows.append([
            _markup_p(_proj_ref_xml(pid, f"#{pid}"), reg_bold_style),
            _p(dp["project_name"], reg_style),
            _full_source_cell(dp, st_b=reg_bold_style, st_n=reg_style, include_secondary_note=False),
            _p(_na(prim_auth), reg_style),
            _p(str(src_dt), reg_style),
            _p(ver_txt, reg_style),
        ])
    story.append(_styled_table(reg_rows, [11 * mm, 41 * mm, 66 * mm, 32 * mm, 16 * mm, 22 * mm], pad_x=1.8, pad_y=reg_pad_y))

    # =========================================================================
    # PAGE 10 — MANAGEMENT RECOMMENDATIONS
    # =========================================================================
    story.append(PageBreak())
    story.append(_markup_p('<a name="sec_recommendations"/><b>5. Management Recommendations & Acquisition Watchlist</b>', styles["h2"]))

    opp = intel.get("business_opportunity_intelligence") or {}
    growth_ins = intel.get("growth_corridor_intelligence") or []
    rec_tbl = Table(
        [
            [_p("Strategic Domain", th_style), _p("Management Guidance Based Strictly on Verified & Stored Intelligence", th_style)],
            [
                _p("Priority Corridors to Monitor", cell_bold_style),
                _markup_p("<br/>".join(f"* {escape(_winansi_safe(g))}" for g in growth_ins[:3]) or "Prioritise Direct Scope corridors with verified official filings.", cell_style),
            ],
            [
                _p("Official Tender & Construction Progress to Verify", cell_bold_style),
                _p(
                    f"Verify CPPP / CMRL / NHAI tender milestones and calendar completion dates independently. "
                    f"Currently {miss_off_cnt} of {total_tracked} projects lack a project-specific official document URL in stored records.",
                    cell_style,
                ),
            ],
            [
                _p("StepsStone Land-Parcel Access Considerations", cell_bold_style),
                _p(
                    "Distinguish physical Direct Scope locations from Corridor Association nodes. Always confirm usable entry/exit road access, "
                    "station walkability, and drainage boundaries before evaluating land parcels. Do not treat corridor announcements as automatic land appreciation.",
                    cell_style,
                ),
            ],
            [
                _p("Business Segment Signals", cell_bold_style),
                _markup_p(
                    f"<b>Plots:</b> {escape(_winansi_safe(opp.get('residential_plots', 'Monitor southern GST and NH-48 industrial belts.')))}"
                    f"<br/><b>Apartments & Senior Living:</b> {escape(_winansi_safe(opp.get('apartments', 'Track Metro & bypass nodes.')))}"
                    f" {escape(_winansi_safe(opp.get('senior_living_aalam', '')))}"
                    f"<br/><b>Industrial / Jobs:</b> {escape(_winansi_safe(opp.get('industrial_and_employment', 'Track SIPCOT/MMLP catalysts.')))}",
                    cell_style,
                ),
            ],
        ],
        colWidths=[50 * mm, 138 * mm],
    )
    rec_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F294A")),
                ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#F8FAFC")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 2.8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
            ]
        )
    )
    story.append(rec_tbl)
    story.append(Spacer(1, 3 * mm))

    watchlist = intel.get("management_watchlist") or [
        {
            "project_id": dp["id"],
            "project_name": dp["project_name"],
            "location": ", ".join(dp.get("direct_locations") or [dp.get("primary_location", "Chennai")]),
            "current_status": dp["status"],
            "why_it_matters": dp["stepsstone_relevance"]["classification_rationale"],
            "next_milestone": dp["next_milestone"],
            "official_source_title": dp["official_source_title"],
            "official_source_url": dp["official_source_url"],
        }
        for dp in detailed_projects[:6]
    ]
    story.append(_p("Acquisition Intelligence Watchlist", styles["h3"]))
    wl_rows = [[
        _p("Project ID & Name", th_style),
        _p("Location & Status", th_style),
        _p("Monitoring Focus", th_style),
        _p("Official Source Title (Clickable)", th_style),
    ]]
    for witem in watchlist[:6]:
        wid = witem.get("project_id")
        wurl = witem.get("official_source_url")
        wtitle = witem.get("official_source_title") or "Official project-specific document unavailable in current records."
        wsrc = (
            _link_p(wtitle, wurl, cell_bold_style)
            if (wurl and "not available" not in wtitle.lower() and "unavailable" not in wtitle.lower())
            else _p("Official project-specific document unavailable in current records.", cell_style)
        )
        wl_rows.append([
            _markup_p(_proj_ref_xml(wid, f"#{wid} {witem.get('project_name', '')}"), cell_style),
            _p(f"{witem.get('location', '')}\n({_friendly_status(witem.get('current_status', ''))})", cell_style),
            _p(_sentence_clip(witem.get("next_milestone", "Not available in current records."), 160), cell_style),
            wsrc,
        ])
    story.append(_styled_table(wl_rows, [48 * mm, 32 * mm, 52 * mm, 56 * mm], pad_x=3, pad_y=2.0))
    story.append(Spacer(1, 2.5 * mm))

    story.append(_p("Missing Evidence, Verification Limitations & Recommended Next Actions", styles["h3"]))
    story.append(
        _markup_p(
            f"* <b>Missing Evidence & Verification Gaps:</b> {miss_off_cnt} of {len(detailed_projects)} project(s) lack project-specific official documents; "
            f"{partial_cnt} are Partially Verified, {unver_cnt} Unverified, {ver_sum.get('conflicts_count', 0)} have conflicting claims, and "
            f"{ver_sum.get('incomplete_projects_count', 0)} carry missing financial/timeline/authority fields.<br/>"
            "* <b>Recommended Next Management Actions:</b> (1) Request site-access and feeder-road verification for High-Relevance Direct Scope projects on CMRL Corridor 4, NH-48, and GST Road; "
            "(2) Prioritize official document corroboration for Partially Verified corridor links before land commitments; "
            "(3) Re-verify official tender/construction milestones on the next scheduled intelligence cycle.",
            cell_style,
        )
    )

    doc.build(
        story,
        canvasmaker=lambda *a, **kw: _NumberedCanvas(
            *a,
            footer_label=f"{report_title} | Generated {gen_ts}",
            generated_label=f"Snapshot: {snapshot_ts}",
            **kw,
        ),
    )
    pdf_bytes = buf.getvalue()
    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    return pdf_bytes, page_count


def generate_consolidated_management_pdf(
    *,
    projects: Sequence[InfrastructureProject],
    management_summary: dict[str, Any],
) -> bytes:
    """Build Management Project Brief PDF (strict <= 10 pages, zero clipped titles)."""
    last_bytes = b""
    for p_cap, d_lvl in ((5, 0), (5, 1), (4, 1), (4, 2)):
        pdf_bytes, page_count = _render_compact_management_pdf(
            projects=projects,
            management_summary=management_summary,
            priority_cap=p_cap,
            density_level=d_lvl,
        )
        last_bytes = pdf_bytes
        if page_count <= 10:
            return pdf_bytes
    return last_bytes
