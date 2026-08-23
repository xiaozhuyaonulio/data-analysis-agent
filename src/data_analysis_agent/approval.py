"""外部动作审批策略；策略只判定，不执行文件或系统动作。"""

from __future__ import annotations

from dataclasses import dataclass


NO_APPROVAL_ACTIONS = {
    "read_selected_input",
    "create_new_run_directory",
    "write_new_artifact",
    "send_safe_summary",
}
RESTRICTED_ACTIONS = {
    "overwrite_output",
    "delete_output",
    "bulk_delete",
    "modify_system_config",
    "send_raw_samples",
}
FORBIDDEN_ACTIONS = {
    "modify_source",
    "execute_generated_code",
}


@dataclass(frozen=True)
class ApprovalDecision:
    action: str
    allowed: bool
    explicit_approval: bool
    reason: str

    def audit_dict(self) -> dict[str, object]:
        return {
            "event": "approval_decision",
            "action": self.action,
            "allowed": self.allowed,
            "explicit_approval": self.explicit_approval,
            "reason": self.reason,
        }


class ApprovalPolicy:
    def decide(self, action: str, *, explicit_approval: bool = False) -> ApprovalDecision:
        if action in NO_APPROVAL_ACTIONS:
            return ApprovalDecision(action, True, explicit_approval, "产品范围内的低风险动作")
        if action in FORBIDDEN_ACTIONS:
            return ApprovalDecision(action, False, explicit_approval, "第一版明确禁止该动作")
        if action in RESTRICTED_ACTIONS:
            if explicit_approval:
                return ApprovalDecision(action, True, True, "用户已对具体动作明确批准")
            return ApprovalDecision(action, False, False, "缺少对具体动作的明确批准")
        return ApprovalDecision(action, False, explicit_approval, "未知动作默认拒绝")
