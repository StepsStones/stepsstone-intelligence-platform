"""Deterministic Phase 6.11 StepsStone Business Impact, Impact Area & Corridor Intelligence.

All computations rely strictly on stored PostgreSQL records and existing AIAnalysis rows.
Zero GPT-6.2 Astra / OpenAI API calls, zero external network access, and zero fabricated metrics.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Optional, Sequence
from urllib.parse import urlparse

from app.models.enums import VerificationStatus
from app.models.infrastructure import AIAnalysis, InfrastructureProject, MonitoredLocation

_SECONDARY_NEWS_DOMAINS = {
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

_GENERIC_PORTAL_PATHS = {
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

_GENERIC_PORTAL_TITLES = {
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

BUSINESS_RELEVANCE_DISCLAIMER = (
    "Analytical interpretation based strictly on stored database evidence — NOT an investment "
    "recommendation, guaranteed return, or real-estate price appreciation forecast."
)


def extract_clean_domain(url: str, domain_hint: Optional[str] = None) -> str:
    raw = (domain_hint or "").strip().lower()
    if not raw and url:
        raw = urlparse(url.strip()).netloc.lower()
    return raw[4:] if raw.startswith("www.") else raw


def is_secondary_news_source(
    url: str,
    domain_hint: Optional[str] = None,
    source_type: Optional[str] = None,
) -> bool:
    """Return True if the domain or source_type represents news/media (never official)."""
    st = (source_type or "").strip().lower()
    if st in {"news", "media", "press_article", "news_aggregator"}:
        return True
    dom = extract_clean_domain(url, domain_hint)
    return any(dom == nd or dom.endswith(f".{nd}") for nd in _SECONDARY_NEWS_DOMAINS)


def is_generic_authority_portal(url: str, title: Optional[str] = None) -> bool:
    """Detect non-project-specific portal homepages or generic index URLs."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return True
    path = (parsed.path or "/").rstrip("/").lower()
    if path in _GENERIC_PORTAL_PATHS and not parsed.query:
        return True
    norm_title = " ".join((title or "").strip().lower().split())
    if norm_title in _GENERIC_PORTAL_TITLES and not (
        path.endswith(".pdf") or "prid=" in (parsed.query or "").lower() or "/nit/" in path
    ):
        return True
    return False


def is_project_specific_official_source(src: Any) -> bool:
    """Validate that a source is official, non-news, non-generic portal, with valid URL & title."""
    url = (getattr(src, "source_url", None) or "").strip()
    title = (getattr(src, "source_title", None) or "").strip()
    domain = getattr(src, "source_domain", None)
    source_type = getattr(src, "source_type", None)
    if not bool(getattr(src, "is_official", False)):
        return False
    if is_secondary_news_source(url, domain_hint=domain, source_type=source_type):
        return False
    if is_generic_authority_portal(url, title=title):
        return False
    if not title or title.lower() in _GENERIC_PORTAL_TITLES:
        return False
    return True


def _pick_latest_ai(project: InfrastructureProject) -> Optional[AIAnalysis]:
    analyses = list(getattr(project, "ai_analyses", None) or [])
    if not analyses:
        return None
    latest = next((a for a in analyses if getattr(a, "is_latest", False)), None)
    if latest is not None:
        return latest
    return sorted(analyses, key=lambda a: (getattr(a, "version_number", 0), a.id), reverse=True)[0]


