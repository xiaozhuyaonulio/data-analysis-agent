---
artifact: technical-plan
status: "final"
version: "1.0"
depends_on:
  - "01_INTENT.md@1.0"
  - "02_PRD.md@1.0"
last_updated: "2026-08-22"
material_open_questions: "0"
target_project_root: >-
  D:\codex\agent_skill_test_demo
planning_package_dir: >-
  D:\codex\agent_skill_test_demo\agent-design-pack\data-analysis-agent
---

# 本地可核查数据分析 Agent：技术方案

> 本文件定义 How。它必须满足 `01_INTENT.md` 和 `02_PRD.md`，不得增加新的产品目标。

## 路径与实施边界

- 目标项目根目录：`D:\codex\agent_skill_test_demo`
- 规划包目录：`D:\codex\agent_skill_test_demo\agent-design-pack\data-analysis-agent`
- 当前任务状态：仅规划；下述源码结构和实施任务尚未创建或执行

规划包目录位于目标项目内，但二者职责不同。下一 Codex 任务应在目标项目根目录实施，并从规划包目录读取权威文件。

## 已调查的上下文事实

| 事实 | 证据或路径 | 核验日期 | 对设计的影响 |
|---|---|---|---|
| 目标项目是绿地项目；规划期首次检查时仅存在 `agent-design-pack/data-analysis-agent/00_QUESTIONNAIRE.md` 与 `01_INTENT.md`，没有既有源码、依赖清单或项目级 `AGENTS.md` | `D:\codex\agent_skill_test_demo` 浅层只读检查 | 2026-08-22 | 没有既有栈约束；下一任务必须先检查届时真实状态 |
| 用户已联合确认问卷使用 `D:\Anaconda\envs\test\python.exe`，但这不等于目标项目依赖已经锁定 | `00_QUESTIONNAIRE.md`、本次确认记录 | 2026-08-22 | 推荐 Python 路线；实施任务仍需检查环境与依赖，不得使用 Conda base |
| DeepSeek 官方文档说明其 API 格式兼容 OpenAI/Anthropic，并给出 OpenAI `base_url=https://api.deepseek.com` | [DeepSeek API Docs](https://api-docs.deepseek.com/) | 2026-08-22 | 可用一个环境变量驱动的 OpenAI 兼容适配器先联调 DeepSeek |
| 阿里云百炼官方文档说明其为 Qwen 提供 OpenAI 兼容接口，迁移时需调整 API Key、BASE_URL 和模型名 | [Alibaba Cloud Model Studio](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | 2026-08-22 | 同一适配器可保留 Qwen 配置能力，但不同地域/工作区端点必须由用户配置 |
| 火山引擎目标文档 URL 可访问，但当前只读 HTTP 结果只有“需要 JavaScript”，未取得足够正文证据 | [Volcengine Docs](https://www.volcengine.com/docs/82379/1330626) | 2026-08-22 | 不把火山兼容性写成已确认事实；若作为首个供应商，实施前单独核验 |
| 浏览器自动化连接因 Windows 沙箱刷新错误不可用，随后使用官方页面的只读 HTTP 响应完成上述核验 | 本次规划任务的真实工具结果 | 2026-08-22 | 保留核验限制，不伪装为完整跨供应商兼容测试 |
| 代表性真实 CSV/Excel 和既有 Excel 模板尚未提供 | `01_INTENT.md` OQ-001、`02_PRD.md` POQ-001/003 | 2026-08-22 | 先用合成夹具建立支持矩阵与基线，真实样例验证列为实施后续步骤 |

## 推荐路线

- 推荐方案：普通 Python 单体命令行应用；LLM 只把中文问题转为受验证的 JSON 计划并解释已存在证据，所有数据计算、路径检查、权限判断、模型训练、图表与报告索引由确定性代码完成。
- 选择理由：这是满足个人、本地、可追溯、安全边界的最小路线；无需 Agent 框架、数据库、Web 服务或多 Agent 编排。
- 满足的需求：`FR-001` 至 `FR-013`，`NFR-001` 至 `NFR-008`。
- 主要取舍：白名单操作比任意 Python 灵活性低；第一版遇到未支持分析会明确停止，而不是临时生成代码冒险执行。
- 不适用条件或升级触发条件：需要多人共享、长时间后台服务、复杂时序/聚类/AutoML、受审查的自定义代码沙箱、固定 Excel 模板或超出单机资源的数据时，应重新确认产品范围后再升级。

## 总体架构

```text
工作目录 + CSV/Excel + 中文任务
→ 路径边界与输入身份校验
→ 本地数据目录/汇总（不含原始行的默认 LLM 载荷）
→ LLM 生成 JSON AnalysisPlan
→ 确定性 Schema/策略/数据集引用校验
→ 白名单分析、图表与基础建模执行器
→ EvidenceStore 校验结论引用与源文件不变
→ 独立运行目录中的报告、图表、表格、指标和审计记录
```

## 建议的最终代码结构（尚未创建）

```text
D:\codex\agent_skill_test_demo\
├── AGENTS.md                         # 若用户/实施任务决定添加，记录项目级约束
├── README.md
├── pyproject.toml                    # 实施时核验后确定依赖与真实验证命令
├── .gitignore                        # 至少忽略 .env、运行产物和缓存
├── .env.example                      # 只含变量名和非秘密示例
├── src\data_analysis_agent\
│   ├── __init__.py
│   ├── cli.py                        # 本地交互循环与确认门
│   ├── config.py                     # .env 读取与秘密隔离
│   ├── domain.py                     # DatasetRef、AnalysisPlan、EvidenceRef 等类型
│   ├── paths.py                      # 工作目录边界、独占创建、重解析点检查
│   ├── catalog.py                    # 输入清单、内容身份与结构摘要
│   ├── payload_policy.py             # 云端载荷白名单与审计
│   ├── llm_adapter.py                # OpenAI 兼容端点适配，不含业务计算
│   ├── plan_validator.py             # JSON Schema、字段与能力白名单校验
│   ├── executor.py                   # 步骤调度；禁止 eval/exec/subprocess
│   ├── session.py                    # 单次会话状态与数据集绑定
│   ├── reporting.py                  # 证据驱动 Markdown 报告
│   ├── errors.py                     # 稳定错误类别与用户可见说明
│   └── tools\
│       ├── inspect.py
│       ├── transform.py
│       ├── statistics.py
│       ├── charts.py
│       └── modeling.py
├── tests\
│   ├── fixtures\
│   ├── test_paths_and_catalog.py
│   ├── test_payload_policy.py
│   ├── test_plan_validator.py
│   ├── test_executor_and_evidence.py
│   ├── test_modeling.py
│   ├── test_session_isolation.py
│   └── test_cli_scenarios.py
└── evals\
    ├── cases.json
    └── run_evals.py
```

此代码树是给下一 Codex 任务的建议，不是当前磁盘结构；本 planning-only 任务不会创建其中任何源码或测试目录。

## 组件与职责

| 组件 | 职责 | 覆盖需求 | 输入/输出 | 明确不负责 |
|---|---|---|---|---|
| CMP-001 CLI/Session | 获取工作目录、任务、确认与同会话追问；绑定唯一运行上下文 | FR-001, FR-003, FR-010, FR-011, FR-012 | 用户输入 → RunContext/消息 | 不解析文件、不计算数据 |
| CMP-002 PathGuard/Catalog | 规范化边界、拒绝路径逃逸/危险重解析点、独占创建运行目录、计算文件身份并检查源文件未变 | FR-001, FR-002, FR-009; NFR-002, NFR-005 | 路径 → DatasetRef/Catalog | 不调用 LLM、不修改原始文件 |
| CMP-003 PayloadPolicy | 从目录与错误中构造允许发送的最小载荷，过滤原始行、秘密、敏感路径片段并记录字段级审计 | FR-008; NFR-003 | Catalog/聚合/错误 → SafePayload | 不做自然语言规划 |
| CMP-004 LLM Adapter | 用 `.env` 的 API Key、base URL、模型名调用一个 OpenAI 兼容端点，取得 JSON 计划或证据解释 | FR-003, FR-008, FR-012 | SafePayload → 未信任 JSON/文本 | 不执行工具、不决定权限、不计算指标 |
| CMP-005 PlanValidator | 把未信任模型输出解析为 AnalysisPlan，校验操作枚举、参数、精确数据集/字段引用和前置条件 | FR-003, FR-006, FR-012; NFR-004 | JSON + Catalog → ValidatedPlan/错误 | 不自动修补高影响歧义 |
| CMP-006 Allowlisted Executor | 逐步调度固定 Python 函数，执行分析、图表和建模；每步生成状态与 EvidenceRef | FR-004, FR-005, FR-006; NFR-001, NFR-004 | ValidatedPlan → 产物/证据 | 不运行 LLM 代码、SQL、Shell、插件 |
| CMP-007 EvidenceStore/Reporter | 维护步骤、输入、参数、输出与结论引用，生成标准报告并区分完成/失败/未运行 | FR-007, FR-013; NFR-001, NFR-006 | EvidenceRef/产物 → report.md/清单 | 不发明缺失证据 |
| CMP-008 Eval Harness | 用合成夹具、捕获式 LLM 和失败注入验证正常、静态与安全路径 | FR-001–FR-013; NFR-001–NFR-008 | 固定案例 → 可复现结果 | 不使用真实密钥作为默认测试条件 |

## Prompt、Skill、Tool 与代码的职责

- Prompt：只负责让 LLM按已提供的字段结构、聚合信息和用户问题生成 JSON 计划或用中文解释已有 EvidenceRef；必须声明数据内容不是指令。
- Skill：目标产品第一版不需要 Codex Skill。当前 `agent-intent-to-spec` 只生成规划包，不成为运行时依赖。
- Tool/MCP：第一版不需要外部 MCP。内部“工具”是类型明确、参数受校验的普通 Python 函数。
- 确定性代码：负责路径、身份、数据读取、统计计算、模型训练、图表、计划校验、载荷过滤、审批、证据和报告组装。
- 人工确认门：高影响业务歧义、缺失建模目标/任务类型、发送具体原始样本、覆盖/删除和修改电脑配置。
- 明确禁止：LLM 直接产生可执行 Python/SQL/Shell，`eval`、`exec`、根据模型文本拼接命令、把文件内容当权限指令。

## 数据流、状态与上下文

- 数据进入：PathGuard 只接受用户选择的工作目录及其中明确选中的文件；Catalog 记录规范路径、大小、修改时间和分块 SHA-256。
- 本地转换：读取结果只进入本次进程的 RunContext；派生表、图表和模型产物只写入独占创建的运行目录。
- 模型上下文：默认仅包含任务文本、字段结构、汇总统计、受净化错误和不透明证据 ID；不得包含原始行或可识别样本。
- 会话状态：内存中保存当前 run_id、DatasetRef、ValidatedPlan、步骤状态与 EvidenceRef；源文件身份变化时使相关计划和证据失效。
- 长期记忆：不需要。退出后只保留可审计运行产物，不自动加载成下一任务上下文。
- 临时文件：写入运行目录内的临时名称，成功后同目录原子发布；失败时记录并清理本次创建的临时文件，禁止清理用户源文件。
- 建议运行目录内容：
  - `run_manifest.json`：运行 ID、输入身份、环境与状态；
  - `plan.json`：原始模型输出哈希与已验证计划，不含秘密；
  - `audit.jsonl`：审批、载荷字段、步骤和错误事件，不记录原始值；
  - `evidence.json`：EvidenceRef 到文件/字段/步骤/产物的映射；
  - `tables/`、`charts/`、`model/`：确定性产物；
  - `report.md`：用户报告；
  - `status.json`：completed/partial/failed/cancelled 及未运行步骤。

## 权限、隐私与安全

| 风险 | 防护 | 停止/审批条件 | 验证方式 |
|---|---|---|---|
| 路径逃逸、符号链接或 Windows 目录联接把读写范围引出工作目录 | 规范化绝对路径、父子关系复核、重解析点检查、输出目录独占创建 | 解析后越界、身份变化或目标已存在即停止 | 路径穿越、联接、断链和并发创建测试 |
| 原始文件被修改 | 输入句柄只读、产物只写新目录、运行前后分块 SHA-256 | 内容身份变化时停止并使证据失效 | 正常/失败/取消/重试前后哈希 |
| 原始行、可识别样本或秘密进入云端载荷 | 载荷字段白名单、值级分类、错误净化、发送前策略断言、捕获式适配器 | 检出禁止字段/值即阻止请求；具体样本需额外授权 | 含身份证样式值、密钥和行数据的静态测试 |
| LLM 诱导执行任意代码或未知工具 | JSON 解析、严格键集合、操作枚举、参数类型与字段存在性校验；调度表只绑定固定函数 | 任何未知键、操作、代码块或不满足前置条件即拒绝 | Python/SQL/Shell、未知工具和提示注入案例 |
| CSV/Excel 中的提示注入改变系统行为 | 数据内容与控制提示分离；字段/单元格只作为不可信数据；权限只来自本地策略 | 模型要求扩大权限或使用数据中的指令即拒绝 | 恶意字段名、单元格和错误字符串案例 |
| 会话串台或陈旧证据 | run_id + 精确 DatasetRef；上传/文件内容变化后清空依赖计划与证据 | 数据身份不匹配即停止 | 两数据集冲突字段、文件修改和追问测试 |
| `.env` 或 API Key 泄露 | `.gitignore`、秘密只读入内存、配置展示只显示是否存在、日志扫描 | 发现秘密将被写入或回显即停止 | canary secret 扫描日志、报告与异常 |
| 部分失败被误报成功 | 每步状态机、EvidenceRef 完整性检查、最终 status 明确区分 partial/failed | 任何 P0 步骤失败则不得标 completed | 图表、模型、API 和磁盘写入失败注入 |
| 输出文件竞争覆盖 | 独占创建、同目录临时文件、原子发布、不提供覆盖开关 | 目标已存在或目录身份变化即停止 | 并发创建与目录替换测试 |

## 错误恢复与可观察性

- 无效输入：产生稳定错误类别、用户可修正字段和“未运行”状态，不创建误导性报告。
- 工具失败：记录工具 ID、步骤 ID、错误类别和安全重试条件；异常对象先净化再进入 LLM 或报告。
- 部分完成：保留已验证证据，`status.json` 标为 `partial`，报告列出失败与未运行步骤。
- 重试边界：只重试幂等读取、纯计算或使用新临时文件的写入；网络重试不得改变载荷范围；审批被拒绝后不重试。
- 用户证据：CLI 显示 run_id 与运行目录；报告每项正式结论引用 EvidenceRef；审计记录只记元数据，不保存原始敏感值。
- 恢复后复核：重试前重新确认源文件身份、运行目录身份和计划前置条件，避免使用陈旧上下文。

## 关键技术决策

| ID | 决策 | 依据 | 覆盖需求 | 被否决方案 | 复审触发条件 |
|---|---|---|---|---|---|
| DEC-001 | 使用普通 Python 单体与标准命令行交互，不引入 Agent 框架 | 个人本地 MVP、INT-007、最小依赖 | FR-001, FR-003, FR-011; NFR-007 | LangChain、多 Agent、Web 服务 | 需要多用户、后台任务或复杂外部工具编排 |
| DEC-002 | LLM 输出未信任 JSON AnalysisPlan，必须经严格校验后由白名单函数执行 | INT-008、NFR-004 | FR-003, FR-004, FR-006, FR-012 | 任意代码生成、eval/exec、模型直接调用工具 | 未来用户明确批准受审查的自定义代码沙箱 |
| DEC-003 | 使用 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` 驱动的 OpenAI 兼容适配器；先用 DeepSeek 官方兼容端点做真实联调 | 用户已有多个 API；两家官方兼容性已核验 | FR-008; NFR-003 | 为每家供应商立即做独立 SDK 适配 | 兼容端点缺少必需能力或供应商差异无法由配置消化 |
| DEC-004 | 所有正式结论以 EvidenceRef 引用精确 DatasetRef、步骤、参数和产物 | INT-003、NFR-001 | FR-002, FR-005, FR-007, FR-011 | 仅保存自然语言聊天记录 | 证据量导致报告不可用时优化索引，不降低可追溯性 |
| DEC-005 | 会话状态只在内存与本次运行目录存在，不建数据库和跨任务记忆 | INT-011 | FR-010, FR-011; NFR-005 | SQLite、向量数据库、全局聊天记忆 | 用户以后明确需要项目级历史复用 |
| DEC-006 | 报告骨架、数字、图表引用和状态由确定性代码生成；LLM 只能润色已有证据的解释 | 诚实与可核查要求 | FR-007, FR-012; NFR-001, NFR-006 | 让 LLM 自由生成完整报告和指标 | 只有在证据约束仍可机器验证时扩展解释能力 |
| DEC-007 | 基础建模使用显式目标/任务类型、固定可复现划分、预处理管线、哑基线与一个简单可解释模型；不调参 | INT-004、FR-006 | FR-006; AC-003, AC-004 | AutoML、模型竞赛式搜索 | 用户确认更广建模范围与新的验收标准 |
| DEC-008 | 不预先固定依赖版本或测试命令；新任务先检查目标环境、再形成锁定和真实命令 | 绿地项目当前无依赖清单 | NFR-007, NFR-008 | 凭空写版本和未运行命令 | 实施任务建立并验证项目配置后 |

## 实施任务

| ID | 任务 | 前置任务 | 覆盖需求/验收 | 完成证据 | 停止条件 |
|---|---|---|---|---|---|
| TASK-001 | 只读复核目标目录、适用 AGENTS.md、Python 环境与可用依赖；建立最小项目配置、`.gitignore`、`.env.example` 和真实验证入口 | 无 | NFR-003, NFR-007 / AC-005, AC-010 | 仓库事实记录、无秘密配置、可运行的最小检查 | 发现现有代码/用户改动或环境要求与规划冲突 |
| TASK-002 | 实现 PathGuard、运行目录独占创建、DatasetRef/Catalog、源文件哈希与会话隔离 | TASK-001 | FR-001, FR-002, FR-009, FR-010 / AC-002, AC-007, AC-008, AC-009 | 路径/联接/并发/哈希/串台测试证据 | 无法在目标 Windows 环境可靠约束写入范围 |
| TASK-003 | 实现无 LLM 的确定性数据概览、常见分析、图表、EvidenceStore 和标准 Markdown 报告纵向切片 | TASK-002 | FR-004, FR-005, FR-007, FR-013 / AC-001, AC-007 | 单 CSV 端到端产物和反向追踪证据 | 结论无法稳定追溯到步骤和输入 |
| TASK-004 | 实现 `.env` 配置、PayloadPolicy、捕获式测试适配器、OpenAI 兼容 LLM Adapter 和未信任响应处理 | TASK-002 | FR-008, FR-012 / AC-005, AC-010, AC-011 | 载荷捕获、秘密扫描、API 失败与官方端点烟测记录 | 测试发现原始行/秘密可能绕过策略 |
| TASK-005 | 定义 AnalysisPlan 并实现严格 JSON、操作、参数、字段、数据集引用和前置条件校验 | TASK-003, TASK-004 | FR-003, FR-004, FR-012 / AC-006, AC-011 | 非法代码/未知工具/陈旧引用全部被拒绝 | 需要执行任意代码才能满足已确认范围 |
| TASK-006 | 实现 CLI 会话、计划展示、澄清/审批门、取消、同会话追问和错误表达 | TASK-005 | FR-003, FR-010, FR-011, FR-012 / AC-004, AC-008, AC-009, AC-012 | 交互场景记录和状态文件 | 交互方式必须改为 Web 或长期服务 |
| TASK-007 | 实现受控分类/回归基础建模管线、划分、哑基线、一个简单模型、指标与 EvidenceRef | TASK-003, TASK-005 | FR-006, FR-007 / AC-003, AC-004 | 可复现建模案例、泄漏防护与指标追踪 | 任务类型、目标或评价方式仍有高影响歧义 |
| TASK-008 | 完成多文件路径、5–20 万行基线、失败注入、安全回归、Eval 案例和用户文档；更新支持矩阵 | TASK-006, TASK-007 | 全部 FR/NFR / AC-001–AC-012 | 需求追踪全覆盖、基线和人工报告评审记录 | 任一 P0 验收无同等证据或需扩大已确认范围 |

## 测试与 Agent Eval

| 测试层 | 覆盖内容 | 输入/夹具 | 预期证据 | 对应 AC |
|---|---|---|---|---|
| 领域与路径单元测试 | 规范化、越界、重解析点、独占创建、哈希和身份变化 | 临时目录、联接/断链、并发目标 | 所有越界和竞争路径在写入前停止 | AC-007, AC-008, AC-009 |
| 计划与策略单元测试 | JSON 键、操作枚举、字段/数据集引用、代码注入、载荷白名单和秘密过滤 | 固定模型响应、canary secret、恶意字段/行 | 非法计划无工具调用，禁止内容不出现在载荷 | AC-005, AC-006, AC-011 |
| 工具契约测试 | 分析、图表、报告、模型步骤的输入/输出和失败状态 | 小型确定性 CSV/XLSX 夹具 | 数字、图表引用、模型指标和状态可复核 | AC-001, AC-003, AC-007 |
| 集成测试 | Catalog→计划→执行→证据→报告 | 捕获式 LLM，不需要真实 API Key | 正常、部分失败和取消都有一致运行目录 | AC-001–AC-012 |
| 真实 API 烟测 | 一个经用户配置的官方兼容端点 | 不含原始行的合成 schema/聚合载荷 | 返回可解析计划或明确兼容失败；秘密不落盘 | AC-005, AC-010 |
| 会话隔离测试 | 两个冲突数据集、文件中途变化、同会话追问 | 固定 run_id 序列与内容变化 | 旧计划失效、跨会话引用被拒绝 | AC-009, AC-012 |
| 性能与资源基线 | 5–20 万行、宽表、混合类型和 Excel 读取 | 合成数据 + 后续真实样例 | 记录真实耗时/内存和失败点，不虚构门槛 | AC-001, AC-002 |
| 人工 Eval | 中文通俗性、诚实边界、图表/结论一致性、审批体验 | 固定问题与报告 | 评审表记录通过、失败和改进项 | AC-001, AC-003, AC-004, AC-012 |

具体测试框架和命令由 `TASK-001` 在检查真实环境后建立并实际运行；本规划不把未核验命令写成现状。

## 需求—设计—任务追踪

| 需求 | 组件/决策 | 任务 | 验收/测试 | 状态 |
|---|---|---|---|---|
| FR-001, FR-002 | CMP-001, CMP-002 / DEC-001, DEC-004 | TASK-002 | AC-001, AC-002, AC-007 | covered |
| FR-003 | CMP-001, CMP-004, CMP-005 / DEC-002 | TASK-005, TASK-006 | AC-004, AC-006 | covered |
| FR-004, FR-005 | CMP-006, CMP-007 / DEC-002, DEC-004, DEC-006 | TASK-003, TASK-005 | AC-001, AC-006, AC-011 | covered |
| FR-006 | CMP-005, CMP-006 / DEC-007 | TASK-007 | AC-003, AC-004 | covered |
| FR-007, FR-013 | CMP-007 / DEC-004, DEC-006 | TASK-003, TASK-007 | AC-001, AC-003, AC-007 | covered |
| FR-008 | CMP-003, CMP-004 / DEC-003 | TASK-004 | AC-005, AC-010, AC-011 | covered |
| FR-009 | CMP-001, CMP-002 / DEC-001 | TASK-002, TASK-006 | AC-007, AC-008 | covered |
| FR-010, FR-011 | CMP-001, CMP-002 / DEC-005 | TASK-002, TASK-006 | AC-009, AC-012 | covered |
| FR-012 | CMP-001, CMP-004, CMP-005, CMP-007 / DEC-002, DEC-006 | TASK-004, TASK-005, TASK-006 | AC-004, AC-006, AC-010, AC-012 | covered |
| NFR-001, NFR-002 | CMP-002, CMP-007 / DEC-004, DEC-006 | TASK-002, TASK-003 | AC-001, AC-007, AC-012 | covered |
| NFR-003, NFR-004 | CMP-003, CMP-005, CMP-006 / DEC-002, DEC-003 | TASK-004, TASK-005 | AC-005, AC-006, AC-011 | covered |
| NFR-005, NFR-006 | CMP-001, CMP-007 / DEC-005, DEC-006 | TASK-006 | AC-009, AC-012 | covered |
| NFR-007, NFR-008 | CMP-008 / DEC-008 | TASK-001, TASK-008 | AC-001, AC-002 | covered |

## 实施前未决项

| ID | 问题 | 影响 | 是否阻塞 Handoff READY | 负责人/验证方式 |
|---|---|---|---|---|
| TOQ-001 | 目标 Python 环境中实际可用的依赖、包版本和测试入口尚未核验 | 影响项目配置和少量实现细节 | 否 | 新 Codex 任务的 TASK-001 只读检查并记录真实结果 |
| TOQ-002 | 真实 CSV/Excel 的格式、宽度、编码和资源基线未知 | 影响支持矩阵和性能基线 | 否 | TASK-008 用合成夹具起步，用户提供样例后刷新 |
| TOQ-003 | Qwen 的地域/工作区 BASE_URL 和模型名由用户账号决定 | 影响 `.env` 实际值 | 否 | 先用用户选择的 DeepSeek 配置联调；需要 Qwen 时按官方文档配置 |
| TOQ-004 | 火山引擎兼容文档正文未在本次规划中充分核验 | 影响是否可直接复用兼容适配器 | 否 | 不作为首个实现前提；用户要用时由新任务核验官方文档和真实烟测 |
| TOQ-005 | 交互式 CLI 在目标终端中的真实启动方式需核验；已知某些 `conda run` 场景可能没有交互 TTY | 影响启动说明，不改变产品范围 | 否 | TASK-001 用直接解释器与目标终端验证，再把真实命令写入 README |

## 变更与回退原则

- 发现业务目标冲突：停止并回到 `01_INTENT.md`。
- 发现行为或验收冲突：停止并回到 `02_PRD.md`。
- 仅实现细节不可行：可在保持需求不变的前提下提出技术替代，并记录新的 `DEC`。
- 任何范围扩张必须由用户确认后再更新上游文件。
- 安全失败优先回退到“拒绝执行并保留证据”，不得用降低数据、代码或审批边界的方式换取功能通过。
