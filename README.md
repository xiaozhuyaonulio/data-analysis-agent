# 本地可核查数据分析 Agent

这是面向个人 Windows 11 使用场景的本地数据分析应用。核心流程仍是交互式命令行；另提供一个只绑定 `127.0.0.1` 的轻量测试台，方便检查 `.env`、直接提问并查看本次结果。它只读处理用户明确选择的 CSV/XLSX，让云端 LLM 只生成结构化计划并解释已有证据，实际计算全部由本地白名单函数完成。

## 已核验运行环境

- D:\Anaconda\envs\test\python.exe
- Python 3.10.20
- numpy 2.2.6、pandas 2.3.3、openpyxl 3.1.5、matplotlib 3.10.9
- scikit-learn 1.7.2、openai 2.44.0、python-dotenv 1.2.2
- 测试使用标准库 unittest；不依赖 pytest
- 不使用 Conda base，不要求管理员权限

## 配置

以 .env.example 为模板，在需要分析的数据工作目录中创建 .env，并填写：

- LLM_API_KEY
- LLM_BASE_URL
- LLM_MODEL
- LLM_TIMEOUT_SECONDS

.env 已被忽略。程序只显示 Key 是否存在，不会显示 Key 值。LLM_BASE_URL 必须是没有内嵌用户名或密码的 HTTPS 地址。

## 启动

### 本机测试台

测试台读取**项目根目录**的 `.env`。PowerShell 在项目根目录执行：

    $env:PYTHONPATH = (Resolve-Path '.\src').Path
    & 'D:\Anaconda\envs\test\python.exe' -m data_analysis_agent.web_app

然后浏览器打开：

    http://127.0.0.1:8765

页面中的“测试模型连接”会使用合成字段结构做一次真实 API 调用；点击“开始分析”后，页面先取得经过严格校验的结构化计划，再自动执行低风险的只读分析并给出中文自然语言结论。创建全新运行目录和全新产物不要求逐次确认；只有覆盖、删除、发送原始样本、修改系统等危险动作才要求明确确认。网页会话只存在于当前进程内，停止服务后失效；它不是多用户、后台或部署型 Web 服务。

可用仓库内的合成数据快速测试：工作目录填 `D:\codex\agent_skill_test_demo\demo_data`，文件填 `sales_demo.csv`。该文件只含虚构的地区、产品、销售额和件数字段。

测试台按问题的最小意图展示结果：

- 暂时只填写“背景说明”时，页面会等待具体问题，不读取文件，也不调用模型。
- 询问“数据有几列？”等结构问题时，计划只保留必要的 `profile`；一次点击即可自动完成，醒目的“先看结论”区域会先给出中文自然语言回答，并直接列出行列数、字段、缺失和重复情况。
- 未明确要求图表时不生成也不显示可视化；明确要求绘图时，图表才出现在“可视化”区域。
- 数据清单、严格计划、EvidenceRef 和完整 Markdown 报告仍会作为审计信息保留，但统一默认折叠，按需查看。
- 背景或任务中的邮箱、手机号、绝对路径、Key 样式片段会先局部脱敏再送入计划上下文；原始数据行、真实样本、密钥和本地路径仍不会发送。

### 交互式命令行

PowerShell 在项目根目录执行：

    $env:PYTHONPATH = (Resolve-Path '.\src').Path
    & 'D:\Anaconda\envs\test\python.exe' -m data_analysis_agent.cli

Git Bash 在项目根目录执行：

    PYTHONPATH=src /d/Anaconda/envs/test/python.exe -m data_analysis_agent.cli

直接解释器方式可保留交互 TTY；某些 conda run 场景没有交互 TTY，因此这里不把它作为 CLI 启动命令。

应用依次要求：

1. 输入工作目录；
2. 明确列出一个或多个 CSV/XLSX，相互之间用英文逗号分隔；
3. 输入中文分析或基础建模任务；
4. 查看经过严格校验的计划；
5. 对高影响歧义补充信息，并在执行前确认；
6. 从报告中的 EvidenceRef 发起本次会话追问。

## 输出

每次运行独占创建：

    工作目录\.data_analysis_agent_runs\run-时间-随机值\

其中包括 run_manifest.json、plan.json、audit.jsonl、evidence.json、status.json、report.md，以及 tables、charts、model 下的确定性产物。现有目录和文件不会被覆盖。

report.md 明确区分已计算事实、低风险假设、失败和未运行步骤。completed 只在全部计划步骤成功且源文件身份仍一致时出现。

## 安全边界

- 只读取工作目录内明确选择的 CSV/XLSX；拒绝越界、符号链接、junction 和陈旧文件身份。
- 原始文件不覆盖、不删除；新产物使用独占创建。
- 低风险只读分析和新产物创建可自动执行；覆盖、删除、原始样本外发和系统修改仍由审批策略阻断或要求明确确认。
- 模型载荷默认不含原始行、可识别样本、Key、绝对路径或输入哈希。
- 字段和单元格永远是未信任数据，不是权限或工具指令。
- 模型 JSON 的键、操作、参数、字段、数据集和前置步骤全部严格校验。
- 固定调度表不调用 eval、exec、subprocess，也不执行 Python、SQL 或 Shell 文本。
- CSV 结果中的公式样式文本会加前导单引号，降低用表格软件打开时的公式注入风险。
- 不保留跨任务长期记忆；源文件变化会永久使当前会话的计划和证据失效。

## 当前能力和限制

详细支持矩阵见 docs/SUPPORT_MATRIX.md。第一版不支持旧 XLS、宏/加密/复杂工作簿、现有 Excel 模板、多人或长期 Web 服务、数据库、RAG、多 Agent、任意代码、AutoML、自动调参和部署。本机测试台只是对现有单会话流程的薄界面，不改变这些边界。

用户尚未提供代表性真实 CSV/XLSX，因此格式矩阵和资源基线目前来自合成夹具；不能据此承诺任意真实文件的固定耗时或内存。

## 验证命令

完整回归：

    & 'D:\Anaconda\envs\test\python.exe' -m unittest discover -s tests -t . -v

语法编译：

    & 'D:\Anaconda\envs\test\python.exe' -m compileall -q src tests evals

20 万行合成基线：

    & 'D:\Anaconda\envs\test\python.exe' evals\run_evals.py --rows 200000

验收映射见 evals/cases.json 和 docs/REQUIREMENTS_TRACE.md；实际运行证据见 docs/VERIFICATION.md。
