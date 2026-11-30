#pragma once
/*****************************************************************//**
 * @file   PluginApi.h
 * @brief  用于导出一个模块提供给插件获取上下文等信息使用
 *
 * @author GuoTianyi
 * @date   2023.12.28
 *********************************************************************/

#include <string>
#include <vector>

void spLog(std::string log_text, int level = 2);

/**
 * @brief 判断在目标Lane上是否还有空余的Cell.
 * @param link_id 源点所在LinkID
 * @param lane_id 要判断的LaneID
 * @param cell_id 源点所在CellID
 * @return 存在空余的返回true
 */
bool spHaveSpaceInTargetLane(int link_id, int lane_id, int cell_id = 0);

/**
 * @brief 从源点处获取一个随机的LaneID.
 * @param link_id LinkID
 * @param OriginID Link上的源点ID
 * @return if all lane are occupied, return -1;
 */
int spGetRandomLaneID(int link_id, int origin_id);

/**
 * @brief 根据设置的(或者OD矩阵随机获取)一条终点Link来得到一个最短路径.
 * @param start_id 起始LinkID
 * @param end_id 终点LinkID
 * @param origin_id 源点ID
 * @param end_od 是否从OD配置中获取终点信息 (如果此为true则将忽略end_id的值, 且会采用origin_id的值)
 * @return 从起点到终点的经过的每一条Link的ID
 */
std::vector<int> spGetShortestPath(int start_id, int end_id, int origin_id = -1, bool end_od = false);

/**
 * @brief 根据OD xml配置判断是否到达了生成车辆的间隔.
 * @param link_id 源点所在LinkID
 * @param lane_id 源点所在LaneID
 * @param cell_id 源点所在CellID 没用到 暂且保留
 * @return 如果到达则返回true
 */
bool spDeterVehGenInterval(int link_id, int origin_id, int cell_id = 0);




