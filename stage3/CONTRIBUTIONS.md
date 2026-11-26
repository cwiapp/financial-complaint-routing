# 阶段三贡献与 AI 使用披露

按团队确认，阶段三两位成员的贡献比例各为 50%。具体责任按工作模块划分如下。

| 成员 | 贡献比例 | 阶段三负责事项 | 对应产物 |
|---|---|---|---|
| 杨俊炜 | 50% | 建模假设与实验方案，朴素贝叶斯和逻辑回归实现与调参，核心模型比较及最终选择，阶段四集成方案，报告方法与决策部分。 | HYPOTHESES.md、config.json、protocol.md、phase3.py 的 NB/LR 与选型部分、核心比较表、报告相关章节。 |
| 赵煜凡 | 50% | 数据版本核对与防泄漏检查，RBF SVC 实验，消融和敏感性测试，子组、错误及模型分歧分析，自动测试、图表与复现材料整理。 | phase2_frozen.py、phase2_reference.json、phase3.py 的 RBF 与诊断部分、test_phase3.py、make_charts.py、results/、README.md。 |

两位成员共同承担结果复核、报告整合与提交检查。贡献比例为团队确认的分工比例，不用代码行数或模型数量折算。

阶段三脚本、配置、实际实验运行、汇总分析、测试、图表与报告由 OpenAI Codex 协助完成。两位成员按上述责任分工理解代码、核对结果并共同确认提交内容。

辅助范围包括使用 scikit-learn 实现模型，使用 NumPy、SciPy 进行数值计算，使用 Matplotlib 生成图表，使用 ReportLab 排版 PDF。具体版本记录在 results/summary.json 和 requirements-lock.txt。未调用外部大模型 API 分析投诉原文。
