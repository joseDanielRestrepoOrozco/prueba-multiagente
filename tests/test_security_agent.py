import json
from collections.abc import Callable

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from audit_agent.agents.security.agent import AgentLimits, SecurityAgent
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.snapshots import TextReader
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory


class CountingReader:
    def __init__(self, inner: TextReader) -> None:
        self.inner = inner
        self.calls: list[str] = []

    def read_text(self, relative_path: str) -> str | None:
        self.calls.append(relative_path)
        return self.inner.read_text(relative_path)


@pytest.fixture()
def repository(tmp_path) -> CountingReader:
    (tmp_path / "app.py").write_text(
        "import os\n"
        "def run(user_input):\n"
        "    return eval(user_input)\n"
        "value = 1\n",
        encoding="utf-8",
    )
    return CountingReader(FileTextReader(tmp_path, max_file_bytes=200_000))


@pytest.fixture()
def run() -> AuditRun:
    return AuditRun.new("acme/demo", "a" * 40, "refs/heads/agent-audit", 3)


def _final(payload: dict) -> ModelResponse:
    return ModelResponse(
        parts=[TextPart(json.dumps(payload))],
        usage=RequestUsage(input_tokens=100, output_tokens=20),
    )


def _review(summary: str, findings: list[dict] | None = None) -> ModelResponse:
    return _final({"summary": summary, "findings": findings or []})


def _tool_read(path: str) -> ModelResponse:
    return ModelResponse(
        parts=[ToolCallPart("read_file", {"path": path, "start_line": 1, "end_line": 4})],
        usage=RequestUsage(input_tokens=80, output_tokens=10),
    )


def _finding(**overrides) -> dict:
    finding = {
        "severity": "high",
        "rule_id": "eval-use",
        "title": "Untrusted input reaches eval",
        "file_path": "app.py",
        "line_start": 3,
        "line_end": 3,
        "evidence": "return eval(user_input)",
        "root_cause": "Dynamic evaluation of untrusted input",
        "impact": "Remote code execution",
        "remediation": "Parse the input instead of evaluating it",
        "confidence": 0.92,
    }
    finding.update(overrides)
    return finding


def _model(turns: list[Callable[[], ModelResponse]]) -> FunctionModel:
    calls = {"index": 0}

    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        index = min(calls["index"], len(turns) - 1)
        calls["index"] += 1
        return turns[index]()

    return FunctionModel(respond)


def _limits(**overrides) -> AgentLimits:
    data = {"request_limit": 8, "tool_calls_limit": 8}
    data.update(overrides)
    return AgentLimits(**data)


def _agent(
    turns: list[Callable[[], ModelResponse]],
    *,
    limits: AgentLimits | None = None,
    **overrides,
) -> SecurityAgent:
    return SecurityAgent(model=_model(turns), limits=limits or _limits(), **overrides)


def test_agent_runs_tool_and_returns_validated_findings(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _tool_read("app.py"), lambda: _review("1 issue", [_finding()])])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert "app.py" in repository.calls
    assert result.reported == 1
    assert result.rejected == 0
    assert result.corrections == 0
    assert [draft.file_path for draft in result.drafts] == ["app.py"]
    assert result.drafts[0].evidence_verified is True
    assert result.prompt_tokens == 180
    assert result.completion_tokens == 30
    assert result.summary == "1 issue"


def test_agent_corrects_rejected_evidence_once(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent(
        [
            lambda: _review("draft", [_finding(file_path="missing.py")]),
            lambda: _review("fixed", [_finding()]),
        ]
    )

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.corrections == 1
    assert result.reported == 1
    assert result.rejected == 0
    assert result.drafts[0].file_path == "app.py"


def test_agent_drops_findings_that_stay_invalid(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    invalid = [_finding(evidence="invented code")]
    agent = _agent([lambda: _review("draft", invalid), lambda: _review("still", invalid)])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.corrections == 1
    assert result.reported == 1
    assert result.rejected == 1
    assert result.drafts == []


def test_agent_accepts_empty_review(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    agent = _agent([lambda: _review("No issues")])

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.drafts == []
    assert result.reported == 0
    assert result.rejected == 0
    assert result.summary == "No issues"


def test_agent_caps_findings_by_severity(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    findings = [
        _finding(
            severity="medium",
            title="Medium issue",
            line_start=4,
            line_end=4,
            evidence="value = 1",
        ),
        _finding(severity="critical", title="Critical issue"),
    ]
    agent = _agent([lambda: _review("two", findings)], max_findings=1)

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert result.reported == 2
    assert result.rejected == 1
    assert [draft.severity.value for draft in result.drafts] == ["critical"]


def test_agent_rejects_findings_outside_the_inventory(
    repository: CountingReader,
    run: AuditRun,
    tmp_path,
) -> None:
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "vendor.js").write_text(
        "eval(vendor_payload)\n", encoding="utf-8"
    )
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "bundle.js").write_text("eval(bundled_payload)\n", encoding="utf-8")
    findings = [
        _finding(),
        _finding(
            file_path="node_modules/vendor.js",
            line_start=1,
            line_end=1,
            evidence="eval(vendor_payload)",
        ),
        _finding(
            file_path="dist/bundle.js",
            line_start=1,
            line_end=1,
            evidence="eval(bundled_payload)",
        ),
    ]
    agent = _agent([lambda: _review("three", findings)], limits=_limits(correction_rounds=0))

    result = agent.review(run, build_inventory(tmp_path), repository)

    assert [draft.file_path for draft in result.drafts] == ["app.py"]
    assert result.reported == 3
    assert result.rejected == 2
