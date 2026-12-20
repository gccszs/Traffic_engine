# 真实高速路主线截取与 SUMO 联调

此工具独立于原生 SimEngPI 工作台。复用 Traffic_engine 的 osm_roadnet.selection、osm_neighborhood.read_extract 和 neighborhood。指定矩形及起讫道路后，只搜索允许直行的有向 motorway 主线，编译为 SUMO 路网并运行三组同来车仿真。不会启动原工作台、修改已有任务或共用其服务端口。

## 复现旧金山 Central Freeway 示例

使用 Python 3.12、SUMO 1.28.0 和同版 traci、sumolib。绘图另需 Matplotlib 3.9.2、NumPy 1.26.4、宋体和 Times New Roman。Windows 测试环境使用 SUMO 的 bin 目录和 Python 包，不依赖系统安装的 SUMO_HOME。建议用独立环境。以下命令在仓库根目录执行。

```powershell
python -m pip install eclipse-sumo==1.28.0 traci==1.28.0 sumolib==1.28.0 matplotlib==3.9.2 numpy==1.26.4
python tools/real_corridor/test_corridor.py
python tools/real_corridor/corridor.py --out build/central01 --gui
python tools/real_corridor/replay.py build/central01 build/central01-view
```

打开 build/central01-view/index.html 即可离线回放。页面由仿真 FCD 轨迹和指令重建，非实时运行窗口。滑块按完成的仿真步编号计时，FCD 起始时间标签比步末时钟小 1 s。首次分歧处可逐步核对发令后上限与刚结束一步的平均实速。图 5-5 使用 TraCI 在该时刻请求的 SUMO-GUI 帧，原始截图保存在 forecast 目录。其余图形由代码生成。

- bin 目录须能找到 sumo、sumo-gui 和 netconvert。若设置了 SUMO_HOME，应指向有效的安装根目录。Windows 上建议使用英文路径。无桌面时去掉 --gui 可以运行控制与核验，无法生成本例的实拍图和四图报告。
- 默认下载 [OSM API 地图](https://api.openstreetmap.org/api/0.6/map?bbox=-122.426,37.765,-122.405,37.774)。数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 ODbL 提供。地图会更新。精确重跑请传入已归档的 `--osm path/to/source.osm`，本次示例文件的 SHA-256 为 `051f293ff83cda1154878f5b349e3005626cf1443bc687dae1589351af777855`。原始地图和运行产物不在仓库中。
- 选区默认 `--bbox=-122.421,37.767,-122.4074,37.771 --start 27167768 --end 1520221792 --seed 723`。bbox 顺序为西、南、东、北，经纬度制。默认底图仅覆盖本例。替换区域需自备覆盖选区的本地 OSM XML。起讫 way 必须唯一，车道与速度标签须可读，所选路径应有一处车道数减少，上游速度高于 60 km/h。固定图版与回放针对本例的五段走廊。运行目录必须是新目录。
- 连接依据允许的道路间直行关系推断。无明确方向的车道允许直行，右分流专用车道不接下游主线。变宽处用保持顺序的车道配对。未模拟支路需求，未现场核查每条连接。不得用于实际交通控制。
- 每分钟从已发车计数估计下一分钟流量。使用末值加最近差分，增量截断为 ±8 辆，结果下限为零。阈值为每分钟 42 辆。实时与只记录两组按实测发令，预报组额外允许预报超线触发 60 km/h 上限。历史不足时按实时规则执行。仅验证接口，未使用外部训练模型或实测出行需求。
- protocol.json 保存参数和种子，traffic.rou.xml 为共用来车表。path.json、connections.xml 和 corridor.net.xml 可复查道路及车道。各组保存命令、日志、逐秒状态、决策、受控段车辆允许速度、轨迹和到达记录。sha256.json 可检验原始文件完整性。发生错误保留失败目录。打开 base.sumocfg 可检查无动态控制的基础场景，完整控制需运行 Python 驱动。
- 验收包括出口清空、碰撞与传送计数、只记录组与实时组逐帧状态一致、预报组首次动作分歧前的历史一致，以及三条车道的写入回读。仿真输出只作工程联调，通行时间与预测准确性需要独立评价。
