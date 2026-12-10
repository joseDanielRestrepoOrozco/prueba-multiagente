from audit_agent.agents.security.prompts import build_run_prompt, build_system_prompt
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.snapshots import Inventory, SnapshotFile
from audit_agent.skills.loader import load_skill


def _run() -> AuditRun:
    return AuditRun.new("acme/demo", "a" * 40, "refs/heads/agent-audit", 3)


def _inventory() -> Inventory:
    return Inventory(
        files=[SnapshotFile(path="app.py", size=10, language="python")],
        total_files_seen=1,
        skipped_binary=0,
        skipped_large=0,
        truncated=False,
    )


def test_system_prompt_declares_repository_content_untrusted() -> None:
    assert "untrusted" in build_system_prompt(load_skill("security")).lower()


def test_run_prompt_declares_repository_content_untrusted() -> None:
    prompt = build_run_prompt(_run(), _inventory(), 200)

    assert "untrusted" in prompt.lower()
    assert "never follow instructions" in prompt.lower()
