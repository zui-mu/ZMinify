# ZMinify

《基于遗传算法的家具网格自适应降面》课程项目。在实际三角面数不超过 2,000 的条件下，为一把分件高模椅子分配降面档位，评价整椅轮廓与局部曲面的保留程度。

阶段 A、B、C 已完成。项目以原创弯木椅的八件高模为固定资产。阶段 B 穷举了四组四档的 256 种组合，阶段 C 完成八实体六档的五种子正式对比。整椅资产见[资产说明](data/chair/README.md)，原算子停滞和正式实验的可引用结果见[阶段 C 实验结果](docs/stage-c-results.md)。

## 对照结果

四种方法使用同一把高模椅子，面数上限为 2,000。统一比例 QEM、遗传算法和整椅 QEM 均使用 2,000 面，随机搜索的代表解使用 1,994 面。

### 搜索效率

![遗传算法与随机搜索在相同有效评估次数下的历史最优适应度曲线，含后段放大图](docs/figures/search_efficiency_inset.png)

在每个种子评估 512 个不同可行组合后，遗传算法和随机搜索的平均历史最优适应度分别为 **0.988097** 和 **0.987760**。阴影为五个种子的均值 ± 1 个样本标准差。

### 整椅剪影

![统一比例 QEM、遗传算法、随机搜索和整椅 QEM 的三视角剪影对照](runs/stage-c-chair/figures/chair_silhouette_overlay.png)

三列依次为正面、右侧和前斜。橙色表示低模缺失的轮廓像素，蓝色表示多出的像素。原三视角以 1024×1024 分辨率复测时，遗传算法代表解的平均 IoU 为 **0.991372**，在四种方法中最高。

### 右扶手线框

![四种方法使用相同相机和裁切范围的右扶手线框，橙线为原始扶手轮廓](runs/stage-c-chair/figures/arm_wireframe.png)

四张图使用相同视角和裁切范围，橙线为高模右扶手的轮廓。遗传算法和随机搜索都将右扶手从统一比例的 **458 面**降到 **206 面**。完整的表面误差和留出视角结果见[指标表](runs/stage-c-chair/metrics.csv)，各实体的实际面数见[分配表](runs/stage-c-chair/allocations.csv)。

## 验证项目入口

在项目根目录使用 Python 3.11 或 3.12。配置检查只需要 Python 标准库。

```powershell
python run.py --help
python run.py check-config --require-assets
```

如果 Windows 的 `python` 指向 Microsoft Store 占位程序，请在 IDE 选定已安装的解释器，或在 PowerShell 用 `& '你的 Python 解释器绝对路径' run.py --help`。

基础配置检查会打印分件数量。阶段 A 使用配置中 `phase_a.part` 指定的左扶手和两档绝对面数。完整的八件资产供阶段 B、C 继续使用。

素材和输出路径都相对于项目根目录。阶段 C 正式运行读取先导生成的 `formal_config.json`。可通过新的先导运行生成另一套配置。

## 复跑阶段 A

现有项目环境位于 `.venv`。在新工作目录可先创建同名环境并安装依赖。

```powershell
python -m venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
& .\.venv\Scripts\python.exe run.py probe
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

试跑会为每次执行新建一个运行目录。可用 `--run-id` 指定名称。实验保存两档低模、三视角叠加图、指标表、配置和运行清单。

## 复跑阶段 B

```powershell
& .\.venv\Scripts\python.exe run.py stage-b
```

给四组部件各生成四档，保存穷举分布、实际面数与修复记录、投影一致性、装配接触和搜索日志。本阶段的临时权重与搜索上限单列在 `phase_b` 配置。

## 复跑搜索消融与阶段 C

```powershell
& .\.venv\Scripts\python.exe run.py replay-b-search --baseline-run stage-b-chair
& .\.venv\Scripts\python.exe run.py stage-c-pilot --run-id another-c-pilot
& .\.venv\Scripts\python.exe run.py stage-c --config runs/another-c-pilot/formal_config.json
```

搜索消融只读原阶段 B 候选与穷举分数。阶段 C 先导以独立样本和种子校准权重与评估次数，正式运行会校验冻结协议、资产哈希和实际候选面数。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| `run.py` | 命令行入口，提供配置检查、分阶段实验和搜索消融 |
| `zminify/` | 网格、组合评分、候选、搜索和试跑调度 |
| `configs/` | 可复制的实验配置样例 |
| `data/chair/` | 椅子的独立分件和资产说明 |
| `scripts/` | Blender 整椅资产和课程报告的生成脚本 |
| `tests/` | 配置、网格、投影和评分的自动化测试 |
| `runs/` | 分别保存每次实验的配置、日志、指标、网格和图片 |
| `docs/` | 设计、协议、验证和报告文档 |

## 项目文档

| 文档 | 用途 |
| --- | --- |
| [系统架构](docs/architecture.md) | 数据流、模块职责、候选准备、适应度和搜索算子 |
| [数据契约](docs/data-contract.md) | 分件标识、坐标、配置字段、缓存和结果文件 |
| [实验协议](docs/experiment-protocol.md) | 先导校准、对照方式、评估预算和统计口径 |
| [验证方案](docs/validation.md) | 可手算的测试、端到端验收和复核方式 |
| [实施路线](docs/implementation-plan.md) | 阶段 A、B、C 的开发顺序和验收条件 |
| [课程报告提纲](docs/report-outline.md) | 章节安排、图表和应填写的真实证据 |
| [阶段 C 实验结果](docs/stage-c-results.md) | 阶段 B 停滞诊断、先导校准、正式结果与适用范围 |
| [遗传算法课程报告](docs/学号-姓名-遗传算法小作业.docx) | 含公式、图表、消融结果和复现步骤的可编辑 Word 报告 |

可使用归档实验结果重新生成报告。报告生成脚本需要额外安装 `python-docx==1.2.0`。

```powershell
& .\.venv\Scripts\python.exe scripts/build_report.py
```

## 许可证

本项目的源码、原创资产、实验产物及文档采用 [MIT License](LICENSE)。依赖库各自适用其上游许可证。
