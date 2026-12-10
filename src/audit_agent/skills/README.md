# Agent skill packs

These are the product's per-agent instructions. They are not the coding-agent
skills in `.agents/skills/`. The installed third-party skills are reference
material for the development workflow; they are not loaded verbatim into the
audit agents because they assume write access, git, shell commands, and
Markdown output.

## Mapping

| Product agent | Skill pack | Adapted from |
|---|---|---|
| SecurityAgent | `security/SKILL.md` | `security-reviewer`, `audit-context-building`, OWASP ASVS/Top 10, CWE Top 25 |
| QualityAgent | `quality/SKILL.md` | `code-review-excellence`, `code-review-expert` |
| TestingAgent | `testing/SKILL.md` | `test-driven-development`, `systematic-debugging` |
| ValidatorAgent | `validator/SKILL.md` | `requesting-code-review`, `receiving-code-review` |
| ChatAgent | `chat/SKILL.md` | code-review feedback principles, remediation guidance |

## Design rules

- The orchestrator loads only the skill for the agent that is running.
- Skills are read-only and output the same finding schema.
- Evidence must cite file/line and be validated against the snapshot.
- Secrets are redacted before storage.
- Long references stay in this README or local files; the skill body stays
  small enough to fit in the agent context.

## Security notes

The installed `systematic-debugging` skill includes a shell script flagged for
command injection, and `receiving-code-review` has a medium Snyk risk. We only
use their methodology; no scripts or executable content are copied into the
product skill packs.

## Sources

- https://github.com/jeffallan/claude-skills (security-reviewer, MIT)
- https://github.com/trailofbits/skills (audit-context-building)
- https://github.com/wshobson/agents (code-review-excellence)
- https://github.com/sanyuan0704/code-review-expert (code-review-expert)
- https://github.com/obra/superpowers (test-driven-development,
  systematic-debugging, requesting-code-review, receiving-code-review)
