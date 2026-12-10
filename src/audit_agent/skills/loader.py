from importlib.resources import files

SKILL_NAMES = ("security", "quality", "testing", "validator", "chat")


def available_skills() -> tuple[str, ...]:
    return SKILL_NAMES


def load_skill(name: str) -> str:
    if name not in SKILL_NAMES:
        raise ValueError(f"Unknown skill: {name}")

    resource = files("audit_agent.skills").joinpath(name, "SKILL.md")
    return resource.read_text(encoding="utf-8")
