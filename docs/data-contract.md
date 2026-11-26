# 数据契约

本页定义输入、缓存和运行产物之间的约定。配置样例见 [`configs/chair.example.json`](../configs/chair.example.json)。`python run.py check-config` 校验结构版本、三角面预算、坐标约定和八个不重复的 `.ply` 路径，`--require-assets` 额外检查文件是否存在。`python run.py probe` 与 `python run.py stage-b` 使用同一份配置执行各自的试跑。

## 资产与固定实体顺序

输入为一把预先分件、已经三角化的椅子。八个 `.ply` 导出时保留共同世界坐标和尺度，`+Z` 向上、`+Y` 朝椅子正前方。左右以前向约定下的椅子本身为准。每个文件至少包含顶点位置和三角索引。推荐使用原本独立成形且装配到一起的实体，入库前检查每件网格和各连接处，记录资产来源、使用许可和导出操作。

| 索引 | 配置键 | 实体 |
| --- | --- | --- |
| 0 | `back` | 椅背 |
| 1 | `seat` | 座面 |
| 2 | `arm_left` | 左扶手 |
| 3 | `arm_right` | 右扶手 |
| 4 | `leg_front_left` | 左前腿 |
| 5 | `leg_front_right` | 右前腿 |
| 6 | `leg_rear_left` | 左后腿 |
| 7 | `leg_rear_right` | 右后腿 |

正式染色体按表中顺序存八个档位索引。代码显式使用这份顺序，JSON 的键排列可自由调整。阶段 B 将同一批实体映射为 `back`、`seat`、`arms`、`legs` 四组，每组四档。同组实体选同一档位，组成本为各实体实际面数之和，组掩码为各实体掩码的并集，组误差贡献为各实体加权误差的和。

## 配置

JSON 用 UTF-8。配置中的模型和输出相对路径都从项目根目录解析。不同运行记录其解析后的有效配置，以便复查或重跑。

| 字段 | 类型和用途 |
| --- | --- |
| `schema_version` | 配置结构版本，当前样例为 `1` |
| `asset.id` | 资产标识，用于运行记录 |
| `asset.parts` | 上表八个实体键到 `.ply` 路径的映射 |
| `asset.front_axis`、`asset.up_axis` | 当前约定分别为 `+Y` 和 `+Z` |
| `phase_a.part`、`phase_a.target_triangles` | 阶段 A 在固定资产中选择的实体和绝对请求面数，默认 `arm_left` 和 `[400, 80]` |
| `phase_b.candidate_factors`、`phase_b.surface_weight` | 验收用四档倍率与临时复合目标权重，当前为 `[0.60, 0.80, 1.0, 1.40]` 和 `10.0` |
| `phase_b.unique_evaluation_budget`、`phase_b.max_submissions` | 阶段 B 每个种子的不同可行评分预算与总提交上限，当前为 64 和 2,048 |
| `phase_c.pilot_seed`、`phase_c.pilot_sample_size`、`phase_c.pilot_search_seeds` | 权重量级抽样参数和独立的先导搜索种子 |
| `phase_c.search` | 正式复用的增强算子参数和先导试跑上限 |
| `phase_c.frozen` | 先导生成的正式权重、评估与提交上限、资产和面数指纹、冻结协议摘要 |
| `triangle_budget` | 正整数，正式实验为 `2000`，作用于实际三角面总数 |
| `candidate_factors` | 相对于统一保留比例 $r_0$ 的请求倍率，正式样例为 `[0.45, 0.65, 0.85, 1.0, 1.25, 1.5]` |
| `views.search_resolution`、`views.review_resolution` | 正方形像素网格边长，分别为 `512` 和 `1024` |
| `views.search` | 三个搜索视角按固定顺序存放，每项包含 `id`、`azimuth_deg`、`elevation_deg` |
| `views.holdout` | 预先固定的后斜视角，字段同搜索视角，用于最终复核 |
| `surface.samples_per_mesh`、`surface.seed` | 每个网格的表面采样数和采样种子 |
| `fitness.surface_weight` | 初始方案预留字段。阶段 C 读取 `phase_c.frozen.surface_weight` |
| `search.unique_evaluation_budget`、`search.max_submissions` | 初始方案预留字段。阶段 B 使用 `phase_b`，阶段 C 使用 `phase_c.frozen` 内的相应限制 |
| `search.seeds` | 正式运行的随机种子列表，`[0, 1, 2, 3, 4]` |
| `search.population_size`、`search.tournament_size`、`search.elite_count` | GA 种群规模、锦标赛抽样数和精英人数 |
| `search.crossover_probability`、`search.mutation_probability` | 范围为 `[0, 1]` 的概率，应用于子代构造 |
| `output_dir` | 运行目录的项目相对路径 |

