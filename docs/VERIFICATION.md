# 实施验证记录

验证日期：2026-08-23（保留 2026-08-22 的初始验收记录并补充本轮前端回归）。所有 Python 命令均直接使用 D:\Anaconda\envs\test\python.exe；没有使用 Conda base。

## 环境事实

| 项目 | 当前实测 |
|---|---|
| Python | 3.10.20 |
| numpy | 2.2.6 |
| pandas | 2.3.3 |
| openpyxl | 3.1.5 |
| matplotlib | 3.10.9 |
| scikit-learn | 1.7.2 |
| openai | 2.44.0 |
| python-dotenv | 1.2.2 |
| 测试框架 | 标准库 unittest；pytest 未安装 |
| Git | 2.54.0.windows.1；目标目录不是 Git 仓库 |

## 实际运行的验证

### 完整回归

命令：

    & 'D:\Anaconda\envs\test\python.exe' -m unittest discover -s tests -t . -v

最终结果：

- Ran 61 tests in 4.974s
- OK，skipped=1，即 60 项通过、1 项跳过
- 跳过项是当前进程没有创建普通 Windows 符号链接的权限
- 非跳过的 Windows junction 输入越界和运行目录替换测试均通过
- 覆盖路径越界、独占创建、哈希、会话隔离、CSV/XLSX、多文件关联、所有白名单操作、分类/回归、载荷捕获、秘密扫描、非法计划、API/工具/写入失败、取消、审批、追问、源文件中途变化，以及本机 Web API、安全任务自动执行、危险动作审批分支、背景局部脱敏、最小图表意图、自然语言回答和静态页面安全渲染

evals/cases.json 把 AC-001 至 AC-012 映射到实际测试选择器。映射完整性本身也由 test_acceptance_manifest.py 验证。

### 语法编译

命令：

    & 'D:\Anaconda\envs\test\python.exe' -m compileall -q src tests evals

结果：退出码 0，无输出。

### 本机测试台与真实 LLM 验收

启动方式：

    $env:PYTHONPATH = (Resolve-Path '.\src').Path
    & 'D:\Anaconda\envs\test\python.exe' -m data_analysis_agent.web_app

只绑定 `127.0.0.1:8765`。本轮用项目根目录 `.env` 实际调用当前配置的 `deepseek-v4-flash`：

2026-08-23 针对新交互的真实复核：

- 清理旧测试进程后，`127.0.0.1:8765` 当前只有新版服务 PID `34896` 监听；合成结构的 `/api/model-check` 返回 HTTP 200，状态 `connected`，实测 4385 ms；载荷审计为 `contains_raw_rows=False`、`contains_secret=False`。
- 浏览器只填写背景、任务留空时显示“等待具体问题”，并明确提示尚未读取文件、没有调用模型；对应单元测试还断言适配器调用数为 0。
- 真实问题“数据有几列？”只得到 1 个 `profile` 步骤；一次点击即自动完成，没有显示确认框。运行 `run-20260823T053236Z-351d80b6aa` 的主结果先用自然中文回答“数据共有4列。”，并直接显示 `6 行、4 列`、字段 `region、product、sales、units`、缺失单元格 0、重复行 0。
- 上述列数任务中可视化区域隐藏；数据清单、计划、EvidenceRef 和 Markdown 报告位于同一个默认折叠区。
- 真实问题“请按地区汇总销售额并绘制柱状图。”自动执行 `aggregate → chart` 两步，运行 `run-20260823T052957Z-2ba478327a` 状态为 `completed`；自然语言结论先说明华东 3850、华北 2660、华南 2300，并显示 1 张柱状图。
- 结果卡桌面实测自然语言字号 24 px、行高 42 px，外层使用高对比强调边框；确认框不可见，四阶段轨道不存在，审计详情保持折叠。
- 390×844 视口实测 `innerWidth=390`、`clientWidth=375`、`scrollWidth=375`、图表宽 296 px，没有页面级横向溢出；浏览器控制台 warning/error 数为 0。

2026-08-22 的初始真实端点与执行验收：

- 独立模型连接烟测返回 `connected`，计划操作为 `profile`，单次实测约 4.7 秒；载荷审计为 `contains_raw_rows=False`、`contains_secret=False`。
- 浏览器点击“测试模型连接”后显示成功，单次页面实测约 4.3 秒。
- 第一轮真实“聚合后绘图”计划因图表步骤的 `dataset_ids` 为空，被严格校验器以 `plan_validation_error` 拒绝，未创建运行目录、未执行工具。
- 保持校验不变，只补强计划契约“派生步骤也必须保留源数据集 ID”后，第二轮返回两个有效白名单步骤：`aggregate` → `chart`。
- 初始版本确认复核：当时所有计划都要求勾选后执行。该旧交互已在 2026-08-23 按后续明确需求替换为“低风险自动执行、仅危险动作确认”；重复执行仍由服务端状态门拒绝。
- 真实网页运行 ID：`run-20260822T154604Z-b4e0e58789`，状态 `completed`；生成聚合 CSV、PNG 图表、Markdown 报告、审计、计划、清单、状态和 2 个 EvidenceRef。
- 确定性结果：华东 3850、华北 2660、华南 2300；柱状图正常显示三根中文分类柱。
- 追问“哪个地区的销售额最高”得到“华东”，引用仅为 `ev-step_1_aggregate`。
- 运行结束后再次核对：`input_identity_verified_at_finalize=True`，当前合成 CSV SHA-256 与运行清单一致。
- 初始版本在 390×844 响应式视口下无横向溢出；当时存在的四阶段轨道已在本轮移除。

