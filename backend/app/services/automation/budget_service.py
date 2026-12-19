"""API cost control, monthly USD/INR ceiling checks, and durable usage ledger service."""

import json
import math
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from openai.lib._parsing._responses import type_to_text_format_param
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.automation import ApiBudgetUsageLog, AutomationSchedule
from app.models.enums import BudgetRequestStatus

HARD_BUDGET_INR = Decimal("50.00")
SAFE_CEILING_INR = Decimal("45.00")
SAFETY_RESERVE_INR = Decimal("5.00")

CAP_LIMITATION_NOTE = (
    "Pre-request token/tool-call estimates enforce conservative fail-closed ₹50/trigger and ₹100/month automatic "
    "caps before calling Astra. Actual billing occurs asynchronously on OpenAI's side and OpenAI Responses API "
    "typically returns token counts rather than exact billed INR invoices; treat token-derived INR figures as "
    "estimated unless verified billing is returned, and configure hard spending limits in the OpenAI organization/project billing portal."
)


def current_billing_month(dt: Optional[datetime] = None) -> str:
    ref = dt or datetime.now(timezone.utc)
    return ref.strftime("%Y-%m")


def _effective_usd_budget(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Optional[Decimal]:
    if schedule and schedule.monthly_budget_usd is not None:
        return Decimal(schedule.monthly_budget_usd)
    if settings.automation_monthly_budget_usd is not None:
        return Decimal(str(settings.automation_monthly_budget_usd))
    return None


def _effective_inr_budget(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Optional[Decimal]:
    if schedule and schedule.monthly_budget_inr is not None:
        return Decimal(schedule.monthly_budget_inr)
    if settings.automation_monthly_budget_inr is not None:
        return Decimal(str(settings.automation_monthly_budget_inr))
    return None


def _effective_exec_budget_usd(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Optional[Decimal]:
    if schedule and schedule.per_execution_budget_usd is not None:
        return Decimal(schedule.per_execution_budget_usd)
    if settings.automation_execution_budget_usd is not None:
        return Decimal(str(settings.automation_execution_budget_usd))
    return None


def _effective_fx_rate(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Optional[Decimal]:
    raw: Any = None
    if schedule and schedule.usd_to_inr_rate is not None:
        raw = schedule.usd_to_inr_rate
    elif settings.automation_usd_to_inr_rate is not None:
        raw = settings.automation_usd_to_inr_rate
    if raw is None or not _is_finite_number(raw):
        return None
    try:
        dec = Decimal(str(raw))
        return dec if dec > 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def validate_single_request_pricing_and_fx(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> dict[str, Any]:
    """Validate that required GPT-6.2 Astra rates, web-search pricing, and USD->INR rate are positive & finite."""
    missing_or_zero: list[str] = []
    invalid_fields: list[str] = []

    raw_in = settings.openai_input_cost_per_1m_usd
    raw_out = settings.openai_output_cost_per_1m_usd
    raw_reason = settings.openai_reasoning_cost_per_1m_usd
    raw_ws = settings.openai_web_search_cost_per_call_usd
    raw_add = settings.single_request_additional_charge_inr

    if not _is_finite_number(raw_in):
        invalid_fields.append("OPENAI_INPUT_COST_PER_1M_USD")
    elif Decimal(str(raw_in)) <= 0:
        missing_or_zero.append("OPENAI_INPUT_COST_PER_1M_USD")

    if not _is_finite_number(raw_out):
        invalid_fields.append("OPENAI_OUTPUT_COST_PER_1M_USD")
    elif Decimal(str(raw_out)) <= 0:
        missing_or_zero.append("OPENAI_OUTPUT_COST_PER_1M_USD")

    if raw_reason is not None:
        if not _is_finite_number(raw_reason):
            invalid_fields.append("OPENAI_REASONING_COST_PER_1M_USD")
        elif Decimal(str(raw_reason)) <= 0:
            missing_or_zero.append("OPENAI_REASONING_COST_PER_1M_USD")

    if not _is_finite_number(raw_ws):
        invalid_fields.append("OPENAI_WEB_SEARCH_COST_PER_CALL_USD")
    elif Decimal(str(raw_ws)) <= 0:
        missing_or_zero.append("OPENAI_WEB_SEARCH_COST_PER_CALL_USD")

    if not _is_finite_number(raw_add) or Decimal(str(raw_add)) < 0:
        invalid_fields.append("SINGLE_REQUEST_ADDITIONAL_CHARGE_INR")

    if invalid_fields:
        pricing_status = "invalid"
    elif missing_or_zero:
        pricing_status = "missing_or_zero"
    else:
        pricing_status = "configured"

    fx: Optional[Decimal] = None
    fx_status = "configured"
    try:
        fx = _effective_fx_rate(schedule, settings)
        if fx is None or not _is_finite_number(fx) or fx <= 0:
            fx_status = "missing_or_invalid"
            fx = None
    except (InvalidOperation, TypeError, ValueError):
        fx_status = "missing_or_invalid"
        fx = None

    valid = pricing_status == "configured" and fx_status == "configured"
    reasons: list[str] = []
    if invalid_fields:
        reasons.append(f"invalid pricing values for {', '.join(invalid_fields)}")
    if missing_or_zero:
        reasons.append(
            f"missing or zero pricing rates for {', '.join(missing_or_zero)} (zero pricing is never treated as free)"
        )
    if fx_status != "configured":
        reasons.append("missing or non-positive USD/INR exchange rate (AUTOMATION_USD_TO_INR_RATE)")

    return {
        "valid": valid,
        "pricing_configuration_status": pricing_status,
        "currency_conversion_status": fx_status,
        "missing_or_zero_fields": missing_or_zero,
        "invalid_fields": invalid_fields,
        "fx_rate": fx,
        "reason": "; ".join(reasons) if reasons else None,
    }


def _is_pricing_configured(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> bool:
    return bool(validate_single_request_pricing_and_fx(schedule, settings)["valid"])


def effective_safe_execution_ceiling_inr(
    exec_cap_inr: Decimal,
    effective_cap_inr: Decimal,
    settings: Settings,
) -> Decimal:
    """Enforce <= ₹45.00 safe execution ceiling keeping at least ₹5.00 safety reserve untouched."""
    pct_target = (effective_cap_inr * (Decimal("1") - Decimal(str(settings.single_request_safety_reserve_pct)))).quantize(
        Decimal("0.01")
    )
    reserve_deducted = max(Decimal("0.00"), exec_cap_inr - SAFETY_RESERVE_INR).quantize(Decimal("0.01"))
    return min(SAFE_CEILING_INR, reserve_deducted, pct_target)


def evaluate_inr_budget_ceiling(
    estimated_max_inr: Optional[Decimal],
    *,
    schedule: Optional[AutomationSchedule] = None,
    settings: Optional[Settings] = None,
    effective_cap_inr: Optional[Decimal] = None,
) -> tuple[bool, Optional[str], dict[str, Any]]:
    """Enforce strict Phase 8 rule: <= ₹45.00 passes; > ₹45.00 (including ₹45.01, ₹50.00, > ₹50) is blocked."""
    cfg = settings or get_settings()
    hard_cap = min(HARD_BUDGET_INR, effective_single_execution_budget_inr(schedule, cfg))
    eff_cap = min(hard_cap, effective_cap_inr) if effective_cap_inr is not None else hard_cap
    safe_ceiling = effective_safe_execution_ceiling_inr(hard_cap, eff_cap, cfg)

    meta = {
        "hard_budget_inr": hard_cap,
        "safe_ceiling_inr": safe_ceiling,
        "safety_reserve_inr": SAFETY_RESERVE_INR,
    }
    if estimated_max_inr is None:
        return False, "Estimated INR cost is unavailable; blocking outbound request.", meta

    est = Decimal(estimated_max_inr).quantize(Decimal("0.01"))
    if est > hard_cap:
        return (
            False,
            f"Estimated maximum cost (₹{est}) exceeds ₹{hard_cap} hard trigger budget.",
            meta,
        )
    if est > safe_ceiling:
        return (
            False,
            f"Estimated maximum cost (₹{est}) exceeds ₹{safe_ceiling} safe ceiling (₹{SAFETY_RESERVE_INR} reserve must remain untouched).",
            meta,
        )
    return True, None, meta


def effective_single_execution_budget_inr(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Decimal:
    """Return hard per-execution INR ceiling (default ₹50.00)."""
    cap = Decimal(str(settings.single_request_execution_budget_inr)).quantize(Decimal("0.01"))
    fx = _effective_fx_rate(schedule, settings)
    usd_cap = _effective_exec_budget_usd(schedule, settings)
    if fx is not None and usd_cap is not None and usd_cap > 0:
        inr_from_usd = (usd_cap * fx).quantize(Decimal("0.01"))
        cap = min(cap, inr_from_usd)
    return cap


def effective_automatic_monthly_budget_inr(
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> Decimal:
    """Return automatic monthly INR ceiling (default ₹100.00 across 2 scheduled runs)."""
    cap = Decimal(str(settings.single_request_auto_monthly_budget_inr)).quantize(Decimal("0.01"))
    configured_inr = _effective_inr_budget(schedule, settings)
    if configured_inr is not None and configured_inr > 0:
        cap = min(cap, configured_inr.quantize(Decimal("0.01")))
    return cap


def calculate_token_and_tool_cost(
    *,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    reasoning_tokens: Optional[int] = None,
    web_search_calls: Optional[int] = None,
    fx_rate: Optional[Decimal] = None,
    settings: Settings,
    reported_cost_usd: Optional[Decimal] = None,
) -> dict:
    """Calculate token + web-search cost clearly separating estimated vs API-reported cost."""
    in_rate = Decimal(str(settings.openai_input_cost_per_1m_usd))
    out_rate = Decimal(str(settings.openai_output_cost_per_1m_usd))
    reason_rate = Decimal(
        str(
            settings.openai_reasoning_cost_per_1m_usd
            if settings.openai_reasoning_cost_per_1m_usd is not None
            else settings.openai_output_cost_per_1m_usd
        )
    )
    search_rate = Decimal(str(settings.openai_web_search_cost_per_call_usd))
    pricing_ok = bool(in_rate > 0 or out_rate > 0 or reason_rate > 0)

    est_usd: Optional[Decimal] = None
    est_inr: Optional[Decimal] = None
    if pricing_ok and (input_tokens is not None or output_tokens is not None):
        in_tok = Decimal(max(0, int(input_tokens or 0)))
        tot_out_tok = max(0, int(output_tokens or 0))
        r_tok = max(0, min(tot_out_tok, int(reasoning_tokens or 0)))
        non_reason_out = Decimal(max(0, tot_out_tok - r_tok))
        ws_cnt = Decimal(max(0, int(web_search_calls or 0)))

        raw_usd = (
            (in_tok / Decimal("1000000")) * in_rate
            + (non_reason_out / Decimal("1000000")) * out_rate
            + (Decimal(r_tok) / Decimal("1000000")) * reason_rate
            + (ws_cnt * search_rate)
        )
        est_usd = raw_usd.quantize(Decimal("0.000001"))
        if fx_rate is not None and fx_rate > 0:
            est_inr = (est_usd * Decimal(fx_rate)).quantize(Decimal("0.01"))

    act_usd: Optional[Decimal] = (
        Decimal(reported_cost_usd).quantize(Decimal("0.000001"))
        if reported_cost_usd is not None
        else None
    )
    act_inr: Optional[Decimal] = (
        (act_usd * Decimal(fx_rate)).quantize(Decimal("0.01"))
        if act_usd is not None and fx_rate is not None and fx_rate > 0
        else None
    )

    if act_usd is not None:
        cost_source = "actual_reported"
    elif est_usd is not None:
        cost_source = "estimated_from_tokens"
    else:
        cost_source = "unavailable"

    return {
        "pricing_configured": bool(pricing_ok and fx_rate is not None and fx_rate > 0),
        "estimated_cost_usd": est_usd,
        "estimated_cost_inr": est_inr,
        "actual_reported_cost_usd": act_usd,
        "actual_reported_cost_inr": act_inr,
        "cost_source": cost_source,
        "cost_is_estimated": act_usd is None,
    }


def count_text_tokens(text: str, *, model: Optional[str] = None) -> tuple[int, str]:
    """Count tokens using tiktoken if available, else conservative UTF-8 char heuristic."""
    if not text:
        return 0, "empty"
    try:
        import tiktoken  # type: ignore[import-not-found]

        try:
            enc = tiktoken.encoding_for_model(model or "gpt-4o")
        except KeyError:
            enc = tiktoken.get_encoding("o200k_base")
        return len(enc.encode(text)), "tiktoken"
    except Exception:
        # Conservative ~3 chars/token upper bound across prose, URLs & JSON punctuation
        est = max(math.ceil(len(text) / 3), math.ceil(len(text.encode("utf-8")) * 0.35))
        return est, "conservative_char_heuristic"


def count_transmitted_input_tokens(
    *,
    instructions: str,
    user_prompt: str,
    response_schema: Optional[type[BaseModel]] = None,
    model: Optional[str] = None,
) -> dict[str, Any]:
    """Count full transmitted input tokens (system instructions + prompt + JSON schema overhead)."""
    inst_tok, tok_source = count_text_tokens(instructions, model=model)
    prompt_tok, _ = count_text_tokens(user_prompt, model=model)
    schema_tok = 0
    if response_schema is not None:
        schema_json = json.dumps(type_to_text_format_param(response_schema), separators=(",", ":"))
        schema_tok, _ = count_text_tokens(schema_json, model=model)
    framing_overhead = 64
    base_total = inst_tok + prompt_tok + schema_tok + framing_overhead
    return {
        "instructions_tokens": inst_tok,
        "prompt_tokens": prompt_tok,
        "schema_tokens": schema_tok,
        "framing_overhead_tokens": framing_overhead,
        "base_input_tokens": base_total,
        "tokenizer_source": tok_source,
    }


def plan_single_request_budget(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule],
    trigger_category: str,
    instructions: str,
    user_prompt: str,
    response_schema: Optional[type[BaseModel]] = None,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Dynamically calculate safe input/output/web-search limits inside strict ₹50/trigger ceiling."""
    cfg = settings or get_settings()
    summary = get_monthly_spend_summary(db, schedule=schedule, settings=cfg)
    tok_info = count_transmitted_input_tokens(
        instructions=instructions,
        user_prompt=user_prompt,
        response_schema=response_schema,
        model=cfg.openai_model,
    )
    base_in = int(tok_info["base_input_tokens"])
    pricing_val = validate_single_request_pricing_and_fx(schedule, cfg)
    fx = pricing_val["fx_rate"]
    exec_cap_inr = min(HARD_BUDGET_INR, summary["single_execution_budget_inr"])
    auto_cap_inr = summary["automatic_monthly_budget_inr"]
    auto_spent_inr = summary["automatic_spent_inr"]
    reserve_pct = Decimal(str(cfg.single_request_safety_reserve_pct))
    add_charge_inr = Decimal(str(cfg.single_request_additional_charge_inr)).quantize(Decimal("0.01"))
    safe_ceiling_default = effective_safe_execution_ceiling_inr(exec_cap_inr, exec_cap_inr, cfg)

    if not pricing_val["valid"] or fx is None or fx <= 0:
        reason = (
            f"Budget verification BLOCKED ({pricing_val['reason']}); "
            f"refusing outbound Astra call because ₹{exec_cap_inr} hard limit / ₹{safe_ceiling_default} safe ceiling cannot be verified."
        )
        return {
            "allowed": False,
            "preflight_result": "blocked",
            "reason": reason,
            "pricing_configured": False,
            "pricing_configuration_status": pricing_val["pricing_configuration_status"],
            "currency_conversion_status": pricing_val["currency_conversion_status"],
            "model_name": cfg.openai_model,
            "trigger_category": trigger_category,
            "hard_budget_inr": exec_cap_inr,
            "safe_ceiling_inr": safe_ceiling_default,
            "safety_reserve_inr": SAFETY_RESERVE_INR,
            "execution_budget_cap_inr": exec_cap_inr,
            "safe_target_inr": safe_ceiling_default,
            "safety_reserve_pct": float(reserve_pct),
            "base_input_tokens": base_in,
            "tokenizer_source": tok_info["tokenizer_source"],
            "token_breakdown": tok_info,
            "input_token_limit": base_in,
            "output_token_limit": 0,
            "web_search_call_limit": 0,
            "estimated_max_usd": None,
            "estimated_max_inr": None,
            "cost_breakdown": None,
            "scope_adjusted": False,
            "summary": summary,
        }

    in_rate = Decimal(str(cfg.openai_input_cost_per_1m_usd))
    out_rate = Decimal(
        str(
            max(
                cfg.openai_output_cost_per_1m_usd,
                cfg.openai_reasoning_cost_per_1m_usd or 0.0,
            )
        )
    )
    search_fee_usd = Decimal(str(cfg.openai_web_search_cost_per_call_usd))
    search_in_per_call = int(cfg.single_request_search_tokens_per_call)

    effective_cap_inr = exec_cap_inr
    if trigger_category == "automatic":
        if summary["is_budget_exhausted"]:
            return {
                "allowed": False,
                "preflight_result": "blocked",
                "reason": summary["budget_exhaustion_reason"] or "Configured monthly budget ceiling exhausted.",
                "pricing_configured": True,
                "pricing_configuration_status": pricing_val["pricing_configuration_status"],
                "currency_conversion_status": pricing_val["currency_conversion_status"],
                "model_name": cfg.openai_model,
                "trigger_category": trigger_category,
                "hard_budget_inr": exec_cap_inr,
                "safe_ceiling_inr": safe_ceiling_default,
                "safety_reserve_inr": SAFETY_RESERVE_INR,
                "execution_budget_cap_inr": exec_cap_inr,
                "safe_target_inr": Decimal("0.00"),
                "safety_reserve_pct": float(reserve_pct),
                "base_input_tokens": base_in,
                "tokenizer_source": tok_info["tokenizer_source"],
                "token_breakdown": tok_info,
                "input_token_limit": base_in,
                "output_token_limit": 0,
                "web_search_call_limit": 0,
                "estimated_max_usd": None,
                "estimated_max_inr": None,
                "cost_breakdown": None,
                "scope_adjusted": False,
                "summary": summary,
            }
        auto_rem = max(Decimal("0.00"), auto_cap_inr - auto_spent_inr).quantize(Decimal("0.01"))
        effective_cap_inr = min(effective_cap_inr, auto_rem)

    safe_target_inr = effective_safe_execution_ceiling_inr(exec_cap_inr, effective_cap_inr, cfg)

    desired_tools = int(cfg.single_request_max_tool_calls)
    desired_out = int(cfg.single_request_max_output_tokens)
    min_out = min(desired_out, int(cfg.single_request_min_output_tokens))

    chosen: Optional[dict[str, Any]] = None
    for ws_limit in range(desired_tools, 0, -1):
        est_input_limit = max(
            int(cfg.single_request_estimated_prompt_tokens) if desired_tools == ws_limit and base_in < cfg.single_request_estimated_prompt_tokens else base_in,
            base_in + (ws_limit * search_in_per_call),
        )
        # Keep short-context ceiling safe (272k for GPT-6.2 Astra)
        if est_input_limit > 272000:
            continue
        in_cost_usd = (Decimal(est_input_limit) / Decimal("1000000")) * in_rate
        ws_cost_usd = Decimal(ws_limit) * search_fee_usd
        fixed_inr = ((in_cost_usd + ws_cost_usd) * fx) + add_charge_inr
        rem_for_out_inr = safe_target_inr - fixed_inr
        if rem_for_out_inr <= Decimal("0.00"):
            continue
        if out_rate > 0:
            affordable_out = int((((rem_for_out_inr / fx) / out_rate) * Decimal("1000000")))
        else:
            affordable_out = desired_out
        if affordable_out < min_out:
            continue

        out_limit = min(desired_out, affordable_out)
        out_cost_usd = (Decimal(out_limit) / Decimal("1000000")) * out_rate
        total_usd = (in_cost_usd + out_cost_usd + ws_cost_usd).quantize(Decimal("0.000001"))
        total_inr = ((total_usd * fx) + add_charge_inr).quantize(Decimal("0.01"))
        if total_inr > safe_target_inr or total_inr > exec_cap_inr or total_inr > effective_cap_inr:
            continue

        if (
            trigger_category == "automatic"
            and summary["remaining_usd"] is not None
            and total_usd > summary["remaining_usd"]
        ):
            continue

        chosen = {
            "allowed": True,
            "preflight_result": "allowed",
            "reason": None,
            "pricing_configured": True,
            "pricing_configuration_status": pricing_val["pricing_configuration_status"],
            "currency_conversion_status": pricing_val["currency_conversion_status"],
            "model_name": cfg.openai_model,
            "trigger_category": trigger_category,
            "hard_budget_inr": exec_cap_inr,
            "safe_ceiling_inr": safe_target_inr,
            "safety_reserve_inr": SAFETY_RESERVE_INR,
            "execution_budget_cap_inr": exec_cap_inr,
            "effective_cap_inr": effective_cap_inr,
            "safe_target_inr": safe_target_inr,
            "safety_reserve_pct": float(reserve_pct),
            "base_input_tokens": base_in,
            "tokenizer_source": tok_info["tokenizer_source"],
            "token_breakdown": tok_info,
            "input_token_limit": est_input_limit,
            "output_token_limit": out_limit,
            "web_search_call_limit": ws_limit,
            "estimated_max_usd": total_usd,
            "estimated_max_inr": total_inr,
            "cost_breakdown": {
                "input_tokens_cost_inr": (in_cost_usd * fx).quantize(Decimal("0.01")),
                "output_and_reasoning_max_cost_inr": (out_cost_usd * fx).quantize(Decimal("0.01")),
                "web_search_fee_max_inr": (ws_cost_usd * fx).quantize(Decimal("0.01")),
                "additional_charge_inr": add_charge_inr,
                "search_tokens_reserved": ws_limit * search_in_per_call,
            },
            "scope_adjusted": bool(ws_limit < desired_tools or out_limit < desired_out),
            "summary": summary,
        }
        break

    if chosen is not None:
        return chosen

    # Worst-case minimal footprint check for diagnostic error reporting
    min_in_limit = base_in + search_in_per_call
    min_usd = (
        (Decimal(min_in_limit) / Decimal("1000000")) * in_rate
        + (Decimal(min_out) / Decimal("1000000")) * out_rate
        + search_fee_usd
    ).quantize(Decimal("0.000001"))
    min_inr = ((min_usd * fx) + add_charge_inr).quantize(Decimal("0.01"))
    if trigger_category == "automatic" and (auto_spent_inr + min_inr) > auto_cap_inr:
        reason = (
            f"Automatic monthly budget (₹{auto_cap_inr}) cannot cover minimum safe single-request cost "
            f"(auto spent ₹{auto_spent_inr} + min est ₹{min_inr} > ₹{auto_cap_inr})."
        )
    else:
        reason = (
            f"Minimum safe single-request cost (₹{min_inr} for {min_in_limit} in + {min_out} out + 1 search) "
            f"exceeds permitted safe ceiling ₹{safe_target_inr} (hard cap ₹{exec_cap_inr}, reserve ₹{SAFETY_RESERVE_INR})."
        )
    return {
        "allowed": False,
        "preflight_result": "blocked",
        "reason": reason,
        "pricing_configured": True,
        "pricing_configuration_status": pricing_val["pricing_configuration_status"],
        "currency_conversion_status": pricing_val["currency_conversion_status"],
        "model_name": cfg.openai_model,
        "trigger_category": trigger_category,
        "hard_budget_inr": exec_cap_inr,
        "safe_ceiling_inr": safe_target_inr,
        "safety_reserve_inr": SAFETY_RESERVE_INR,
        "execution_budget_cap_inr": exec_cap_inr,
        "safe_target_inr": safe_target_inr,
        "safety_reserve_pct": float(reserve_pct),
        "base_input_tokens": base_in,
        "tokenizer_source": tok_info["tokenizer_source"],
        "token_breakdown": tok_info,
        "input_token_limit": min_in_limit,
        "output_token_limit": min_out,
        "web_search_call_limit": 1,
        "estimated_max_usd": min_usd,
        "estimated_max_inr": min_inr,
        "cost_breakdown": None,
        "scope_adjusted": False,
        "summary": summary,
    }


def estimate_single_request_max_cost(
    *,
    prompt_chars: int,
    schedule: Optional[AutomationSchedule],
    settings: Settings,
) -> dict:
    """Compute conservative worst-case preflight USD & INR cost for 1 Astra request."""
    fx = _effective_fx_rate(schedule, settings)
    in_rate = Decimal(str(settings.openai_input_cost_per_1m_usd))
    out_rate = Decimal(
        str(
            max(
                settings.openai_output_cost_per_1m_usd,
                settings.openai_reasoning_cost_per_1m_usd or 0.0,
            )
        )
    )
    search_rate = Decimal(str(settings.openai_web_search_cost_per_call_usd))
    est_in_tokens = max(
        int(settings.single_request_estimated_prompt_tokens),
        (max(0, prompt_chars) // 3) + 600,
    )
    max_out_tokens = int(settings.single_request_max_output_tokens)
    max_ws_calls = int(settings.single_request_max_tool_calls)

    pricing_ok = _is_pricing_configured(schedule, settings)
    if not pricing_ok or fx is None:
        return {
            "pricing_configured": False,
            "estimated_input_tokens": est_in_tokens,
            "max_output_tokens": max_out_tokens,
            "max_web_search_calls": max_ws_calls,
            "estimated_max_usd": None,
            "estimated_max_inr": None,
        }

    max_usd = (
        (Decimal(est_in_tokens) / Decimal("1000000")) * in_rate
        + (Decimal(max_out_tokens) / Decimal("1000000")) * out_rate
        + (Decimal(max_ws_calls) * search_rate)
    ).quantize(Decimal("0.000001"))
    max_inr = (max_usd * fx).quantize(Decimal("0.01"))
    return {
        "pricing_configured": True,
        "estimated_input_tokens": est_in_tokens,
        "max_output_tokens": max_out_tokens,
        "max_web_search_calls": max_ws_calls,
        "estimated_max_usd": max_usd,
        "estimated_max_inr": max_inr,
    }


def get_monthly_spend_summary(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule] = None,
    billing_month: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> dict:
    """Compute actual spend, token consumption, and remaining USD/INR budget for the month."""
    cfg = settings or get_settings()
    month_key = billing_month or current_billing_month()

    agg_row = db.execute(
        select(
            func.coalesce(
                func.sum(func.coalesce(ApiBudgetUsageLog.actual_cost_usd, ApiBudgetUsageLog.estimated_cost_usd, 0)),
                0,
            ),
            func.coalesce(
                func.sum(func.coalesce(ApiBudgetUsageLog.actual_cost_inr, ApiBudgetUsageLog.estimated_cost_inr, 0)),
                0,
            ),
            func.coalesce(func.sum(ApiBudgetUsageLog.total_tokens), 0),
            func.count(ApiBudgetUsageLog.id),
        ).where(ApiBudgetUsageLog.billing_month == month_key)
    ).one()

    auto_spent_inr_raw = db.scalar(
        select(
            func.coalesce(
                func.sum(func.coalesce(ApiBudgetUsageLog.actual_cost_inr, ApiBudgetUsageLog.estimated_cost_inr, 0)),
                0,
            )
        ).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.trigger_category == "automatic",
        )
    )
    manual_spent_inr_raw = db.scalar(
        select(
            func.coalesce(
                func.sum(func.coalesce(ApiBudgetUsageLog.actual_cost_inr, ApiBudgetUsageLog.estimated_cost_inr, 0)),
                0,
            )
        ).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.trigger_category == "manual",
        )
    )
    manual_requests_count = db.scalar(
        select(func.count(ApiBudgetUsageLog.id)).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.trigger_category == "manual",
        )
    ) or 0

    blocked_count = db.scalar(
        select(func.count(ApiBudgetUsageLog.id)).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.request_status == BudgetRequestStatus.BLOCKED_BUDGET.value,
        )
    ) or 0
    succeeded_count = db.scalar(
        select(func.count(ApiBudgetUsageLog.id)).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.request_status == BudgetRequestStatus.SUCCEEDED.value,
        )
    ) or 0
    failed_count = db.scalar(
        select(func.count(ApiBudgetUsageLog.id)).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.request_status == BudgetRequestStatus.FAILED.value,
        )
    ) or 0
    incomplete_count = db.scalar(
        select(func.count(ApiBudgetUsageLog.id)).where(
            ApiBudgetUsageLog.billing_month == month_key,
            ApiBudgetUsageLog.request_status == BudgetRequestStatus.INCOMPLETE.value,
        )
    ) or 0

    spent_usd = Decimal(str(agg_row[0] or 0)).quantize(Decimal("0.000001"))
    raw_inr_sum = Decimal(str(agg_row[1] or 0)).quantize(Decimal("0.01"))
    fx_rate = _effective_fx_rate(schedule, cfg)

    monthly_usd = _effective_usd_budget(schedule, cfg)
    monthly_inr = _effective_inr_budget(schedule, cfg)
    exec_budget_usd = _effective_exec_budget_usd(schedule, cfg)

    spent_inr: Optional[Decimal] = None
    if raw_inr_sum > 0:
        spent_inr = raw_inr_sum
    elif fx_rate is not None:
        spent_inr = (spent_usd * fx_rate).quantize(Decimal("0.01"))

    remaining_usd: Optional[Decimal] = None
    if monthly_usd is not None:
        remaining_usd = max(Decimal("0.000000"), (monthly_usd - spent_usd)).quantize(
            Decimal("0.000001")
        )

    remaining_inr: Optional[Decimal] = None
    if monthly_inr is not None and spent_inr is not None:
        remaining_inr = max(Decimal("0.00"), (monthly_inr - spent_inr)).quantize(Decimal("0.01"))
    elif monthly_inr is not None and spent_usd == 0:
        remaining_inr = monthly_inr.quantize(Decimal("0.01"))

    exhausted = False
    reason: Optional[str] = None
    if monthly_usd is not None and spent_usd >= monthly_usd:
        exhausted = True
        reason = f"Monthly USD spending ceiling exhausted ({spent_usd} >= {monthly_usd} USD)."
    elif monthly_inr is not None and spent_inr is not None and spent_inr >= monthly_inr:
        exhausted = True
        reason = f"Monthly INR spending ceiling exhausted ({spent_inr} >= {monthly_inr} INR)."

    single_exec_cap_inr = effective_single_execution_budget_inr(schedule, cfg)
    auto_monthly_cap_inr = effective_automatic_monthly_budget_inr(schedule, cfg)
    auto_spent_inr = Decimal(str(auto_spent_inr_raw or 0)).quantize(Decimal("0.01"))
    manual_spent_inr = Decimal(str(manual_spent_inr_raw or 0)).quantize(Decimal("0.01"))
    auto_remaining_inr = max(Decimal("0.00"), auto_monthly_cap_inr - auto_spent_inr).quantize(
        Decimal("0.01")
    )

    return {
        "billing_month": month_key,
        "monthly_budget_usd": monthly_usd,
        "monthly_budget_inr": monthly_inr,
        "per_execution_budget_usd": exec_budget_usd,
        "usd_to_inr_rate": fx_rate,
        "spent_usd": spent_usd,
        "spent_inr": spent_inr,
        "remaining_usd": remaining_usd,
        "remaining_inr": remaining_inr,
        "total_tokens_this_month": int(agg_row[2] or 0),
        "tracked_requests_count": int(agg_row[3] or 0),
        "succeeded_requests_count": int(succeeded_count),
        "failed_requests_count": int(failed_count),
        "incomplete_requests_count": int(incomplete_count),
        "blocked_requests_count": int(blocked_count),
        "is_budget_exhausted": exhausted,
        "budget_exhaustion_reason": reason,
        "cap_limitation_note": CAP_LIMITATION_NOTE,
        "single_execution_budget_inr": single_exec_cap_inr,
        "automatic_monthly_budget_inr": auto_monthly_cap_inr,
        "automatic_spent_inr": auto_spent_inr,
        "automatic_remaining_inr": auto_remaining_inr,
        "manual_spent_inr": manual_spent_inr,
        "manual_requests_count": int(manual_requests_count),
        "pricing_configured": _is_pricing_configured(schedule, cfg),
    }


def check_single_request_budget(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule],
    trigger_category: str,
    prompt_chars: int = 8000,
    settings: Optional[Settings] = None,
) -> tuple[bool, Optional[str], dict]:
    """Fail-closed INR preflight for single-request execution (₹50/run; ₹100/mo automatic only)."""
    cfg = settings or get_settings()
    summary = get_monthly_spend_summary(db, schedule=schedule, settings=cfg)
    est = estimate_single_request_max_cost(
        prompt_chars=prompt_chars,
        schedule=schedule,
        settings=cfg,
    )
    exec_cap_inr = min(HARD_BUDGET_INR, summary["single_execution_budget_inr"])
    auto_cap_inr = summary["automatic_monthly_budget_inr"]
    auto_spent_inr = summary["automatic_spent_inr"]
    pricing_val = validate_single_request_pricing_and_fx(schedule, cfg)

    if not est["pricing_configured"] or not pricing_val["valid"]:
        reason = (
            f"Budget verification BLOCKED ({pricing_val['reason']}); "
            f"refusing outbound call because ₹{exec_cap_inr} hard limit cannot be verified."
        )
        return False, reason, {"summary": summary, "estimate": est, "pricing_validation": pricing_val}

    max_inr = est["estimated_max_inr"]
    ok_ceil, ceil_reason, _ = evaluate_inr_budget_ceiling(
        max_inr, schedule=schedule, settings=cfg, effective_cap_inr=exec_cap_inr
    )
    if not ok_ceil:
        return False, ceil_reason, {"summary": summary, "estimate": est, "pricing_validation": pricing_val}

    if trigger_category == "automatic":
        if summary["is_budget_exhausted"]:
            return (
                False,
                summary["budget_exhaustion_reason"] or "Configured monthly budget ceiling exhausted.",
                {"summary": summary, "estimate": est},
            )
        projected = auto_spent_inr + (max_inr or Decimal("0.00"))
        if projected > auto_cap_inr:
            reason = (
                f"Automatic monthly budget (₹{auto_cap_inr}) cannot cover estimated request cost "
                f"(auto spent ₹{auto_spent_inr} + max est ₹{max_inr} > ₹{auto_cap_inr})."
            )
            return False, reason, {"summary": summary, "estimate": est}

        max_usd = est["estimated_max_usd"]
        if (
            max_usd is not None
            and summary["remaining_usd"] is not None
            and max_usd > summary["remaining_usd"]
        ):
            return (
                False,
                f"Estimated max USD cost ({max_usd}) exceeds remaining monthly USD budget ({summary['remaining_usd']}).",
                {"summary": summary, "estimate": est},
            )

    return True, None, {"summary": summary, "estimate": est}


def check_budget_before_execution(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule],
    estimated_cost_usd: Optional[Decimal] = None,
    trigger_category: str = "automatic",
    settings: Optional[Settings] = None,
) -> tuple[bool, Optional[str], dict]:
    """Validate whether a new execution/operation fits inside configured USD & INR ceilings."""
    summary = get_monthly_spend_summary(db, schedule=schedule, settings=settings)
    if trigger_category == "automatic" and summary["is_budget_exhausted"]:
        return False, summary["budget_exhaustion_reason"], summary

    est = Decimal(estimated_cost_usd) if estimated_cost_usd is not None else Decimal("0")
    exec_cap = summary["per_execution_budget_usd"]
    if exec_cap is not None and est > exec_cap:
        return (
            False,
            f"Estimated execution cost ({est} USD) exceeds per-execution limit ({exec_cap} USD).",
            summary,
        )
    if (
        trigger_category == "automatic"
        and summary["remaining_usd"] is not None
        and est > summary["remaining_usd"]
    ):
        return (
            False,
            f"Estimated execution cost ({est} USD) exceeds remaining monthly budget ({summary['remaining_usd']} USD).",
            summary,
        )
    return True, None, summary


def record_budget_usage(
    db: Session,
    *,
    operation_type: str,
    request_status: BudgetRequestStatus,
    execution_id: Optional[int] = None,
    research_run_id: Optional[int] = None,
    provider: str = "openai",
    model_name: Optional[str] = None,
    trigger_category: str = "automatic",
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    reasoning_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    web_search_calls: Optional[int] = None,
    estimated_cost_usd: Optional[Decimal] = None,
    estimated_cost_inr: Optional[Decimal] = None,
    actual_cost_usd: Optional[Decimal] = None,
    actual_cost_inr: Optional[Decimal] = None,
    usd_to_inr_rate: Optional[Decimal] = None,
    cost_source: str = "estimated_from_tokens",
    notes: Optional[str] = None,
) -> ApiBudgetUsageLog:
    """Persist failed, incomplete, blocked, or succeeded usage telemetry in the budget ledger."""
    computed_inr = actual_cost_inr
    if computed_inr is None and actual_cost_usd is not None and usd_to_inr_rate is not None:
        computed_inr = (Decimal(actual_cost_usd) * Decimal(usd_to_inr_rate)).quantize(
            Decimal("0.01")
        )
    computed_est_inr = estimated_cost_inr
    if computed_est_inr is None and estimated_cost_usd is not None and usd_to_inr_rate is not None:
        computed_est_inr = (Decimal(estimated_cost_usd) * Decimal(usd_to_inr_rate)).quantize(
            Decimal("0.01")
        )

    entry = ApiBudgetUsageLog(
        execution_id=execution_id,
        research_run_id=research_run_id,
        operation_type=operation_type,
        provider=provider,
        model_name=model_name,
        request_status=request_status.value,
        billing_month=current_billing_month(),
        trigger_category=trigger_category,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        total_tokens=total_tokens,
        web_search_calls=web_search_calls,
        estimated_cost_usd=estimated_cost_usd,
        estimated_cost_inr=computed_est_inr,
        actual_cost_usd=actual_cost_usd,
        actual_cost_inr=computed_inr,
        cost_source=cost_source,
        notes=notes,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
