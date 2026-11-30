#pragma once
/*****************************************************************//**
 * @file   OpeHandle.h
 * @brief  此文件用于封装用户请求的操作, 例如新增车辆等
 * 
 * @author GuoTianyi
 * @date   2024.1.16
 *********************************************************************/

#include <string>

namespace SimOpe
{
	bool IsBlocked();
	/**
	 * @brief 尝试阻塞当前的操作.
	 */
	void TryBlockCurrentFlow();

	/**
	 * @brief 设置为阻塞状态.
	 */
	void SetBlockState();

	/**
	 * @brief 取消阻塞状态.
	 */
	void UnsetBlockState();

	/**
	 * @brief 设置路网文件的路径.
	 */
	void SetMapFile(std::string map_file_path);

	/**
	 * @brief 设置OD配置文件的路径.
	 */
	void SetODFile(std::string od_cfg_path);

	/**
	 * @brief 初始化仿真环境 (路网等).
	 * @return 已经初始化了则返回false
	 */
	bool InitSimEnv();

	/**
	 * @brief 修改车辆的属性.
	 * @param veh_id 车辆ID
	 * @param attr_name 属性名
	 * @param value 属性值
	 * @return 是否修改成功
	 */
	bool ChangeVehAttr(int veh_id, std::string attr_name, std::string value);

	/**
	 * @brief 移动车辆的位置.
	 * @param veh_id 车辆ID
	 * @param link_id 要移动到的link id
	 * @param lane_id 要移动到的lane id
	 * @param cell_id 要移动到的cell_id
	 * @param recal_route 是否要重新计算路由 (1:重新计算 2:不重新计算 3:如果移动到同一条link则不重新计算 如果移动到不同的link则重新计算)
	 * @return 是否移动成功
	 */
	bool MoveVehPosition(int veh_id, int link_id, int lane_id, int cell_id, int recal_route = true);

	/**
	 * @brief 移动车辆的位置.
	 * @param veh_id 车辆ID
	 * @param x_pos 要移动到的x坐标
	 * @param y_pos 要移动到的y坐标
	 * @param recal_route 是否要重新计算路由 (1:重新计算 2:不重新计算 3:如果移动到同一条link则不重新计算 如果移动到不同的link则重新计算)
	 * @return 是否移动成功
	 */
	bool MoveVehPosition(int veh_id, int x_pos, int y_pos, int recal_route = true);

	/**
	 * @brief 将单机模式的命令字符串转成需要的json字符串.
	 * @param input_cmd 输入的命令 例如setroad test.xml
	 * @return json字符串
	 */
	std::string Offline2OnlineOpe(std::string input_cmd);

	/**
	 * @brief 清理所有需要清理的环境 (退出前调用一次).
	 */
	void ClearSimOpeEnv();

}
