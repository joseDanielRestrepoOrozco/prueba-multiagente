import pytest

from audit_agent.skills import available_skills, load_skill


def test_all_skills_load_with_required_sections() -> None:
    assert available_skills() == (
        "security",
        "quality",
        "testing",
        "validator",
        "chat",
    )

    for name in available_skills():
        text = load_skill(name)
        assert text.startswith("---")
        assert "## Mission" in text
        assert "## Tool policy" in text
        assert "read-only" in text.lower()


def test_unknown_skill_raises() -> None:
    with pytest.raises(ValueError):
        load_skill("unknown")