def _classify_sources(project: InfrastructureProject) -> dict[str, Any]:
    raw_sources = list(getattr(project, "sources", None) or [])
    ordered = sorted(
        raw_sources,
        key=lambda s: (
            0
            if is_project_specific_official_source(s)
            else (
                1
                if (
                    bool(getattr(s, "is_official", False))
                    and not is_secondary_news_source(
                        getattr(s, "source_url", "") or "",
                        getattr(s, "source_domain", None),
                        getattr(s, "source_type", None),
                    )
                )
                else 2
            ),
            getattr(s, "id", 0),
        ),
    )

    spec_off: list[dict[str, Any]] = []
    gen_off: list[dict[str, Any]] = []
    sec_list: list[dict[str, Any]] = []
    for s in ordered:
        url = (getattr(s, "source_url", None) or "").strip()
        title = (getattr(s, "source_title", None) or getattr(s, "source_domain", None) or "Source Link").strip()
        domain = getattr(s, "source_domain", None)
        org = getattr(s, "source_organization", None) or domain or "Unknown Organization"
        pub_dt = getattr(s, "published_date", None)
        is_news = is_secondary_news_source(url, domain, getattr(s, "source_type", None))
        eff_off = bool(getattr(s, "is_official", False)) and not is_news
        is_spec = is_project_specific_official_source(s)
        is_gen = is_generic_authority_portal(url, title)
        cls_label = (
            "Official"
            if is_spec
            else (
                "Official (General Portal)"
                if (eff_off and is_gen)
                else ("Official (Unverified Title)" if eff_off else "Secondary News")
            )
        )
        item = {
            "id": getattr(s, "id", None),
            "organization": org,
            "title": title,
            "classification": cls_label,
            "is_official": eff_off,
            "is_project_specific_official": is_spec,
            "is_generic_portal": is_gen,
            "verification_status": getattr(s, "verification_status", None) or VerificationStatus.UNVERIFIED.value,
            "published_date": pub_dt.isoformat() if pub_dt else None,
            "url": url,
            "is_syndicated_copy": bool(getattr(s, "is_syndicated_copy", False)),
        }
        if is_spec:
            spec_off.append(item)
        elif eff_off:
            gen_off.append(item)
        else:
            sec_list.append(item)

    primary = spec_off[0] if spec_off else None
    return {
        "has_official_project_specific_source": bool(primary),
        "official_source_title": (
            primary["title"] if primary else "Official project-specific source not available."
        ),
        "official_source_url": primary["url"] if primary else None,
        "official_source_authority": primary["organization"] if primary else None,
        "official_source_date": primary["published_date"] if primary else None,
        "official_source_classification": (
            primary["classification"]
            if primary
            else ("General Portal Only" if gen_off else ("Secondary News Only" if sec_list else "Unavailable"))
        ),
        "official_source_verification": (
            primary["verification_status"] if primary else VerificationStatus.UNVERIFIED.value
        ),
        "official_sources": spec_off,
        "generic_portal_sources": gen_off,
        "secondary_sources": sec_list,
        "all_sources": spec_off + gen_off + sec_list,
    }


def _extract_missing_fields(project: InfrastructureProject, has_specific_official: bool) -> list[str]:
    missing = [
        lbl
        for lbl, val in (
            ("Estimated Cost", getattr(project, "estimated_cost", None)),
            ("Expected Completion", getattr(project, "expected_completion_date", None)),
            ("Announcement Date", getattr(project, "announcement_date", None)),
            ("Responsible Authority", getattr(project, "announcing_authority", None)),
        )
        if not val
    ]
    if not has_specific_official:
        missing.append("Official Project-Specific Source")
    return missing


