"""The tool permission matrix: fixed in code, independent of model output (#272).

``GET /activity/tools`` returns this verbatim so the activity screen and the
docs can never drift from what the control plane actually enforces. A row
with ``agent_may_call=False`` names an action that exists for humans only;
it is listed so the screen can show it as "never", not because any dispatch
path knows it. ``requires`` is empty for a deterministic tool the agent may
call on its own and names the control-plane precondition otherwise.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ToolRule:
    agent_may_call: bool
    requires: str


TOOL_MATRIX: dict[str, ToolRule] = {
    # Model-facing structured calls (one per prompt under app/ai/prompts).
    "extract_quote": ToolRule(True, "deterministic post-checks before any row is written"),
    "classify_document": ToolRule(True, ""),
    "extract_contract": ToolRule(True, "deterministic post-checks before any row is written"),
    "classify_reply": ToolRule(True, "reply checks before the counter is linked"),
    "draft_ask": ToolRule(
        True, "policy check and evidence firewall before the draft is shown to anyone"
    ),
    "search_evidence": ToolRule(
        True, "control plane applies do-not-cite exclusions before the model sees evidence"
    ),
    # Deterministic tools the control plane runs around those calls.
    "pdf_parse": ToolRule(True, ""),
    "eml_unwrap": ToolRule(True, ""),
    "line_classify": ToolRule(True, ""),
    "item_match": ToolRule(True, ""),
    "normalize": ToolRule(True, ""),
    "compare": ToolRule(True, ""),
    "calc_savings": ToolRule(True, ""),
    "retrieve_evidence": ToolRule(
        True, "control plane applies do-not-cite exclusions before the model sees evidence"
    ),
    "draft_message": ToolRule(
        True, "policy check and evidence firewall before the draft is shown to anyone"
    ),
    # Actions with side effects outside APRON: humans only, or control plane only.
    "send_supplier_message": ToolRule(
        True,
        "control plane only: approval decided, firewall ok, autonomy level; mailto handoff",
    ),
    "create_po": ToolRule(False, "never: a human creates purchase orders"),
    "change_policy": ToolRule(False, "never: admin only, through the policy screen"),
    "modify_contract": ToolRule(False, "never: critical action, admin only"),
}

# What each job (an ``agent_run.kind``: a prompt under app/ai/prompts, or the
# seed's scan job) may use on its own, by TOOL_MATRIX name (#796). The activity
# screen's "What it could use" reads this, never what a run asked for; every
# other row of the matrix is out of the job's reach.
JOB_TOOLS: dict[str, tuple[str, ...]] = {
    "classify_document": ("eml_unwrap", "pdf_parse", "classify_document"),
    "extract_quote": ("pdf_parse", "extract_quote", "line_classify", "item_match", "normalize"),
    "extract_invoice": ("pdf_parse", "line_classify", "item_match", "normalize"),
    "extract_contract": ("pdf_parse", "extract_contract"),
    "classify_line": ("line_classify",),
    "match_item": ("item_match",),
    "classify_reply": ("eml_unwrap", "classify_reply"),
    "draft_ask": ("retrieve_evidence", "search_evidence", "draft_ask", "draft_message"),
    "rfq_wording": ("draft_message",),
    "scan_opportunities": ("normalize", "compare", "calc_savings"),
    "ping": (),
}


__all__ = ["JOB_TOOLS", "TOOL_MATRIX", "ToolRule"]
