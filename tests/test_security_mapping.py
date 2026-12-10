from audit_agent.agents.security.mapping import normalize_rule_id, review_to_drafts
from audit_agent.agents.security.schema import AgentFinding, SecurityReview
from audit_agent.domain.enums import Dimension, Severity


def _finding(**overrides) -> AgentFinding:
    data = {
        "severity": "critical",
        "rule_id": "  Eval Use  ",
        "title": "Untrusted input reaches eval",
        "file_path": "src/app.py",
        "line_start": 10,
        "evidence": "return eval(user_input)",
        "root_cause": "Direct eval call",
        "impact": "Remote code execution",
        "remediation": "Remove eval",
        "confidence": 0.95,
    }
    data.update(overrides)
    return AgentFinding(**data)


def test_normalize_rule_id_creates_a_stable_slug() -> None:
    assert normalize_rule_id("  Eval Use!! ") == "eval-use"
    assert normalize_rule_id("") is None
    assert normalize_rule_id(None) is None


def test_review_maps_to_security_drafts() -> None:
    review = SecurityReview(summary="One issue", findings=[_finding()])

    drafts = review_to_drafts(review)

    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.dimension is Dimension.security
    assert draft.severity is Severity.critical
    assert draft.rule_id == "eval-use"
    assert draft.line_end == 10
    assert draft.evidence_verified is True
    assert draft.confidence == 0.95