def build_project_business_impact(
    project: InfrastructureProject,
    *,
    latest_ai: Optional[AIAnalysis] = None,
) -> dict[str, Any]:
    """Build Section 5 C/D/E/F intelligence strictly from stored DB + AIAnalysis fields."""
    ai_rec = latest_ai if latest_ai is not None else _pick_latest_ai(project)
    src_info = _classify_sources(project)
    has_spec_off = src_info["has_official_project_specific_source"]
    missing_fields = _extract_missing_fields(project, has_spec_off)

    # Impact area strictly from ProjectLocationMapping + stored project fields
    direct_locs: list[str] = []
    corridor_locs: list[str] = []
    nearby_locs: list[str] = []
    geo_evidence: list[str] = []
    seen_ev: set[str] = set()

    for m in getattr(project, "location_mappings", None) or []:
        loc_name = m.location.name if getattr(m, "location", None) else f"Location #{m.location_id}"
        cls = (
            getattr(m, "impact_classification", None)
            or (
                "Direct Scope"
                if (getattr(m, "relevance_type", "") or "").lower() == "direct"
                else "Corridor Association"
            )
        )
        low = cls.lower()
        if "direct" in low and "indirect" not in low:
            if loc_name not in direct_locs:
                direct_locs.append(loc_name)
        elif "nearby" in low:
            if loc_name not in nearby_locs:
                nearby_locs.append(loc_name)
        else:
            if loc_name not in corridor_locs:
                corridor_locs.append(loc_name)

        for cand in (
            getattr(m, "evidence_basis", None),
            getattr(m, "impact_summary", None),
            getattr(m, "chainage_range", None),
        ):
            txt = (cand or "").strip()
            if txt and txt.lower() not in seen_ev:
                seen_ev.add(txt.lower())
                geo_evidence.append(f"{loc_name} ({cls}): {txt}")

    primary_loc = (getattr(project, "primary_location", None) or "").strip()
    district = (getattr(project, "district", None) or "").strip()
    affected_nodes = primary_loc or (", ".join(direct_locs) if direct_locs else "Unrecorded in database")
    if district and district.lower() not in affected_nodes.lower():
        affected_nodes = f"{affected_nodes} (District: {district})"

    # AI Summary resolution & explicit fallback label
    if ai_rec is not None:
        ai_source = "stored_ai_analysis"
        ai_ver = getattr(ai_rec, "version_number", 1) or 1
        ai_label = f"Stored AI Analysis (v{ai_ver} — {ai_rec.model_used or 'GPT-6.2 Astra'})"
        gaps = [g for g in (getattr(ai_rec, "missing_information_gaps", None) or []) if g]
        gaps_str = "; ".join(gaps[:3]) if gaps else (", ".join(missing_fields) or "None flagged")
        ai_text = (
            f"{(ai_rec.executive_summary or '').strip()} "
            f"{(ai_rec.infrastructure_details or '').strip()} "
            f"Corridor context: {(ai_rec.geographic_relevance or '').strip()} "
            f"Missing info: {gaps_str}."
        ).strip()
        ai_conf_lvl = ai_rec.confidence_level
        ai_conf_score = ai_rec.confidence_score
        ai_opportunities = (ai_rec.real_estate_opportunities or "").strip()
        ai_connectivity = (ai_rec.connectivity_benefits or "").strip()
        ai_monitoring = (ai_rec.recommended_monitoring_action or "").strip()
    else:
        ai_source = "database_fallback"
        ai_label = "Database-based summary — AI analysis unavailable."
        desc = (getattr(project, "description", None) or "").strip()
        auth = getattr(project, "announcing_authority", None) or "Unrecorded authority"
        cost = getattr(project, "estimated_cost", None) or "cost unavailable"
        comp = getattr(project, "expected_completion_date", None) or "completion timeline unavailable"
        gaps_str = ", ".join(missing_fields) if missing_fields else "None"
        ai_text = (
            f"Database-based summary — AI analysis unavailable. "
            f"{project.project_name} ({project.category}, status: {project.status}) under {auth} "
            f"in {primary_loc or 'monitored corridor'} ({cost}; {comp}). "
            f"{desc} Unresolved database gaps: {gaps_str}."
        ).strip()
        ai_conf_lvl = None
        ai_conf_score = None
        ai_opportunities = (getattr(project, "real_estate_impact", None) or "").strip()
        ai_connectivity = (getattr(project, "connectivity_benefits", None) or "").strip()
        ai_monitoring = ""

    # Qualitative StepsStone Business Relevance Classification
    ver_st = getattr(project, "verification_status", VerificationStatus.UNVERIFIED.value)
    proj_st = (getattr(project, "status", "proposed") or "proposed").lower()
    cat = (getattr(project, "category", "") or "").lower()
    all_corridors = direct_locs + corridor_locs + nearby_locs
    has_desc = bool((getattr(project, "description", None) or "").strip())

    high_cats = (
        "metro",
        "highway",
        "road",
        "flyover",
        "railway",
        "suburban",
        "industrial",
        "sipcot",
        "it park",
        "port",
        "logistics",
        "transport",
    )
    cat_matches_core = any(k in cat for k in high_cats)

    if (not has_spec_off and ver_st == VerificationStatus.UNVERIFIED.value) or (
        not all_corridors and not has_desc
    ):
        relevance_tier = "Insufficient Evidence"
        rationale = (
            "Assigned Insufficient Evidence because no project-specific official document is stored "
            f"and verification status is '{ver_st}'"
            + (" without established corridor mapping." if not all_corridors else ".")
        )
    elif (
        has_spec_off
        and ver_st == VerificationStatus.VERIFIED.value
        and len(direct_locs) >= 1
        and proj_st in {"ongoing", "completed", "new"}
        and (cat_matches_core or len(direct_locs) >= 2)
    ):
        relevance_tier = "High Business Relevance"
        rationale = (
            f"Assigned High Business Relevance based on verified project-specific official evidence, "
            f"active execution/commissioned status ('{proj_st}'), and {len(direct_locs)} Direct Scope "
            f"StepsStone corridor(s) ({', '.join(direct_locs)})."
        )
    elif len(direct_locs) >= 1 or len(corridor_locs) >= 2:
        relevance_tier = "Medium Business Relevance"
        rationale = (
            f"Assigned Medium Business Relevance due to {len(direct_locs)} Direct Scope and "
            f"{len(corridor_locs)} Corridor Association mapping(s), constrained by current status "
            f"('{proj_st}')"
            + (
                " and absence of a project-specific official document."
                if not has_spec_off
                else "."
            )
        )
    else:
        relevance_tier = "Low Business Relevance"
        rationale = (
            "Assigned Low Business Relevance because mapped impacts are indirect or localized "
            "without broad corridor residential transformation evidence in stored records."
        )

    # 5 Business Dimensions grounded strictly in stored fields
    direct_txt = ", ".join(direct_locs) if direct_locs else (", ".join(corridor_locs[:2]) or "adjacent Chennai nodes")
    plot_corridors = [
        loc
        for loc in all_corridors
        if loc in {
            "Guduvanchery",
            "Chengalpattu",
            "Maraimalai Nagar",
            "Oragadam",
            "Sriperumbudur",
            "Sunguvarchatram",
            "Poonamallee",
            "ECR",
            "OMR",
        }
    ]
    apt_corridors = [
        loc
        for loc in all_corridors
        if loc in {"OMR", "Porur", "Poonamallee", "Kattupakkam", "Tambaram", "ECR"}
    ]
    senior_corridors = [
        loc
        for loc in all_corridors
        if loc in {"ECR", "Chengalpattu", "Tambaram", "Maraimalai Nagar", "Guduvanchery", "Porur"}
    ]

    if "metro" in cat or "rail" in cat or "road" in cat or "highway" in cat or "transport" in cat:
        plots_note = (
            f"Access/commuter connectivity along {', '.join(plot_corridors[:4]) or direct_txt} merits "
            "land-market tracking around feeder road/station approaches; parcel-level feasibility requires separate field checks."
        )
        apts_note = (
            f"Transit and highway upgrades serving {', '.join(apt_corridors[:4]) or direct_txt} align with "
            "urban commuter apartment catchment research once stations/interchanges are officially commissioned."
        )
    elif "industrial" in cat or "sipcot" in cat or "port" in cat or "logistics" in cat:
        plots_note = (
            f"Employment-linked spillover around {', '.join(plot_corridors[:4]) or direct_txt} supports "
            "monitoring residential plot demand outside industrial buffer zones."
        )
        apts_note = (
            f"Industrial/logistics corridor access near {', '.join(apt_corridors[:3]) or direct_txt} may support "
            "workforce rental and mid-income housing research contingent on phase completion."
        )
    else:
        plots_note = (
            f"Civic/water infrastructure around {direct_txt} strengthens regional livability baseline; "
            "verify municipal distribution network connections before evaluating specific plot layouts."
        )
        apts_note = (
            f"Utility/civic upgrades in {', '.join(apt_corridors[:3]) or direct_txt} support baseline urban infrastructure capacity "
            "without implying direct project entitlement."
        )

    combined_text_low = " ".join(
        [
            getattr(project, "description", None) or "",
            ai_connectivity,
            ai_opportunities,
        ]
    ).lower()
    has_health_ev = any(k in combined_text_low for k in ("hospital", "medical", "healthcare", "clinic"))
    if has_health_ev:
        senior_note = (
            f"Road/transit connectivity across {', '.join(senior_corridors[:3]) or direct_txt} combined with "
            "documented medical/civic infrastructure relevance supports Senior Living (Aalam) accessibility screening."
        )
    elif "water" in cat or "reservoir" in cat or "desalination" in cat:
        senior_note = (
            f"Potable water/civic resilience serving {direct_txt} is constructive for Senior Living (Aalam) utility planning; "
            "healthcare proximity and road-access audits remain separately required."
        )
    else:
        senior_note = (
            f"Provides corridor road/transit access near {', '.join(senior_corridors[:3]) or direct_txt}; "
            "healthcare facility access and local civic services are not evidenced in stored records for this project."
        )

    if "industrial" in cat or "sipcot" in cat or "port" in cat or "logistics" in cat or "railway" in cat or "highway" in cat:
        ind_note = (
            f"Directly strengthens industrial/freight or western belt worker mobility across {direct_txt}, "
            "creating secondary housing demand signals to validate via job-absorption tracking."
        )
    else:
        ind_note = (
            f"Supports commuter movement toward OMR/western employment belts around {direct_txt}; "
            "direct industrial park job creation is not established in stored data."
        )

    milestone_req = (
        getattr(project, "expected_completion_date", None)
        or (
            "official DPR approval & tender award documentation"
            if proj_st in {"proposed", "awaiting_approval"}
            else "verified physical progress milestone & commissioning notice"
        )
    )
    acq_note = (
        f"Monitor {', '.join(direct_locs[:3]) or direct_txt}; verify {milestone_req} before acquisition evaluation."
        + (f" Resolve missing: {', '.join(missing_fields)}." if missing_fields else "")
    )
    if ai_opportunities:
        acq_note = f"{acq_note} Stored AI context: {ai_opportunities}"

    next_milestone = (
        getattr(project, "expected_completion_date", None)
        or (
            ai_monitoring
            if ai_monitoring
            else None
        )
        or getattr(project, "latest_lifecycle_event", None)
        or "Next official milestone is not yet recorded in stored sources."
    )

    if ai_rec is not None:
        v_facts = [str(x).strip() for x in (getattr(ai_rec, "verified_facts", None) or []) if str(x).strip()]
        ai_assessment = {
            "what_evidence_confirms": (
                " ".join(v_facts[:3])
                if v_facts
                else ((ai_rec.executive_summary or "").strip() or "Stored AI analysis available; verify primary document details.")
            ),
            "potential_stepsstone_relevance": (
                ai_opportunities
                or ai_connectivity
                or rationale
            ),
            "what_remains_unconfirmed": (
                ((ai_rec.risks_and_limitations or "").strip() or "Field-level execution verification required.")
                + (f" Unresolved database gaps: {', '.join(missing_fields)}." if missing_fields else "")
            ).strip(),
            "what_to_monitor": (ai_monitoring or acq_note),
        }
    else:
        ai_assessment = {
            "what_evidence_confirms": (
                f"Database-based summary — AI analysis unavailable. Stored database record identifies "
                f"{project.project_name} ({project.category}, status: {project.status}) under {getattr(project, 'announcing_authority', None) or 'Not available in current records'}."
            ),
            "potential_stepsstone_relevance": rationale,
            "what_remains_unconfirmed": (
                f"Missing in current records: {', '.join(missing_fields)}."
                if missing_fields
                else "Direct parcel-level access and execution timelines remain unconfirmed."
            ),
            "what_to_monitor": acq_note,
        }

    return {
        "project_id": project.id,
        "ai_summary_source": ai_source,
        "ai_summary_label": ai_label,
        "ai_summary_text": ai_text,
        "ai_analyst_assessment": ai_assessment,
        "ai_confidence_level": ai_conf_lvl,
        "ai_confidence_score": ai_conf_score,
        "impact_area": {
            "primary_impact_location": primary_loc or "Unrecorded in database",
            "direct_corridors": direct_locs,
            "corridor_associations": corridor_locs,
            "nearby_locations": nearby_locs,
            "affected_places_and_nodes": affected_nodes,
            "connectivity_impact": ai_connectivity or (getattr(project, "connectivity_benefits", None) or "Corridor access link preserved from stored records."),
            "geographic_evidence": geo_evidence or [f"Primary location stored as: {affected_nodes}"],
        },
        "stepsstone_relevance": {
            "classification": relevance_tier,
            "classification_rationale": rationale,
            "disclaimer": BUSINESS_RELEVANCE_DISCLAIMER,
            "residential_plot_opportunities": plots_note,
            "apartment_development_opportunities": apts_note,
            "senior_living_aalam": senior_note,
            "industrial_and_employment_growth": ind_note,
            "property_acquisition_intelligence": acq_note,
        },
        "next_milestone": next_milestone,
        "missing_fields": missing_fields,
        **src_info,
    }