方位角从 `+Y` 正面朝 `+X` 转，仰角向上为正。搜索视角固定为正面 `(0, 0)`、右侧 `(90, 0)`、前斜 `(45, 20)`，角度单位为度。三个搜索视角等权。复核保持各搜索视角的相机位置和画幅，提高像素分辨率，并单列后斜视角结果。

## 候选表与剪影缓存

`candidates.json` 记录资产、实验阶段、实体顺序、统一比例 $r_0$、输入文件校验值、归一化参数和候选条目。每条候选包含 `entity_id`、`level`、`requested_triangles`、`actual_triangles`、`mesh_path`、`surface_error`、`is_uniform_baseline_level`。`mesh_path` 相对于本次运行目录。整椅包围盒中心、对角线和每个实体的原始面数、原始面积、面积权重随候选表保存。

正式实验每件实体的档位编号从 `0` 到 `5`，实际面数为严格升序的正整数。统一比例基线的八个档位索引由标记提取。组合面数从 `actual_triangles` 计算，回读输出网格后再核对一次。表面误差在归一化坐标中计算，数值表示相当于原椅对角线的比例。例如 `0.001` 对应 `0.1%`。

`silhouettes.npz` 保存布尔数组，`True` 表示投射光线命中任意表面。正式实验的 `reference_masks` 形状为 `(3, 512, 512)`，`candidate_masks` 形状为 `(8, 6, 3, 512, 512)`，各轴依次为实体、档位、视角、行、列。视角顺序与配置一致。运行记录保存相机画幅、方向、分辨率和候选顺序。资产、候选、相机或分辨率变化时，依赖这些参数的缓存重新生成。

## 运行目录与指标

| 产物 | 内容 |
| --- | --- |
| `run_config.json` | 本次运行冻结的有效配置 |
| `run_manifest.json` | 资产与候选标识、坐标变换、相机参数、软件版本和各准备步骤耗时 |
| `search_trace.csv` | 方法、种子、提交序号、代数、修复前后染色体与实际面数、已修复标记、缓存命中标记、累计不同可行评分数、当前与历史最优适应度 |
| `search_summary.csv` | 各方法和种子的最终提交数、不同可行评分数、停止原因、耗时和历史最优结果 |
| `metrics.csv` | 方法与种子、实际总面数、搜索三视角和各自分辨率的 IoU、后斜 IoU、整椅双向表面距离、原扶手到整椅低模的距离 |
| `allocations.csv` | 有明确部件对应的方案逐件面数和相对于统一比例方案的差值 |
| `meshes/` | 使用原始坐标导出的最终低模 `.ply` |
| `figures/` | 搜索曲线、漏缺与溢出掩码对比、固定视角与区域的线框图 |

阶段 A 写出 `run_config.json`、`run_manifest.json`、`metrics.csv`、`meshes/` 和 `figures/silhouette_overlay.png`。表内按请求面数记录回读实际面数、每个视角 IoU、相对原扶手包围盒对角线的双向表面误差、原坐标距离及各步骤耗时。

阶段 B 的 `exhaustive.csv` 保存全部 256 个染色体的实际面数、可行性及修复结果，仅为可行项写评分。组级 `candidate_masks` 形状为 `(4, 4, 3, 512, 512)`。所有组合的直接投影核对见 `or_consistency.csv`，同评分次数的 GA 与随机搜索比较见 `search_common_prefix.csv`。预定装配接触的各档配对见 `assembly_level_pairs.csv`，最低档与统一比例分配见 `allocations.csv`。

阶段 C 的先导目录保存 `formal_config.json`、`pilot_manifest.json`、抽样与试跑记录。正式目录包括 `search_efficiency.csv` 和同评估次数快照。正交缓存按八实体排列，形状为 `(8, 6, 3, 512, 512)`。输出网格分为 48 个候选与 4 个最终代表网格。

搜索提交日志允许记录修复前的超预算组合。进入适应度评分、计入有效预算和进入最终结果的组合都需满足实际面数上限。重复组合增加提交数，命中当前运行的缓存时保留既有有效评分计数。各次运行同时记录最终提交数、不同可行评分数、停止原因和耗时。共同结果表记录各方法实际面数，便于核查预算利用差异。

系统各阶段见[系统架构](architecture.md)，正式比较口径见[实验方案](experiment-protocol.md)，数据与结果的通过标准见[验证方案](validation.md)。
