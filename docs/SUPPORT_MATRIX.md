# 第一版输入与能力支持矩阵

本矩阵只声明当前实现和自动测试覆盖到的能力，不把未提供的真实样例当作已验证。

## 输入格式

| 类型 | 当前状态 | 已验证边界 |
|---|---|---|
| CSV，UTF-8/UTF-8-SIG | 支持 | 单文件、多文件、中文路径、空值、混合类型 |
| CSV，GB18030 | 支持 | 中文字段和中文路径 |
| XLSX | 支持 | 第一张结构化工作表；与 CSV 显式关联 |
| XLS | 不支持 | 明确拒绝，不尝试猜测旧格式 |
| 宏、加密文件、复杂版式、现有模板 | 不支持 | 属于已确认的第一版非目标 |
| 空文件、损坏 XLSX | 明确失败 | 不生成替代字段或伪造结果 |
| 空字段名、重复字段名 | 明确失败 | 不自动重命名 |

CSV 第一版按逗号分隔；尚未用用户真实文件核验其他分隔符、复杂工作簿、极宽表和特殊公式缓存。

## 白名单分析能力

| 操作 | 支持范围 |
|---|---|
| profile | 行列数、类型、缺失、唯一值计数、重复行计数 |
| describe | 明确选择的数值字段描述统计 |
| filter | eq/ne/gt/ge/lt/le 单条件筛选 |
| aggregate | 可选分组；count/sum/mean/min/max/median |
| derive | 两个数值字段的 sum/difference/product/ratio |
| fill_missing | drop/mean/median/mode/constant |
| join | 两个明确数据输入；inner/left；显式字段和基数校验 |
| chart | bar/line/scatter/histogram PNG |
| model | classification/regression；固定划分、哑基线、LogisticRegression 或 Ridge |

未支持任意 Python、SQL、Shell、未知工具、自动调参、AutoML、聚类、时序预测、模型部署和跨任务记忆。
