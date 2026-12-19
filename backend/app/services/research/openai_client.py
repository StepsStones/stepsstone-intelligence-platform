"""OpenAI Responses API client wrapper using responses.create() with usage & truncation handling."""

import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional, Type, TypeVar

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    RateLimitError,
)
from openai.lib._parsing._responses import type_to_text_format_param
from pydantic import BaseModel, ValidationError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class OpenAIResearchError(Exception):
    """Domain exception raised when OpenAI Responses API calls or validation fail."""

    def __init__(
        self,
        message: str,
        status_code: int = 502,
        *,
        error_category: str = "openai_research_error",
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        response_status: Optional[str] = None,
        incomplete_reason: Optional[str] = None,
        response_id: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_tokens: Optional[int] = None,
        web_search_calls: Optional[int] = None,
        reported_cost_usd: Optional[Decimal] = None,
        raw_text: Optional[str] = None,
        citations: Optional[list["CitedSource"]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_category = error_category
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = total_tokens
        self.response_status = response_status
        self.incomplete_reason = incomplete_reason
        self.response_id = response_id
        self.model = model
        self.reasoning_tokens = reasoning_tokens
        self.web_search_calls = web_search_calls
        self.reported_cost_usd = reported_cost_usd
        self.raw_text = raw_text
        self.citations = citations or []


@dataclass
class CitedSource:
    """URL citation captured from OpenAI web_search annotations."""

    url: str
    title: Optional[str] = None


@dataclass
class StructuredWebResponse:
    """Container for parsed structured output, citations, status, and token usage."""

    parsed: Any
    citations: list[CitedSource] = field(default_factory=list)
    raw_text: str = ""
    response_id: Optional[str] = None
    model: Optional[str] = None
    response_status: Optional[str] = None
    incomplete_reason: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    web_search_calls: Optional[int] = None
    reported_cost_usd: Optional[Decimal] = None


def extract_url_citations(response: Any) -> list[CitedSource]:
    """Extract unique URL citations from a Responses API response object."""
    seen: set[str] = set()
    citations: list[CitedSource] = []

    output_items = getattr(response, "output", None) or []
    for item in output_items:
        content_list = getattr(item, "content", None) or []
        for content in content_list:
            annotations = getattr(content, "annotations", None) or []
            for ann in annotations:
                url = getattr(ann, "url", None)
                if not url and isinstance(ann, dict):
                    url = ann.get("url")
                if url and url not in seen:
                    title = getattr(ann, "title", None)
                    if not title and isinstance(ann, dict):
                        title = ann.get("title")
                    seen.add(url)
                    citations.append(CitedSource(url=url, title=title))
    return citations


def _extract_raw_text(response: Any) -> str:
    """Extract output text from response.output_text or fallback message content blocks."""
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    chunks: list[str] = []
    for item in getattr(response, "output", None) or []:
        for content in getattr(item, "content", None) or []:
            text_val = getattr(content, "text", None)
            if isinstance(text_val, str) and text_val:
                chunks.append(text_val)
            elif isinstance(content, dict) and isinstance(content.get("text"), str):
                chunks.append(content["text"])
    return "".join(chunks)


def _extract_incomplete_reason(response: Any) -> Optional[str]:
    details = getattr(response, "incomplete_details", None)
    if details is None:
        return None
    if isinstance(details, dict):
        return details.get("reason")
    return getattr(details, "reason", None)


def _extract_reasoning_tokens(usage: Any) -> Optional[int]:
    if usage is None:
        return None
    direct = getattr(usage, "reasoning_tokens", None)
    if direct is not None:
        return int(direct)
    details = getattr(usage, "output_tokens_details", None)
    if isinstance(details, dict):
        val = details.get("reasoning_tokens")
        return int(val) if val is not None else None
    val = getattr(details, "reasoning_tokens", None) if details is not None else None
    return int(val) if val is not None else None


def _extract_web_search_calls(response: Any) -> Optional[int]:
    output_items = getattr(response, "output", None)
    if output_items is None:
        return None
    count = 0
    for item in output_items:
        item_type = getattr(item, "type", None)
        if not item_type and isinstance(item, dict):
            item_type = item.get("type")
        if item_type in ("web_search_call", "web_search"):
            count += 1
    return count


def _extract_reported_cost_usd(response: Any, usage: Any) -> Optional[Decimal]:
    for container in (usage, response):
        if container is None:
            continue
        raw_cost = getattr(container, "cost", None)
        if raw_cost is None and isinstance(container, dict):
            raw_cost = container.get("cost")
        if raw_cost is None:
            continue
        if isinstance(raw_cost, dict):
            raw_cost = raw_cost.get("total_usd") or raw_cost.get("usd")
        elif hasattr(raw_cost, "total_usd"):
            raw_cost = getattr(raw_cost, "total_usd")
        if raw_cost is not None:
            try:
                return Decimal(str(raw_cost)).quantize(Decimal("0.000001"))
            except Exception:
                continue
    return None


class OpenAIResponsesClient:
    """Reusable client around OpenAI Responses API (`responses.create`) with strict schema validation."""

    def __init__(self, settings: Optional[Settings] = None, client: Optional[OpenAI] = None):
        self.settings = settings or get_settings()
        if client is not None:
            self._client = client
        else:
            if not self.settings.openai_configured:
                raise OpenAIResearchError(
                    "OPENAI_API_KEY is not configured. Set it in .env.",
                    status_code=503,
                    error_category="configuration_error",
                )
            self._client = OpenAI(
                api_key=self.settings.openai_api_key,
                timeout=float(self.settings.openai_timeout_seconds),
                max_retries=0,  # Managed explicitly via tenacity when openai_max_retries > 0
            )

    def _web_search_tool(self, *, search_context_size: str = "high") -> dict[str, Any]:
        ctx_size = search_context_size if search_context_size in ("low", "medium", "high") else "high"
        return {
            "type": "web_search",
            "search_context_size": ctx_size,
            "user_location": {
                "type": "approximate",
                "country": "IN",
                "region": "Tamil Nadu",
                "city": "Chennai",
            },
        }

    def run_structured_web_search(
        self,
        *,
        instructions: str,
        user_prompt: str,
        response_schema: Type[T],
        enable_web_search: bool = True,
        max_output_tokens: Optional[int] = None,
        max_tool_calls: Optional[int] = None,
        search_context_size: str = "high",
        reasoning_effort: Optional[str] = None,
        allow_retries: bool = True,
    ) -> StructuredWebResponse:
        """Call OpenAI `responses.create`, capture usage/status, detect truncation, and validate JSON."""
        tools = [self._web_search_tool(search_context_size=search_context_size)] if enable_web_search else []
        text_format = type_to_text_format_param(response_schema)
        attempts = max(1, self.settings.openai_max_retries) if allow_retries else 1

        @retry(
            reraise=True,
            stop=stop_after_attempt(attempts),
            wait=wait_exponential(multiplier=1.5, min=2, max=20),
            retry=retry_if_exception_type(
                (RateLimitError, APITimeoutError, APIConnectionError)
            ),
        )
        def _invoke():
            kwargs: dict[str, Any] = {
                "model": self.settings.openai_model,
                "instructions": instructions,
                "input": user_prompt,
                "text": {"format": text_format},
            }
            if tools:
                kwargs["tools"] = tools
                if max_tool_calls is not None:
                    kwargs["max_tool_calls"] = max_tool_calls
            if max_output_tokens is not None:
                kwargs["max_output_tokens"] = max_output_tokens
            if reasoning_effort in ("low", "medium", "high", "minimal"):
                kwargs["reasoning"] = {"effort": reasoning_effort}
            return self._client.responses.create(**kwargs)

        try:
            response = _invoke()
        except AuthenticationError as exc:
            logger.error("OpenAI authentication failed.")
            raise OpenAIResearchError(
                "OpenAI authentication failed. Check OPENAI_API_KEY in .env.",
                status_code=401,
                error_category="authentication_error",
            ) from exc
        except (BadRequestError, NotFoundError) as exc:
            logger.error("OpenAI request rejected: %s", exc)
            raise OpenAIResearchError(
                f"OpenAI rejected request for model '{self.settings.openai_model}': {exc}",
                status_code=400,
                error_category="bad_request",
            ) from exc
        except RateLimitError as exc:
            logger.warning("OpenAI rate limit exhausted: %s", exc)
            raise OpenAIResearchError(
                "OpenAI rate limit exceeded. Please retry later.",
                status_code=429,
                error_category="rate_limit",
            ) from exc
        except (APITimeoutError, APIConnectionError) as exc:
            logger.warning("OpenAI network/timeout failure: %s", exc)
            raise OpenAIResearchError(
                f"OpenAI connection or timeout error during web research: {exc}",
                status_code=504,
                error_category="timeout",
            ) from exc
        except APIError as exc:
            logger.exception("OpenAI API error: %s", exc)
            raise OpenAIResearchError(
                f"OpenAI API error: {exc}",
                status_code=502,
                error_category="upstream_api_error",
            ) from exc

        # 1. Capture usage, reasoning tokens, web_search calls, status, incomplete_details, and citations BEFORE schema parsing
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "input_tokens", None) if usage is not None else None
        output_tokens = getattr(usage, "output_tokens", None) if usage is not None else None
        reasoning_tokens = _extract_reasoning_tokens(usage)
        total_tokens = getattr(usage, "total_tokens", None) if usage is not None else None
        if total_tokens is None and (input_tokens is not None or output_tokens is not None):
            total_tokens = int(input_tokens or 0) + int(output_tokens or 0)
        web_search_calls = _extract_web_search_calls(response)
        reported_cost_usd = _extract_reported_cost_usd(response, usage)

        resp_id = getattr(response, "id", None)
        model_used = getattr(response, "model", None) or self.settings.openai_model
        resp_status = getattr(response, "status", None)
        incomplete_reason = _extract_incomplete_reason(response)
        raw_text = _extract_raw_text(response)
        citations = extract_url_citations(response)

        if usage is not None:
            logger.info(
                "OpenAI response usage (id=%s, model=%s, status=%s, input=%s, output=%s, reasoning=%s, total=%s, web_search=%s, incomplete=%s)",
                resp_id,
                model_used,
                resp_status,
                input_tokens,
                output_tokens,
                reasoning_tokens,
                total_tokens,
                web_search_calls,
                incomplete_reason,
            )

        # 2. Reject incomplete or truncated responses explicitly before returning or persisting
        if resp_status == "incomplete" or incomplete_reason:
            err_cat = (
                "response_truncated"
                if incomplete_reason == "max_output_tokens"
                else "response_incomplete"
            )
            detail = (
                f"OpenAI response was incomplete (status={resp_status}, reason={incomplete_reason or 'unknown'}, "
                f"output_tokens={output_tokens}). Partial output rejected."
            )
            logger.warning("%s", detail)
            raise OpenAIResearchError(
                detail,
                status_code=502,
                error_category=err_cat,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                total_tokens=total_tokens,
                web_search_calls=web_search_calls,
                reported_cost_usd=reported_cost_usd,
                response_status=resp_status,
                incomplete_reason=incomplete_reason,
                response_id=resp_id,
                model=model_used,
                raw_text=raw_text,
                citations=citations,
            )

        if resp_status in ("failed", "cancelled"):
            detail = f"OpenAI response terminated with status='{resp_status}'."
            raise OpenAIResearchError(
                detail,
                status_code=502,
                error_category=f"response_{resp_status}",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                total_tokens=total_tokens,
                web_search_calls=web_search_calls,
                reported_cost_usd=reported_cost_usd,
                response_status=resp_status,
                incomplete_reason=incomplete_reason,
                response_id=resp_id,
                model=model_used,
                raw_text=raw_text,
                citations=citations,
            )

        # 3. Validate JSON against Pydantic schema (or accept pre-parsed test object if present without raw JSON)
        parsed_obj: Any = None
        if raw_text and raw_text.strip():
            try:
                parsed_obj = response_schema.model_validate_json(raw_text)
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                err_text = str(exc)
                is_truncated = "eof while parsing" in err_text.lower() or (
                    not raw_text.rstrip().endswith("}")
                )
                err_cat = "truncated_json" if is_truncated else "invalid_structured_json"
                excerpt = raw_text[-160:] if len(raw_text) > 160 else raw_text
                logger.warning(
                    "OpenAI structured validation failed (category=%s, resp_id=%s, tokens=%s, tail=%r): %s",
                    err_cat,
                    resp_id,
                    total_tokens,
                    excerpt,
                    err_text[:400],
                )
                raise OpenAIResearchError(
                    f"Structured output validation failed ({err_cat}): {err_text[:400]}",
                    status_code=502,
                    error_category=err_cat,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    total_tokens=total_tokens,
                    web_search_calls=web_search_calls,
                    reported_cost_usd=reported_cost_usd,
                    response_status=resp_status,
                    incomplete_reason=incomplete_reason,
                    response_id=resp_id,
                    model=model_used,
                    raw_text=raw_text,
                    citations=citations,
                ) from exc
        else:
            fallback_parsed = getattr(response, "output_parsed", None)
            if fallback_parsed is not None:
                parsed_obj = (
                    fallback_parsed
                    if isinstance(fallback_parsed, response_schema)
                    else response_schema.model_validate(fallback_parsed)
                )

        if parsed_obj is None:
            raise OpenAIResearchError(
                "OpenAI response did not return structured JSON matching the expected schema.",
                status_code=502,
                error_category="empty_structured_output",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                total_tokens=total_tokens,
                web_search_calls=web_search_calls,
                reported_cost_usd=reported_cost_usd,
                response_status=resp_status,
                incomplete_reason=incomplete_reason,
                response_id=resp_id,
                model=model_used,
                raw_text=raw_text,
                citations=citations,
            )

        return StructuredWebResponse(
            parsed=parsed_obj,
            citations=citations,
            raw_text=raw_text,
            response_id=resp_id,
            model=model_used,
            response_status=resp_status,
            incomplete_reason=incomplete_reason,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            total_tokens=total_tokens,
            web_search_calls=web_search_calls,
            reported_cost_usd=reported_cost_usd,
        )
