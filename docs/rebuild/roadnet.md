# 路网交换与 Agent 生成规范

智能沙盘将路网、实验参数和运行产物分别记录。路网描述几何和拓扑，实验方案绑定路网并设置 OD、流量、信号、随机种子等参数。模型提供可编辑的候选方案，校验器检查结构，仿真引擎验证实际可运行性。

## 导入与生成入口

| 输入 | 当前入口 | 验收范围 |
| --- | --- | --- |
| 旧版教学路网 XML | `python tools/legacy_roadnet.py "MAP.xml"` | 返回节点、路径、定向路段及对象数量。原 XML 保留原样。 |
| RoadMakerGraph 保存文件 | 同一检查入口，按内容识别 `<Data>` | 原安装说明确认可上传至旧系统。安装目录只包含空的 `test.txt`，需要实际从绘图工具保存的文件完成端到端验证。 |
| TXT 中封装旧路网 XML | `python tools/legacy_roadnet.py "MAP.txt"` | 同一 XML 合约。其他 TXT 需要按来源确定字段、分隔符及坐标规则。 |
| Agent 输出的路网 JSON | `python tools/roadnet.py MAP.json --output SCENARIO_DIR` | 校验 1.0 profile 并生成 `road.xml`、`od.xml` 和 `manifest.json`。 |
| 已按 1.0 JSON 字段组织的 WGS84 候选路网 | `python tools/project_roadnet.py MAP.json --anchor LONGITUDE LATITUDE --output LOCAL.json` | 依赖 pyproj，在锚点 3 km 内投影到本地米制坐标，再走同一 profile 校验。 |
| 官网截取的原始 XML、OSM、SUMO 或表格 TXT | 待实现来源适配器 | 适配器需声明原始格式、坐标参考系、通行方向和车道推导规则，保留原始对象 ID、数据来源及推断记录。 |

## 兼容 XML

根元素为 `<Data>`。当前检查器面向约定明确的原生数组索引结构。

| XML 对象 | 检查内容 |
| --- | --- |
| `MarginalPoint`、`Cross` | 类型分别为 `M`、`C`。`Object_ID` 在各自类型中从 0 递增，`x`、`y` 保存原坐标。`Cross_Id` 是源文件中的另一字段，关联端点时使用 `Object_ID`。 |
| `Baseline` | `Path_ID` 从 0 递增。`Points` 是逗号分隔的整数 `x y`，允许一个末尾逗号。坐标数匹配 `Point_Count`，至少有两个不同点。 |
| `Link` | `Object_ID` 从 0 递增。`Link_Start`、`Link_End` 引用已有 `Object_Type` 和 `Object_ID`。`Path_ID` 引用已存在的路径，两个方向可以共享路径。`Lane_Number` 为 1 至 5，`Is_Curve` 为 0 或 1，`Limited_Speed` 为正整数原始值。 |
| `Lane` | 显式记录若存在，由 `Link_ID`、`Lane_ID` 唯一标识，三个转向字段各为 0 或 1。 |
| `Controller` | 显式 `Cross_ID` 若存在，引用 `Cross/Object_ID`。每个控制器的 `Phase_ID` 从 0 递增，`Phase_Number` 匹配实际相位记录，最多 6 相位。相位中的 A/B 接近路段编号引用 `Link/Object_ID`，允许 -4 至 -1 的旧版负值标记。 |

检查器接受最多 4 MiB 文件体，支持 UTF-8、UTF-16，以及在 XML 声明中指定的 GB2312、GBK、GB18030 和 CP936。检查器拒绝 DTD，并限制边界节点、交叉口、基线、定向路段数分别为 50、200、200、400。输出 `nodes`、`baselines`、`links` 与 `counts`，供导入预览使用。渲染反向路段时应从源端点和终点确定方向，共享 `Baseline` 的点序仅表示源文件坐标顺序。

XML 可能携带旧版绘图或历史仿真专用字段。导入时保留原文件，避免预览 JSON 丢失内容。原坐标和限速值保留旧版语义，米制换算需要地图的比例信息。通过结构检查后，仍需配套 OD 和信号设置运行验证。现有引擎从 OD 文件读取信号交叉口编号和配时，并按顺序关联道路 XML 的 `Controller` 相位记录。

