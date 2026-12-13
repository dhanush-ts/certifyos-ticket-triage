"""Push triage results into Jira Cloud as issues (the human work queue).

One Jira issue per ticket:
  summary      [T-1001] <subject>
  priority     P0->Highest, P1->High, P2->Medium, P3->Low
  labels       nw-T-1001, category, product_area, action, queue, needs-review
  description  route reason, review flags, model reasoning, and the draft reply (if any)

Re-running is safe: we look for an existing issue with label nw-<ticket_id> first and skip it.
Credentials come from env vars: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY.
"""
import os
import re
import time

import requests

PRIORITY_MAP = {"P0": "Highest", "P1": "High", "P2": "Medium", "P3": "Low"}


def configured():
    return all(os.getenv(k) for k in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"))


def _label(text):
    """Jira labels can't contain spaces."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text))


# ---------------------------------------------------------------- payload (pure, testable offline)
def _para(text, bold_prefix=None):
    content = []
    if bold_prefix:
        content.append({"type": "text", "text": bold_prefix, "marks": [{"type": "strong"}]})
    if text:
        content.append({"type": "text", "text": text})
    return {"type": "paragraph", "content": content or [{"type": "text", "text": "-"}]}


def build_issue(result, project_key, issue_type="Task"):
    """TicketResult -> Jira 'create issue' payload (description in Atlassian Document Format)."""
    r = result
    doc = [
        _para(f"{r.category} | {r.priority} | {r.product_area} | deflectable={r.deflectable} | "
              f"confidence={r.confidence}", "Triage: "),
        _para(f"{r.action}" + (f" -> {r.route_queue}" if r.route_queue else ""), "Action: "),
    ]
    if r.route_reason:
        doc.append(_para(r.route_reason, "Why a human: "))
    if r.review_reasons:
        doc.append(_para("; ".join(r.review_reasons), "Review flags: "))
    if r.flags:
        doc.append(_para(", ".join(r.flags), "Signals: "))
    if r.related_tickets:
        doc.append(_para(", ".join(r.related_tickets), "Possibly the same issue as: "))
    if r.reasoning:
        doc.append(_para(r.reasoning, "Model reasoning: "))
    if r.draft:
        doc.append(_para(None, "Draft reply" + (" (already sent automatically):" if r.action == "auto_reply" else " (needs approval):")))
        doc.append({"type": "codeBlock", "content": [{"type": "text", "text": r.draft}]})
        if r.citations:
            doc.append(_para(", ".join(sorted({c.chunk_id for c in r.citations})), "KB sources: "))
    if r.error:
        doc.append(_para(r.error, "Pipeline error: "))

    labels = [f"nw-{r.ticket_id}", r.category, r.product_area, r.action, r.route_queue,
              "needs-review" if r.needs_human_review else None]
    fields = {
        "project": {"key": project_key},
        "issuetype": {"name": issue_type},
        "summary": f"[{r.ticket_id}] {r.subject}"[:250],
        "description": {"type": "doc", "version": 1, "content": doc},
        "labels": [_label(x) for x in labels if x],
    }
    if r.priority:
        fields["priority"] = {"name": PRIORITY_MAP[r.priority]}
    return {"fields": fields}


# ---------------------------------------------------------------- API client
class JiraClient:
    def __init__(self):
        self.base = os.environ["JIRA_BASE_URL"].rstrip("/")
        self.project = os.environ["JIRA_PROJECT_KEY"]
        self.issue_type = os.getenv("JIRA_ISSUE_TYPE", "Task")
        self.session = requests.Session()
        self.session.auth = (os.environ["JIRA_EMAIL"], os.environ["JIRA_API_TOKEN"])
        self.session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})

    def _request(self, method, path, **kw):
        """Retries 429/5xx with backoff (honors Retry-After)."""
        for attempt in range(4):
            resp = self.session.request(method, self.base + path, timeout=30, **kw)
            if resp.status_code == 429 or resp.status_code >= 500:
                time.sleep(float(resp.headers.get("Retry-After", 2 ** attempt)))
                continue
            return resp
        return resp

    def check(self):
        """Fail fast with a readable message if credentials or project are wrong."""
        me = self._request("GET", "/rest/api/3/myself")
        if me.status_code != 200:
            raise RuntimeError(f"Jira login failed (HTTP {me.status_code}). Check JIRA_EMAIL / JIRA_API_TOKEN.")
        proj = self._request("GET", f"/rest/api/3/project/{self.project}")
        if proj.status_code != 200:
            raise RuntimeError(f"Jira project '{self.project}' not found or no access (HTTP {proj.status_code}).")

    def find_existing(self, ticket_id):
        jql = f'project = "{self.project}" AND labels = "nw-{_label(ticket_id)}"'
        resp = self._request("POST", "/rest/api/3/search/jql", json={"jql": jql, "fields": ["key"], "maxResults": 1})
        if resp.status_code != 200:
            return None
        issues = resp.json().get("issues", [])
        return issues[0]["key"] if issues else None

    def create(self, result):
        payload = build_issue(result, self.project, self.issue_type)
        resp = self._request("POST", "/rest/api/3/issue", json=payload)
        if resp.status_code == 400 and "priority" in resp.text:
            # Some free/team-managed projects hide the priority field: retry without it.
            payload["fields"].pop("priority", None)
            resp = self._request("POST", "/rest/api/3/issue", json=payload)
        if resp.status_code != 201:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()["key"]


def push(results, dry_run=False):
    """Create one issue per result. Returns {ticket_id: issue_key | 'exists:KEY' | 'error: ...'}."""
    if dry_run:
        import json
        for r in results:
            print(json.dumps(build_issue(r, os.getenv("JIRA_PROJECT_KEY", "NW")), ensure_ascii=False)[:400] + " ...")
        return {}
    client = JiraClient()
    client.check()
    out = {}
    for r in results:
        try:
            existing = client.find_existing(r.ticket_id)
            out[r.ticket_id] = f"exists:{existing}" if existing else client.create(r)
        except Exception as e:  # one bad issue shouldn't stop the rest
            out[r.ticket_id] = f"error: {e}"
        print(f"  jira {r.ticket_id} -> {out[r.ticket_id]}")
    return out


if __name__ == "__main__":
    # Push an existing results file without re-running the pipeline:
    #   python -m triage.jira outputs/results.json [--dry-run] [--ids T-1001,T-1015]
    import argparse
    import json
    from pathlib import Path

    from . import config  # noqa: F401  (loads .env)
    from .schemas import TicketResult

    p = argparse.ArgumentParser()
    p.add_argument("results", type=Path)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--ids")
    a = p.parse_args()
    results = [TicketResult.model_validate(r) for r in json.loads(a.results.read_text(encoding="utf-8"))]
    if a.ids:
        results = [r for r in results if r.ticket_id in set(a.ids.split(","))]
    push(results, dry_run=a.dry_run)
