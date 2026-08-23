"""稳定错误类别及默认中文用户说明。"""

from __future__ import annotations

from typing import Any


class AgentError(Exception):
    """产品可识别的基础错误，不在消息中携带秘密值。"""

    code = "agent_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class PathViolation(AgentError):
    code = "path_violation"


class UnsupportedInput(AgentError):
    code = "unsupported_input"


class InputChanged(AgentError):
    code = "input_changed"


class RunDirectoryError(AgentError):
    code = "run_directory_error"


class ConfigurationError(AgentError):
    code = "configuration_error"


class PayloadPolicyError(AgentError):
    code = "payload_policy_error"


class LLMServiceError(AgentError):
    code = "llm_service_error"


class PlanValidationError(AgentError):
    code = "plan_validation_error"


class ClarificationRequired(AgentError):
    code = "clarification_required"


class ExecutionError(AgentError):
    code = "execution_error"


class UserCancelled(AgentError):
    code = "user_cancelled"