## Agent 输出合约 1.0

模型根据用户描述和讨论结果提交 JSON 候选。原始地图识别、投影信息与人工确认记录应由调用方随候选方案保存。候选应使用现有编译器的精确字段，属性名区分大小写。

| 字段 | 合约 |
| --- | --- |
| `schema_version` | 固定 `"1.0"`。 |
| `profile` | 下表所列之一，由目标拓扑决定。 |
| `coordinates` | 固定 `{"crs":"local_cartesian","unit":"m","x_axis":"east","y_axis":"north"}`。 |
| `nodes[]` | 每项为 `id`、`kind`、`x`、`y`。`kind` 为 `boundary` 或 `junction`，坐标用本地平面米。 |
| `edges[]` | 每项为 `id`、`source`、`target`、`direction`、`lanes`、`length_m`、`speed_mps`。`source`、`target` 引用节点，`direction` 固定为 `source_to_target`。双向道路以两个定向边表示。 |
| `demands[]` | 每项为 `origin_edge`、`destination_edge`、`vehicles_per_minute`。边引用必须存在，并满足 profile 的出入口和需求规则。 |

ID 使用字母开头的 ASCII 字母、数字、`_` 或 `-`，最长 64 字符。各对象数组内 ID 独立且唯一。`length_m` 与端点距离一致，长度和速度采用整数。具体拒绝条件见 `tools/roadnet.py`，参考样例位于 `tests/roadnet/`。

| Profile | 适用拓扑 | 示例 |
| --- | --- | --- |
| `legacy-f-straight-v1` | 单车道单向正东直路，200 至 4,000 m，正需求 1 至 120 辆/分钟。 | `basic.json` |
| `legacy-f-cardinal-v1` | 一个四臂交叉口或两个直接相连的四臂交叉口，所有接入边采用正交轴线。 | `junction.json`、`corridor.json` |
| `legacy-f-metered-ramp-v1` | 一个三臂匝道拓扑，西、东和西南接入，有正需求的流统一走东出口。 | `ramp.json` |
| `legacy-f-mixed-v1` | 计量匝道连接到其正东侧的四臂城市路口。 | `mixed.json` |

后三种 profile 采用双向、每方向三车道，每段 200 至 2,000 m，每个边界入口一个需求项，范围 0 至 60 辆/分钟，至少有一个正需求项。所有 profile 允许 1 至 40 m/s 整数限速，当前配置约定 `Meter_Per_Cell=1`、`Pixel_Per_Cell=1`、每步 1 秒。

Agent 应先让用户确认地图范围、拓扑、通行方向和会影响实验结论的参数。涉及真实道路时，缺失的车道、限速、转向、信号和坐标元数据需要明确标注，并在方案讨论中保留确认入口。用户请求超出 1.0 能力时，返回实际布局与 profile 的不匹配项并保留原意。生成后使用校验结果回到讨论流程，用户确认后再编译及启动仿真。

## 已验证的旧版样本

来源是 `D:\交通仿真教学系统2.0\teaching-api\src\main\resources\teaching-maps`。六张随旧系统发布的路网均通过结构检查。

| 样本 | 交叉口 | 定向路段 | Lane 记录 | 控制器 |
| --- | ---: | ---: | ---: | ---: |
| `single-intersection-four-lane-v1.xml` | 1 | 8 | 32 | 1 |
| `three-intersection-corridor-four-lane-v1.xml` | 3 | 20 | 80 | 3 |
| `six-intersection-two-lane-v1.xml` | 6 | 34 | 68 | 6 |
| `six-intersection-four-lane-v2.xml` | 6 | 34 | 136 | 6 |
| `nine-intersection-mixed-lane-v1.xml` | 9 | 42 | 134 | 9 |
| `junctions-and-roundabout-four-lane-v1.xml` | 4 | 26 | 104 | 3 |

此外，当前仓库的基本直路与信号交叉口 XML 通过同一检查。回归测试命令为 `python -m unittest discover -s tests/roadnet`。
