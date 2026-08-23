# 需求—实现—验收追踪

详细的单项测试选择器保存在 evals/cases.json；下表提供产品需求到组件和验收场景的反向入口。

| 需求 | 主要实现 | 验收证据 |
|---|---|---|
| FR-001, FR-002 | paths.py, catalog.py | AC-001, AC-002, AC-007 |
| FR-003 | payload_policy.py, plan_validator.py, cli.py | AC-004, AC-006 |
| FR-004, FR-005 | tools/, executor.py | AC-001, AC-006, AC-011 |
| FR-006 | tools/modeling.py | AC-003, AC-004 |
| FR-007, FR-013 | evidence.py, reporting.py | AC-001, AC-003, AC-007 |
| FR-008 | config.py, payload_policy.py, llm_adapter.py | AC-005, AC-010, AC-011 |
| FR-009 | paths.py, approval.py, cli.py | AC-007, AC-008 |
| FR-010, FR-011 | session.py, evidence.py, cli.py | AC-009, AC-012 |
| FR-012 | errors.py 及所有失败状态路径 | AC-004, AC-006, AC-010, AC-012 |
| NFR-001, NFR-002 | DatasetRef, EvidenceRef, 前后 SHA-256 | AC-001, AC-007, AC-012 |
| NFR-003, NFR-004 | PayloadPolicy, PlanValidator, 固定调度表 | AC-005, AC-006, AC-011 |
| NFR-005, NFR-006 | AnalysisSession, 中文报告 | AC-009, AC-012 |
| NFR-007, NFR-008 | pyproject.toml, evals/run_evals.py | AC-001, AC-002 |

完整回归只有在 tests 下所有测试通过时成立；一个映射条目本身不等于测试已经运行。
