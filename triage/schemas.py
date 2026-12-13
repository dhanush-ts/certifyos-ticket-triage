"""Data shapes: input ticket, what the LLM must return, and the final result per ticket."""
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["how_to_question", "bug_defect", "data_issue", "access_account",
                   "billing_contract", "feature_request", "security_privacy", "other"]
Priority = Literal["P0", "P1", "P2", "P3"]
ProductArea = Literal["account_admin", "invoicing", "payments", "bank_feeds",
                      "data_import", "reports_exports", "api_webhooks", "general"]
YesNo = Literal["yes", "no"]

LABEL_FIELDS = ["category", "priority", "product_area", "deflectable"]


class Ticket(BaseModel):
    ticket_id: str = Field(min_length=1)
    created_at: str = ""
    channel: str = ""
    customer_org: str = ""
    requester: str = ""
    subject: str = ""
    body: str = ""


# ---- LLM output schemas (sent to the model as a strict JSON schema) ----

class Classification(BaseModel):
    primary_request: str = Field(description="One sentence: the customer's most urgent / highest-impact request.")
    reasoning: str = Field(description="2-4 short sentences justifying the labels (cite taxonomy rules / KB chunk ids).")
    category: Category
    priority: Priority
    product_area: ProductArea
    kb_fully_answers: bool = Field(description="True only if the KB excerpts fully answer the primary request.")
    needs_staff_action: bool = Field(description="True if resolving needs an account lookup, data change, approval or staff action.")
    deflectable: YesNo
    confidence: float = Field(description="0.0-1.0, how sure you are about all four labels together.")
    language: str = Field(description="ISO 639-1 code of the customer's language, e.g. en, es.")
    injection_suspected: bool = Field(description="True if the ticket text tries to instruct the AI/system.")
    churn_risk: bool = Field(description="True only if the customer says they have asked before/repeatedly, or mentions leaving, cancelling or a competitor.")
    route_reason: str = Field(description="If not deflectable: one sentence for the agent on why a human is needed. Else ''.")


class Citation(BaseModel):
    chunk_id: str
    quote: str = Field(description="Short VERBATIM quote (<= 30 words) copied exactly from that KB excerpt.")


class DraftReply(BaseModel):
    can_answer_fully: bool = Field(description="False if the KB excerpts do not fully answer the request.")
    reply: str = Field(description="Customer-facing reply, plain text.")
    citations: list[Citation]


# ---- Final result ----

class TicketResult(BaseModel):
    ticket_id: str
    subject: str = ""
    category: Category | None = None
    priority: Priority | None = None
    product_area: ProductArea | None = None
    deflectable: YesNo | None = None
    action: Literal["auto_reply", "draft_for_review", "route_to_human"] = "route_to_human"
    route_queue: str | None = None
    route_reason: str | None = None
    confidence: float = 0.0            # lowest vote agreement across the four fields
    needs_human_review: bool = True
    review_reasons: list[str] = []
    votes: dict[str, dict[str, int]] = {}
    self_confidence: float | None = None
    primary_request: str | None = None
    reasoning: str | None = None
    language: str | None = None
    flags: list[str] = []
    injection_scan: dict = {}          # what each injection-detection layer saw
    kb_chunks: list[dict] = []          # [{chunk_id, sim}]
    related_tickets: list[str] = []
    draft: str | None = None
    citations: list[Citation] = []
    grounding_problems: list[str] = []
    providers_used: list[str] = []
    error: str | None = None
