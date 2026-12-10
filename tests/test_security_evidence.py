from audit_agent.agents.security.evidence import EvidenceValidator
from audit_agent.agents.security.schema import AgentFinding, SecurityReview
from audit_agent.infrastructure.inventory import FileTextReader


def _reader(tmp_path) -> FileTextReader:
    (tmp_path / "app.py").write_text(
        "import os\n"
        "def run(user_input):\n"
        "    return eval(user_input)\n"
        "other = 1\n"
        "value = 2\n"
        "value = 3\n"
        "value = 4\n"
        "value = 5\n"
        "value = 6\n"
        "value = 7\n"
        "value = 8\n",
        encoding="utf-8",
    )
    return FileTextReader(tmp_path, max_file_bytes=200_000)


def _review(**overrides) -> SecurityReview:
    finding = AgentFinding(
        severity="high",
        rule_id="eval-use",
        title="User input reaches eval",
        file_path="app.py",
        line_start=3,
        line_end=3,
        evidence="return eval(user_input)",
        root_cause="Dynamic evaluation of untrusted input",
        impact="Remote code execution",
        remediation="Use a parser instead of eval",
        confidence=0.9,
    )
    for key, value in overrides.items():
        setattr(finding, key, value)
    return SecurityReview(summary="One issue", findings=[finding])


def test_valid_finding_has_no_issues(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    assert validator.validate(_review()) == []


def test_missing_file_is_rejected(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(file_path="missing.py"))

    assert len(issues) == 1
    assert "does not exist" in issues[0].reason


def test_traversal_path_is_rejected(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(file_path="../secrets.txt"))

    assert len(issues) == 1
    assert "repository-relative" in issues[0].reason


def test_line_out_of_bounds_is_rejected(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(line_start=99, line_end=99))

    assert len(issues) == 1
    assert "outside" in issues[0].reason


def test_evidence_that_does_not_match_is_rejected(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(evidence="return os.system(cmd)"))

    assert len(issues) == 1
    assert "does not match" in issues[0].reason
    assert "3:     return eval(user_input)" in (issues[0].cited_lines or "")


def test_evidence_outside_cited_lines_is_rejected(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(evidence="value = 8", line_start=3, line_end=3))

    assert len(issues) == 1
    assert "does not match" in issues[0].reason


def test_numbered_evidence_is_accepted(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(evidence="3:     return eval(user_input)"))

    assert issues == []


def test_small_line_offset_is_tolerated(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))

    issues = validator.validate(_review(line_start=2, line_end=2))

    assert issues == []


def test_issue_index_matches_finding_position(tmp_path) -> None:
    validator = EvidenceValidator(_reader(tmp_path))
    review = _review()
    review.findings.append(review.findings[0].model_copy(update={"file_path": "missing.py"}))

    issues = validator.validate(review)

    assert [issue.index for issue in issues] == [1]


def test_path_outside_inventory_is_rejected_even_if_it_exists(tmp_path) -> None:
    reader = _reader(tmp_path)
    (tmp_path / "vendor.js").write_text("eval(vendor)\n", encoding="utf-8")
    validator = EvidenceValidator(reader, allowed_paths={"app.py"})

    issues = validator.validate(
        _review(
            file_path="vendor.js",
            line_start=1,
            line_end=1,
            evidence="eval(vendor)",
        )
    )

    assert len(issues) == 1
    assert "not in the repository inventory" in issues[0].reason
