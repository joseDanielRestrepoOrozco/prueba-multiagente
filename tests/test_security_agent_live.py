"""Live smoke test for the security agent.

Skipped by default: it calls the real provider and costs a small amount of
money. Run it explicitly with `RUN_LIVE_LLM=1 uv run pytest
tests/test_security_agent_live.py -q`.
"""

import os
from pathlib import Path

import pytest

from audit_agent.composition import build_security_agent
from audit_agent.domain.entities import AuditRun
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM") != "1",
    reason="set RUN_LIVE_LLM=1 to call the real model",
)


def _fixture(root: Path) -> None:
    (root / "app.py").write_text(
        "import sqlite3\n"
        "from flask import Flask, request\n\n"
        "app = Flask(__name__)\n\n\n"
        '@app.route("/run")\n'
        "def run_code():\n"
        '    expr = request.args.get("expr", "")\n'
        "    return str(eval(expr))\n\n\n"
        '@app.route("/user")\n'
        "def get_user():\n"
        '    username = request.args.get("username", "")\n'
        '    cursor = sqlite3.connect("app.db").cursor()\n'
        "    return cursor.execute(\n"
        '        "SELECT * FROM users WHERE name = \'" + username + "\'"\n'
        "    ).fetchall()\n",
        encoding="utf-8",
    )


def test_live_agent_finds_verified_findings(tmp_path) -> None:
    agent = build_security_agent()
    if agent is None:
        pytest.skip("OPENAI_API_KEY is not configured")

    _fixture(tmp_path)
    run = AuditRun.new("acme/live-demo", "f" * 40, "refs/heads/agent-audit", 3)

    result = agent.review(
        run,
        build_inventory(tmp_path),
        FileTextReader(tmp_path, max_file_bytes=200_000),
    )

    assert result.drafts, result.summary
    assert all(draft.evidence_verified for draft in result.drafts)
    assert result.prompt_tokens > 0
    assert result.cost_usd > 0
    assert all((tmp_path / draft.file_path).is_file() for draft in result.drafts)


def test_live_quality_agent_finds_quality_defect(tmp_path) -> None:
    from audit_agent.composition import build_quality_agent

    agent = build_quality_agent()
    if agent is None:
        pytest.skip("OPENAI_API_KEY is not configured")

    (tmp_path / "config.py").write_text(
        "import json\n\n\n"
        "def load_config(path):\n"
        "    try:\n"
        "        with open(path) as handle:\n"
        "            return json.load(handle)\n"
        "    except Exception:\n"
        "        pass\n",
        encoding="utf-8",
    )
    run = AuditRun.new("acme/live-demo", "1" * 40, "refs/heads/agent-audit", 3)

    result = agent.review(
        run,
        build_inventory(tmp_path),
        FileTextReader(tmp_path, max_file_bytes=200_000),
    )

    assert result.drafts, result.summary
    assert all(draft.evidence_verified for draft in result.drafts)
    assert all(draft.dimension.value == "quality" for draft in result.drafts)
    assert result.prompt_tokens > 0
    assert result.cost_usd > 0


def test_live_testing_agent_finds_missing_coverage(tmp_path) -> None:
    from audit_agent.composition import build_testing_agent

    agent = build_testing_agent()
    if agent is None:
        pytest.skip("OPENAI_API_KEY is not configured")

    (tmp_path / "payments.py").write_text(
        "def refund(order_id, amount):\n"
        "    if amount <= 0:\n"
        "        raise ValueError('invalid amount')\n"
        "    return gateway.refund(order_id, amount)\n",
        encoding="utf-8",
    )
    run = AuditRun.new("acme/live-demo", "2" * 40, "refs/heads/agent-audit", 3)

    result = agent.review(
        run,
        build_inventory(tmp_path),
        FileTextReader(tmp_path, max_file_bytes=200_000),
    )

    assert result.drafts, result.summary
    assert all(draft.evidence_verified for draft in result.drafts)
    assert all(draft.dimension.value == "testing" for draft in result.drafts)
    assert result.prompt_tokens > 0
    assert result.cost_usd > 0
