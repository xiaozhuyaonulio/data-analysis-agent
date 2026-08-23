"""由确定性证据生成本地运行清单、状态和 Markdown 报告。"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from typing import Any

from .domain import ExecutionStep, RunStatus
from .evidence import AuditLog, EvidenceStore
from .paths import PathGuard
from .session import AnalysisSession


def _facts_text(facts: dict[str, Any]) -> str:
    return json.dumps(facts, ensure_ascii=False, sort_keys=True)


def build_report_markdown(
    session: AnalysisSession,
    evidence: EvidenceStore,
    status: RunStatus,
    assumptions: tuple[str, ...],
) -> str:
    assert session.catalog is not None
    lines = [
        "# 数据分析报告",
        "",
        f"- 运行 ID：{session.run_id}",
        f"- 状态：{status}",
        "",
        "## 输入数据清单",
        "",
        "| 数据集 ID | 相对路径 | 行数 | 列数 | SHA-256 |",
        "|---|---|---:|---:|---|",
    ]
    for ref in session.catalog.refs:
        lines.append(
            f"| {ref.dataset_id} | {ref.relative_path} | {ref.row_count} | "
            f"{ref.column_count} | {ref.sha256} |"
        )

    lines.extend(["", "## 已计算事实与结论", ""])
    completed = [item for item in evidence.items if item.status == "completed"]
    if completed:
        for item in completed:
            lines.append(
                f"- **{item.evidence_id}** / 步骤 {item.step_id} / "
                f"数据集 {', '.join(item.dataset_ids)}：{_facts_text(item.facts)}"
            )
            if item.artifact_path:
                lines.append(f"  - 产物：[{item.artifact_path}]({item.artifact_path})")
                lines.append(f"  - 产物 SHA-256：{item.artifact_sha256}")
    else:
        lines.append("- 没有可声明为已完成的计算事实。")

    lines.extend(["", "## 假设与不确定性", ""])
    if assumptions:
        lines.extend(f"- 低风险假设：{assumption}" for assumption in assumptions)
    else:
        lines.append("- 本次没有登记低风险假设。")

    failed = [item for item in evidence.items if item.status != "completed"]
    lines.extend(["", "## 失败与未运行", ""])
    if failed:
        for item in failed:
            lines.append(
                f"- {item.evidence_id}：{item.status}；"
                f"{item.error_code or 'not_run'}；{item.message or '未提供额外说明'}"
            )
    else:
        lines.append("- 无。")
    if session.invalidated_reason:
        lines.append(f"- 输入身份失效：{session.invalidated_reason}")

    lines.extend(
        [
            "",
            "## EvidenceRef 索引",
            "",
            "| EvidenceRef | 步骤 | 操作 | 数据集 | 状态 |",
            "|---|---|---|---|---|",
        ]
    )
    for item in evidence.items:
        lines.append(
            f"| {item.evidence_id} | {item.step_id} | {item.operation} | "
            f"{', '.join(item.dataset_ids)} | {item.status} |"
        )
    lines.extend(
        [
            "",
            "> 本报告的数字、状态、图表链接和 EvidenceRef 由确定性代码生成；"
            "没有证据的步骤不会被表述为完成。",
            "",
        ]
    )
    return "\n".join(lines)


def write_run_artifacts(
    *,
    session: AnalysisSession,
    steps: list[ExecutionStep],
    evidence: EvidenceStore,
    audit: AuditLog,
    status: RunStatus,
    assumptions: tuple[str, ...] = (),
    plan_origin: str = "deterministic",
    raw_plan_sha256: str | None = None,
    verify_inputs: bool = True,
) -> dict[str, Path]:
    if session.run_dir is None or session.run_id is None or session.catalog is None:
        raise RuntimeError("写入运行产物前必须启动会话运行目录。")
    guard: PathGuard = session.guard
    run_dir = session.run_dir
    if not verify_inputs and status in {"completed", "partial"}:
        raise ValueError("输入未在结束时核验，状态不能是 completed 或 partial。")
    if verify_inputs:
        session.assert_current()

    manifest = {
        "run_id": session.run_id,
        "session_id": session.session_id,
        "status": status,
        "input_identity_verified_at_finalize": verify_inputs,
        "inputs": session.catalog.manifest(),
        "environment": {
            "python": platform.python_version(),
            "implementation": sys.implementation.name,
            "platform": platform.platform(),
        },
    }
    plan = {
        "origin": plan_origin,
        "raw_model_output_sha256": raw_plan_sha256,
        "steps": [step.to_dict() for step in steps],
        "assumptions": list(assumptions),
    }
    status_value = {
        "run_id": session.run_id,
        "status": status,
        "input_identity_verified_at_finalize": verify_inputs,
        "completed_steps": [
            item.step_id for item in evidence.items if item.status == "completed"
        ],
        "failed_steps": [
            item.step_id for item in evidence.items if item.status == "failed"
        ],
        "not_run_steps": [
            item.step_id for item in evidence.items if item.status == "not_run"
        ],
    }

    artifacts = {
        "manifest": guard.write_new_json(run_dir, "run_manifest.json", manifest),
        "plan": guard.write_new_json(run_dir, "plan.json", plan),
        "audit": guard.write_new_text(run_dir, "audit.jsonl", audit.to_jsonl()),
        "evidence": guard.write_new_json(run_dir, "evidence.json", evidence.as_dicts()),
        "status": guard.write_new_json(run_dir, "status.json", status_value),
        "report": guard.write_new_text(
            run_dir,
            "report.md",
            build_report_markdown(session, evidence, status, assumptions),
        ),
    }
    if verify_inputs:
        session.assert_current()
    return artifacts
