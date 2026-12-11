"""Conversational agent over stored audit data (read-only tools)."""

from pydantic_ai import Agent
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RunUsage

from audit_agent.agents.chat.prompts import SYSTEM_PROMPT
from audit_agent.agents.chat.tools import (
    ChatContext,
    get_finding,
    get_run,
    latest_run_for_repo,
    list_recent_runs,
    list_run_events,
    list_run_findings,
)
from audit_agent.agents.review import TOOL_TIMEOUT_SECONDS, AgentLimits
from audit_agent.domain.chat import ChatReply


class ChatAgent:
    """Answer developer questions about audit runs and findings."""

    def __init__(
        self,
        *,
        model: Model | str,
        limits: AgentLimits | None = None,
        model_settings: ModelSettings | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self.limits = limits or AgentLimits(
            request_limit=6,
            tool_calls_limit=10,
            output_tokens_limit=2_000,
            run_timeout_seconds=90.0,
            correction_rounds=0,
        )
        self._agent: Agent[ChatContext, str] = Agent(
            model,
            deps_type=ChatContext,
            system_prompt=system_prompt or SYSTEM_PROMPT,
            model_settings=model_settings,
            retries={"tools": 1},
            tool_timeout=TOOL_TIMEOUT_SECONDS,
        )
        for tool in (
            list_recent_runs,
            get_run,
            latest_run_for_repo,
            list_run_findings,
            get_finding,
            list_run_events,
        ):
            self._agent.tool(tool)

    def answer(self, prompt: str, deps: ChatContext) -> ChatReply:
        usage = RunUsage()
        result = self._agent.run_sync(
            prompt,
            deps=deps,
            usage_limits=self.limits.usage_limits(),
            timeout=self.limits.run_timeout_seconds,
        )
        usage.incr(result.usage)
        return ChatReply(
            text=result.output.strip(),
            prompt_tokens=usage.input_tokens,
            completion_tokens=usage.output_tokens,
            cost_usd=float(usage.cost) if usage.cost is not None else 0.0,
        )