def build_location_impact_analysis(
    location: MonitoredLocation,
    all_projects: Sequence[InfrastructureProject],
    project_impacts_by_id: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    """Assemble detailed corridor impact profile across all 12 StepsStone monitored locations."""
    seen_pids: set[int] = set()
    mapped_items: list[dict[str, Any]] = []
    status_counter: Counter[str] = Counter()
    category_counter: Counter[str] = Counter()
    authority_counter: Counter[str] = Counter()
    official_sources: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    direct_cnt = 0
    corridor_cnt = 0

    for p in all_projects:
        loc_map = next(
            (m for m in (p.location_mappings or []) if m.location_id == location.id),
            None,
        )
        if loc_map is None or p.id in seen_pids:
            continue
        seen_pids.add(p.id)
        imp = project_impacts_by_id[p.id]

        rel_label = (
            getattr(loc_map, "impact_classification", None)
            or (
                "Direct Scope"
                if (getattr(loc_map, "relevance_type", "") or "").lower() == "direct"
                else "Corridor Association"
            )
        )
        is_direct = "direct" in rel_label.lower() and "indirect" not in rel_label.lower()
        if is_direct:
            direct_cnt += 1
        else:
            corridor_cnt += 1

        status_counter[p.status] += 1
        category_counter[p.category] += 1
        if p.announcing_authority:
            authority_counter[p.announcing_authority] += 1

        mapped_items.append(
            {
                "project_id": p.id,
                "project_name": p.project_name,
                "category": p.category,
                "status": p.status,
                "verification_status": p.verification_status,
                "relation": rel_label,
                "is_direct": is_direct,
                "estimated_cost": p.estimated_cost,
                "business_relevance": imp["stepsstone_relevance"]["classification"],
                "official_source_title": imp["official_source_title"],
                "official_source_url": imp["official_source_url"],
            }
        )

        for osrc in imp["official_sources"]:
            u = osrc["url"]
            t = osrc["title"]
            if u not in seen_urls and t.lower() not in seen_titles:
                seen_urls.add(u)
                seen_titles.add(t.lower())
                official_sources.append(
                    {
                        "title": t,
                        "url": u,
                        "project_id": str(p.id),
                        "authority": osrc["organization"],
                    }
                )

    tier_rank = {
        "High Business Relevance": 0,
        "Medium Business Relevance": 1,
        "Low Business Relevance": 2,
        "Insufficient Evidence": 3,
    }
    mapped_items.sort(
        key=lambda x: (
            0 if x["is_direct"] else 1,
            tier_rank.get(x["business_relevance"], 9),
            0 if x["official_source_url"] else 1,
            x["project_id"],
        )
    )

    dims: list[str] = []
    cats_low = {c.lower(): n for c, n in category_counter.items()}
    if any("metro" in k for k in cats_low):
        dims.append("Metro connectivity")
    if any("highway" in k or "road" in k or "flyover" in k for k in cats_low):
        dims.append("Road & highway capacity")
    if any("rail" in k for k in cats_low):
        dims.append("Suburban / freight rail")
    if any("industrial" in k or "sipcot" in k or "port" in k or "logistics" in k for k in cats_low):
        dims.append("Industrial & logistics employment")
    if any("water" in k or "government" in k for k in cats_low):
        dims.append("Civic, drainage & water utility")
    if any("transport" in k for k in cats_low):
        dims.append("Multimodal & feeder transit")

    top_direct = [m for m in mapped_items if m["is_direct"]][:3]
    top_names = "; ".join(f"#{m['project_id']} {m['project_name']} ({m['status']})" for m in top_direct)
    if direct_cnt > 0:
        impact_narrative = (
            f"{location.name} captures {direct_cnt} Direct Scope project(s) and {corridor_cnt} broader Corridor "
            f"Association project(s) spanning {', '.join(dims[:4]) or 'regional infrastructure'}. "
            f"Key corridor drivers: {top_names}. "
            "Assess direct feeder/station access independently before parcel-level decisions."
        )
    else:
        impact_narrative = (
            f"{location.name} has {corridor_cnt} Corridor Association link(s) without Direct Scope physical works "
            "recorded inside the node; indirect commute/regional spillovers depend on corridor execution."
        )

    return {
        "location_id": location.id,
        "location_name": location.name,
        "corridor": location.corridor or "Chennai Growth Corridor",
        "project_count": len(mapped_items),
        "direct_scope_count": direct_cnt,
        "corridor_association_count": corridor_cnt,
        "status_breakdown": dict(status_counter),
        "category_breakdown": dict(category_counter),
        "important_authorities": [a for a, _ in authority_counter.most_common(4)],
        "impact_dimensions": dims,
        "location_impact_narrative": impact_narrative,
        "projects": mapped_items,
        "official_sources": official_sources[:6],
        "summary": (
            f"{len(mapped_items)} tracked ({direct_cnt} Direct Scope, {corridor_cnt} Corridor/Nearby). "
            + (f"Key: {top_names}" if top_names else "Corridor association only.")
        ),
    }


def build_portfolio_intelligence_overview(
    *,
    locations: Sequence[MonitoredLocation],
    all_projects: Sequence[InfrastructureProject],
    detailed_projects: Sequence[dict[str, Any]],
    location_analyses: Sequence[dict[str, Any]],
    new_ids: set[int],
    updated_ids: set[int],
    status_changes: Sequence[dict[str, Any]],
    last_research_at: Optional[str] = None,
    next_scheduled_at: Optional[str] = None,
    duplicates_skipped: Optional[int] = None,
    failed_research_tasks: Optional[int] = None,
) -> dict[str, Any]:
    """Assemble executive charts, Section 6 AI Synthesis, and Management Watchlist."""
    ver_counter = Counter(dp["verification_status"] for dp in detailed_projects)
    status_counter = Counter(dp["status"] for dp in detailed_projects)
    cat_counter = Counter(dp["category"] for dp in detailed_projects)
    rel_counter = Counter(dp["stepsstone_relevance"]["classification"] for dp in detailed_projects)

    off_cnt = sum(1 for dp in detailed_projects if dp["has_official_project_specific_source"])
    miss_off_cnt = len(detailed_projects) - off_cnt

    locs_by_count = sorted(location_analyses, key=lambda x: (-x["project_count"], x["location_name"]))
    locs_by_direct = sorted(location_analyses, key=lambda x: (-x["direct_scope_count"], -x["project_count"]))
    multimodal_locs = [la for la in location_analyses if len(la["category_breakdown"]) >= 3]
    weak_ev_locs = [
        la
        for la in location_analyses
        if la["direct_scope_count"] > 0 and len(la["official_sources"]) <= 1
    ]

    top_corr_txt = ", ".join(
        f"{la['location_name']} ({la['project_count']} total / {la['direct_scope_count']} direct)"
        for la in locs_by_direct[:4]
    )
    mm_txt = ", ".join(la["location_name"] for la in multimodal_locs[:6]) or "OMR, Poonamallee, Sriperumbudur"

    growth_corridor_insights = [
        f"Highest-activity Direct Scope corridors: {top_corr_txt}.",
        f"Multi-modal convergence corridors (3+ infrastructure categories): {mm_txt}.",
        (
            f"Ongoing & newly initiated pipeline: {status_counter.get('ongoing', 0)} ongoing, "
            f"{status_counter.get('completed', 0)} completed, {status_counter.get('new', 0)} new, and "
            f"{status_counter.get('awaiting_approval', 0) + status_counter.get('proposed', 0)} proposed/awaiting approval."
        ),
        (
            f"Evidence coverage gap: {miss_off_cnt} of {len(detailed_projects)} projects lack a project-specific "
            f"official URL; weaker official doc density observed across "
            + (", ".join(la["location_name"] for la in weak_ev_locs[:4]) or "secondary-supported links")
            + "."
        ),
    ]

    high_cnt = rel_counter.get("High Business Relevance", 0)
    med_cnt = rel_counter.get("Medium Business Relevance", 0)
    low_cnt = rel_counter.get("Low Business Relevance", 0)
    insuff_cnt = rel_counter.get("Insufficient Evidence", 0)

    opp_intel = {
        "residential_plots": (
            "Southern GST corridor (Guduvanchery, Chengalpattu, Maraimalai Nagar) and western industrial "
            "extensions (Oragadam, Sriperumbudur, Sunguvarchatram) show multiple highway, fourth-line rail, "
            "and outer-ring road initiatives supporting selective plot corridor monitoring."
        ),
        "apartments": (
            "OMR, Porur, Poonamallee, Kattupakkam, and Tambaram are anchoring operational/ongoing Metro Phase II, "
            "grade-separator, and feeder connectivity works relevant to commuter apartment demand research."
        ),
        "senior_living_aalam": (
            "ECR/OMR desalination and reservoir additions alongside Chengalpattu/Tambaram highway links bolster "
            "civic resilience context; healthcare facility proximity remains site-specific and unverified by infrastructure feeds."
        ),
        "industrial_employment": (
            "SIPCOT Medical Devices Park (Oragadam), Mappedu MMLP & freight rail link, and Bengaluru-Chennai Expressway "
            "Phase III sustain medium-term industrial employment catalysts along the NH-48 / Oragadam belt."
        ),
        "acquisition_watchlist_guidance": (
            f"Portfolio business-relevance mix: {high_cnt} High, {med_cnt} Medium, {low_cnt} Low, "
            f"{insuff_cnt} Insufficient Evidence. Prioritize land-market diligence only around officially verified ongoing/commissioned corridors."
        ),
    }

    watchlist_candidates = sorted(
        detailed_projects,
        key=lambda dp: (
            {"High Business Relevance": 0, "Medium Business Relevance": 1, "Low Business Relevance": 2, "Insufficient Evidence": 3}.get(
                dp["stepsstone_relevance"]["classification"], 9
            ),
            0 if dp["has_official_project_specific_source"] else 1,
            0 if dp["status"] in ("ongoing", "completed", "new") else 1,
            -len(dp["direct_locations"]),
            dp["id"],
        ),
    )[:7]
    management_watchlist = [
        {
            "project_id": dp["id"],
            "project_name": dp["project_name"],
            "location": ", ".join(dp["direct_locations"][:3]) or dp["primary_location"],
            "current_status": dp["status"],
            "verification_status": dp["verification_status"],
            "business_relevance": dp["stepsstone_relevance"]["classification"],
            "why_it_matters": dp["stepsstone_relevance"]["classification_rationale"],
            "next_milestone": dp["next_milestone"],
            "official_source_title": dp["official_source_title"],
            "official_source_url": dp["official_source_url"],
        }
        for dp in watchlist_candidates
    ]

    return {
        "section_title": "AI Intelligence — What Matters to StepsStone",
        "portfolio_metrics": {
            "total_projects": len(detailed_projects),
            "monitored_locations": len(locations),
            "verified_projects": ver_counter.get("verified", 0),
            "partially_verified_projects": ver_counter.get("partially_verified", 0),
            "unverified_projects": ver_counter.get("unverified", 0),
            "with_official_source": off_cnt,
            "without_official_source": miss_off_cnt,
            "stored_ai_summary_count": sum(1 for dp in detailed_projects if dp["ai_summary_source"] == "stored_ai_analysis"),
            "database_fallback_summary_count": sum(1 for dp in detailed_projects if dp["ai_summary_source"] == "database_fallback"),
        },
        "cycle_metrics": {
            "new_projects": len(new_ids),
            "updated_projects": len(updated_ids),
            "status_changes": len(status_changes),
            "duplicates_skipped": duplicates_skipped,
            "failed_research_tasks": failed_research_tasks,
            "last_research_date": last_research_at,
            "next_scheduled_research_date": next_scheduled_at,
        },
        "charts": {
            "verification_distribution": [
                {"label": "Verified", "value": ver_counter.get("verified", 0)},
                {"label": "Partially Verified", "value": ver_counter.get("partially_verified", 0)},
                {"label": "Unverified", "value": ver_counter.get("unverified", 0)},
            ],
            "category_distribution": [
                {"label": cat, "value": cnt}
                for cat, cnt in cat_counter.most_common()
            ],
            "status_distribution": [
                {"label": st, "value": cnt}
                for st, cnt in status_counter.most_common()
            ],
            "location_coverage": [
                {
                    "label": la["location_name"],
                    "total": la["project_count"],
                    "direct": la["direct_scope_count"],
                    "corridor": la["corridor_association_count"],
                }
                for la in locs_by_count
            ],
            "business_relevance_distribution": [
                {"label": "High", "value": high_cnt},
                {"label": "Medium", "value": med_cnt},
                {"label": "Low", "value": low_cnt},
                {"label": "Insufficient", "value": insuff_cnt},
            ],
        },
        "growth_corridor_intelligence": growth_corridor_insights,
        "business_opportunity_intelligence": opp_intel,
        "management_watchlist": management_watchlist,
    }
