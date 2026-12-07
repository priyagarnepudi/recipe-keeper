"""Allowlisted error diagnostics: never persist raw responses, inputs or exception text."""
from pydantic import ValidationError

FIELDS = {
    "title", "servings", "ingredients", "instructions", "warnings",
    "result", "data", "label", "reasoning", "issues", "category", "source_evidence",
    "screenshot_number", "quote", "extraction_field", "extraction_quote",
    "absence_description", "explanation",
}
RULES = {
    "missing": "Required field is missing.",
    "string_type": "Expected text.",
    "string_too_short": "Text is empty or too short.",
    "list_type": "Expected a list.",
    "too_short": "Too few items or characters.",
    "literal_error": "Value is outside the permitted choices.",
    "int_type": "Expected an integer.",
    "int_parsing": "Could not parse an integer.",
    "greater_than_equal": "Value is below the permitted minimum.",
    "json_invalid": "Response is not valid complete JSON.",
    "model_type": "Expected a structured object.",
    "extra_forbidden": "Unexpected field.",
    "value_error": "A schema consistency rule failed.",
}
CUSTOM_RULES = {
    "Supply either an extraction quote or an absence description.",
    "Bad needs evidenced issues; Good must have no issues.",
}
ERROR_TYPES = {"UnexpectedModelBehavior", "ValidationError", "ToolRetryError", "EvidenceValidationError", "OutputTokenLimitExceeded", "IncompleteToolCall", "UsageLimitExceeded", "ModelHTTPError", "ModelAPIError", "APIStatusError", "AuthenticationError", "RateLimitError", "APITimeoutError", "TimeoutError", "ValueError", "RuntimeError"}



class EvidenceValidationError(ValueError):
    """Application-generated details only; no model text is attached."""

    def __init__(self, kind, *, issue_number, field, cited_screenshot=None, screenshot_count=None):
        if field not in FIELDS or not isinstance(issue_number, int) or issue_number < 1:
            raise ValueError("Invalid evidence diagnostic metadata.")
        if kind == "quotation":
            rule = f"Issue {issue_number}: quotation not found in {field}."
        elif kind == "screenshot" and isinstance(cited_screenshot, int) and isinstance(screenshot_count, int):
            rule = f"Issue {issue_number}: cited screenshot {cited_screenshot}, but this run has {screenshot_count} screenshot(s)."
        else:
            raise ValueError("Unknown evidence validation check.")
        self.detail = {"field": f"issues.{issue_number}.{field}", "rule": rule}
        super().__init__(rule)

def safe_details(details):
    rows = []
    for detail in details[:12]:
        if not isinstance(detail, dict):
            continue
        parts = []
        for part in detail.get("loc", ())[:10]:
            if isinstance(part, str) and part in FIELDS:
                parts.append(part)
            elif isinstance(part, int) and 0 <= part <= 1000:
                parts.append(str(part))
            else:
                parts.append("[field]")
        code = detail.get("type")
        rule = RULES.get(code, "Output validation failed.")
        # Only application-authored rule text is retained, never arbitrary ctx/input/msg.
        context_error = str(detail.get("ctx", {}).get("error", ""))
        if code == "value_error" and context_error in CUSTOM_RULES:
            rule = context_error
        rows.append({"field": ".".join(parts) or "whole verdict", "rule": rule})
    return rows


def describe_error(error):
    chain, fields = [], []
    current, seen = error, set()
    for _ in range(8):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        name = type(current).__name__
        chain.append(name if name in ERROR_TYPES else "OtherError")
        if isinstance(current, EvidenceValidationError):
            fields.append(current.detail.copy())
        if isinstance(current, ValidationError):
            fields.extend(safe_details(current.errors(include_input=False, include_url=False, include_context=True)))
        retry = getattr(current, "tool_retry", None)
        content = getattr(retry, "content", None)
        if isinstance(content, list):
            fields.extend(safe_details(content))
        current = current.__cause__ or current.__context__
    # A retry message is used only for classification, not stored or displayed.
    if type(error).__name__ == "UnexpectedModelBehavior" and str(error).startswith("Exceeded maximum output retries"):
        summary = "The judge exhausted its output-validation retries."
    elif isinstance(error, EvidenceValidationError):
        summary = "An extraction quotation or screenshot reference failed evidence validation."
    elif fields:
        summary = "The judge response did not satisfy its output schema."
    elif any(name in chain for name in ("OutputTokenLimitExceeded", "IncompleteToolCall")):
        summary = "The model output was incomplete; inspect output limits before retrying."
    else:
        summary = "The judge request failed. Detailed provider text was intentionally not saved."
    unique = list({(row["field"], row["rule"]): row for row in fields}.values())[:12]
    return {"summary": summary, "error_chain": chain, "validation_details": unique}