真实密钥值没有输出。以当前 `.env` 中的 Key 为 canary 扫描 `src`、`tests`、`docs`、`evals`、规划包、README、pyproject 和 `.env.example`，结果 `secret_leak_count=0`。发现 `.env.example` 曾被误写入疑似真实凭据后，已把它恢复为空 Key 的无秘密模板；真实 `.env` 未被修改。

### 5 万行合成基线

命令：

    & 'D:\Anaconda\envs\test\python.exe' -X utf8 evals\run_evals.py --rows 50000

结果：

| 指标 | 实测 |
|---|---:|
| CSV 大小 | 1,083,919 bytes |
| Catalog | 0.0335 s |
| 执行 | 0.4383 s |
| 总耗时 | 0.4858 s |
| tracemalloc 峰值 | 6.23 MiB |
| 状态 | completed |
| 原始 SHA-256 | 未变化 |
| EvidenceRef | 3/3 均可从报告反查 |

### 20 万行合成基线

命令：

    & 'D:\Anaconda\envs\test\python.exe' -X utf8 evals\run_evals.py --rows 200000

结果：

| 指标 | 实测 |
|---|---:|
| CSV 大小 | 4,468,919 bytes |
| Catalog | 0.0907 s |
| 执行 | 0.6200 s |
| 总耗时 | 0.7337 s |
| tracemalloc 峰值 | 24.28 MiB |
| 状态 | completed |
| 原始 SHA-256 | 未变化 |
| EvidenceRef | 3/3 均可从报告反查 |

这些数值只代表本机当前一次合成夹具运行。tracemalloc 只统计 Python 跟踪的分配，不等于进程总 RSS，也不是对真实文件的固定性能承诺。

### 中文报告与图表人工核查

命令：

    & 'D:\Anaconda\envs\test\python.exe' -X utf8 evals\review_report.py

结果：退出码 0。当前任务还实际查看了生成的 PNG：

- 报告状态为 completed；
- 输入为 3 行、2 列；
- EvidenceRef 记录乙合计 20、甲合计 40；
- 柱状图两根柱子的高度分别为 20 和 40；
- 中文标题“分类金额合计”、横轴“类别”、纵轴“合计”和类别标签正常显示；
- report.md 中的数字、图表路径、EvidenceRef 与产物 SHA-256 一致。

### 环境依赖一致性

命令：

    & 'D:\Anaconda\envs\test\python.exe' -m pip check

结果：退出码 1。发现 test 环境中既有的非项目冲突：

    hf-gradio 0.4.1 要求 gradio-client >=2.0,<3.0，当前为 1.14.0

本项目不导入 hf-gradio 或 gradio-client；项目直接依赖的包均已由完整回归实际导入和运行。本次没有获授权修改 Conda 环境，因此没有调整该既有冲突。

### 本地 wheel 构建

命令：

    & 'D:\Anaconda\envs\test\python.exe' -m pip wheel . --no-deps --no-build-isolation --wheel-dir .wheel_verify

结果：退出码 0；成功构建 data_analysis_agent-0.1.0-py3-none-any.whl，大小 45,520 bytes，SHA-256 为 cbdfe71b64ebde14cccd17ea2260cf19ebc4a7ed3b7cfc207657806be605658a。命令没有安装项目或依赖；验证后已清理 wheel、build、egg-info 和 Python 缓存。

## 未验证与剩余边界

- 已验证当前 `.env` 指向的 Volcengine 兼容端点和 `deepseek-v4-flash`；没有据此宣称 DeepSeek 官方端点、Qwen 或其他供应商也已真实通过。
- 用户尚未提供代表性真实 CSV/XLSX；当前支持矩阵和资源数据来自合成夹具。
- 普通 Windows 符号链接因当前权限无法创建而跳过；同一 PathGuard 对符号链接和重解析点使用统一拒绝逻辑，Windows junction 的输入和输出替换路径已实际通过。
- 没有验证旧 XLS、宏、加密文件、复杂版式、现有 Excel 模板；这些属于已确认的第一版非目标或明确不支持项。
- 没有测量进程总 RSS，也没有把一次本机基线提升为固定性能承诺。

## 技术方案偏离与版本控制

- 用户在原 CLI 完成后明确追加了“用于测试的简单前端”。实现将该补充限定为本机薄测试台：无账号、数据库、上传、后台任务、部署或跨任务记忆；后端规划与执行仍是分离的 API 和状态门，前端只对低风险计划自动衔接，安全与验收边界未放宽。它不等同于把正式产品改为长期 Web 服务。
- 低风险文件组织调整：增加 evidence.py、serialization.py、approval.py 和可复现报告审查脚本，以分别承载 EvidenceRef、CSV 公式注入缓解、审批策略和人工 Eval。
- 目标目录开始和结束都不是 Git 仓库。本次没有初始化仓库、没有本地提交，也没有推送。
