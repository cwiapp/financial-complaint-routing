# 金融投诉文本自动分类，阶段三比较建模研究

正式报告为 `YangZhao_phase3_report.pdf`。仓库为 https://github.com/cwiapp/financial-complaint-routing ，阶段三提交标签为 `phase-3-submission`。

## 版本依据

已检查 `D:\Desktop\金融论文\投诉自动分类_阶段二` 中的正式 PDF、README、DATA_CARD、代码和汇总。该目录的 PDF 与阶段二正式提交一致，但旧脚本及 summary 仍含四月 6,111 条。阶段二正式提交 `4d9c26d54f5a0cdd5a556593be92715a279b4f61` 修正了跨期异标签删除早期记录的问题，四月为 6,112 条。本阶段延续这一正式版，冻结副本是 `phase2_frozen.py` 与 `phase2_reference.json`，哈希写入 `config.json`。

源 ZIP 前 1,048,575 条记录中筛选六类非空叙述。训练截至 2026-03-31，共 3,615 条。四月验证 6,112 条，五月历史复评 2,742 条，六月先前试运行的样本排除。仅叙述进入预测，分词提取英文词元，不做语言识别。标签仅用于监督，日期和编号仅用于去重切分。

## 运行环境

本机实际实验使用 Python 3.12.14。完整库版本见 `requirements-lock.txt` 和运行生成的 `results/summary.json`。训练依赖 NumPy、SciPy、scikit-learn、joblib、psutil，图表使用 Matplotlib，PDF 使用 ReportLab 和 Windows 微软雅黑字体。数值计算固定单线程。

原始文件位于 `D:\Desktop\金融论文\complaints.csv.zip`。ZIP 的 SHA-256 必须为 `850d5d220285abecb4d4b94ae4c92a8f318476ce14bd0460c3d6361c79ae9694`。文件留在提交目录之外。真实结果需要同一快照，当前 CFPB 公共下载不保证是同一版本。测试使用人工编写的合成数据，生成后存放在临时目录。

## 本机准确命令

在 PowerShell 中执行，`PYTHONPATH` 指向本次已安装的项目依赖。

```powershell
Set-Location 'D:\Desktop\金融论文\投诉自动分类_阶段三'
$py = 'C:\Users\31484\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$env:PYTHONPATH = 'D:\Desktop\金融论文\工具依赖\stage3'
$env:MPLCONFIGDIR = Join-Path (Get-Location) '.mplconfig'
& $py -m unittest -v test_phase3.py
& $py phase3.py --data 'D:\Desktop\金融论文\complaints.csv.zip' --output-dir results
& $py phase3.py --data 'D:\Desktop\金融论文\complaints.csv.zip' --output-dir results --augment-existing
& $py make_charts.py
& $py build_report.py
```

在其他电脑上，用 Python 3.12 创建虚拟环境并安装 `requirements-lock.txt`，无需设置上述本机 `PYTHONPATH`。将 `--data` 替换为实际源文件路径。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m unittest -v test_phase3.py
.\.venv\Scripts\python.exe phase3.py --data '实际路径\complaints.csv.zip' --output-dir results
.\.venv\Scripts\python.exe phase3.py --data '实际路径\complaints.csv.zip' --output-dir results --augment-existing
.\.venv\Scripts\python.exe make_charts.py
.\.venv\Scripts\python.exe build_report.py
```

没有源文件时，仍可执行合成测试，并从保存的汇总重建图表和 PDF。完整训练会重新运行所有预定网格与重复拟合，包含较慢的 RBF 核方法。机器负载可能改变计时，不影响固定分割和同环境确定性结果。

## 实验纪律

`HYPOTHESES.md` 与 `protocol.md` 记录先行假设。`config.json` 固定17组参数，所有词表和 IDF 只在训练集拟合，四月验证选参并按预定规则确定模型。`results/selection_basis.json` 在五月预测前写入，并包含配置哈希。五月在阶段二已被查看，阶段三是回顾性复评，没有根据五月成绩回改参数。保留三次固定参数拟合，种子42、43、44，报告确定性算法的重复结果和时间波动。

受控实验包括固定 LR 参数的 unigram 消融、25%/50%/100% 分层训练量敏感性，以及三个冻结模型的四月定量删词扰动。它们不参与最终模型重选。原始投诉、逐行预测、文本哈希、任意训练词表和拟合模型文件均不对外分发。领域词系数只取配置里预先列定的安全词。

## 结果与选择

在同一批五月历史记录上，NB 的准确率/宏 F1 为 0.7418/0.7172，LR 为 0.8005/0.7746，RBF SVC 为 0.7826/0.7260。只依据四月证据的预定规则选中 LR，参数 C=4、类别权重 balanced、1–2 gram TF-IDF。入选 LR 相对阶段二 NB 的五月宏 F1 差为 0.0575，配对 95% 区间为 [0.0430, 0.0738]。当前自动正确率仍低于 85% 业务门槛，阶段四集成人工辅助原型。

四月 unigram 消融宏 F1 为 0.7751，比正式 1–2 gram 的 0.7697 略高。这一诊断不回改本轮已冻结的模型选择。删去每第十个词元后，LR 四月宏 F1 小幅上升，不能概括为对所有输入扰动均鲁棒。完整逐类、子组、成本、重复运行和分歧信息见 summary。

`--augment-existing` 复用已有的配置哈希与选择文件，重新读取同一数据，重拟合三个冻结家族的参数，验证汇总指标并补充子组区间、模型分歧和环境信息。它不重新搜索网格，也不更改选择文件。9 项合成测试通过。

## 文件导航

- `phase3.py`、`config.json`，统一训练评估及冻结配置。
- `phase2_frozen.py`、`phase2_reference.json`，阶段二正式版的版本依据。
- `test_phase3.py`，合成测试和防泄漏检查。
- `results/summary.json`、`selection_basis.json`、`tuning.csv`、`comparison.csv`、`recall.csv`，自动生成的汇总、选择证据和可读比较表。CSV 成本列取种子42，PDF 比较表取三次均值，字段名标明口径。
- `make_charts.py`、`results/fig*.png`、`results/fig*.svg`，由汇总生成的四幅研究图。
- `build_report.py`、`YangZhao_phase3_report.pdf`，中文阶段三报告及生成脚本。
- `CONTRIBUTIONS.md`，杨俊炜与赵煜凡各50%的职责分工及 AI 辅助范围。

团队确认杨俊炜和赵煜凡阶段三各占50%。杨俊炜负责研究方案、NB/LR、核心比较与选型，赵煜凡负责数据审计、RBF、诊断分析、测试与图表复现。双方共同复核结果、整合报告和检查提交。当前代码、运行和报告由 OpenAI Codex 协助完成。
