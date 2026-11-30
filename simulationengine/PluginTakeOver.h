#pragma once
/*****************************************************************//**
 * @file   PluginTakeOver.h
 * @brief  用于在仿真过程中使用插件接管仿真函数 
 * 
 * @author GuoTianyi
 * @date   2023.12.29
 *********************************************************************/

namespace SimPlugin
{
	/**
	 * @brief 开启接管行为.
	 */
	void EnablePluginTakeOver();

	/**
	 * @brief 关闭接管行为.
	 */
	void UnenablePluginTakeOver();

	/**
	 * @brief 获取当前接管是否开启.
	 * @return 如果接管开启返回true
	 */
	bool GetPluginTakeOverState();

	/**
	 * @brief 接管产生车辆的逻辑.
	 * @param [in] link_id 源点所在LinkID
	 * @param [in] origin_id 源点的ID (目前的引擎逻辑里源点其实是没有ID的, 这里直接使用全局数组的index)
	 * @param [in] cell_id 源点所在的CellID (目前引擎逻辑源点所在Cell一定为0)
	 * @return 是否运行成功
	 */
	bool TakeOverProduceVeh(int origin_link_id, int origin_id, int origin_cell_id);


	/**
	 * @brief 接管跟驰模型的逻辑 [!应该传入VehID 然后用对外提供的API来获取各种信息 之后再改].
	 * @param [in] cur_cell_id 当前车所在CellID
	 * @param [in] cur_speed 当前车的速度
	 * @param [in] front_cell_id 前车的CellID
	 * @param [in] front_speed 前车的速度
	 * @param [in] max_speed 当前车道的限速
	 * @param [out] new_cell_id 新位置
	 * @param [out] new_speed 新速度
	 * @return 是否运行成功
	 */
	bool TakeOverCarFollowing(int cur_cell_id, double cur_speed, int front_cell_id, double front_speed, double max_speed, int& new_cell_id, double& new_speed);

	/**
	 * @brief 接管换道模型 [!换道模式是在跟驰算法计算后再计算的].
	 * @param [in] link_id 当前车所在LinkID
	 * @param [in] change_to_lane_id 要切换到的LaneID
	 * @param [in] cur_cell_id 当前车所在CellID	[未应用跟驰结果前]
	 * @param [in] cur_speed 当前车的速度			[未应用跟驰结果前]
	 * @param [in] cf_cell_id 跟驰算法计算出的新CellID
	 * @param [in] cf_speed 跟驰算法计算出的新速度
	 * @param [out] new_speed 新速度
	 */
	bool TakeOverChangeLane(int link_id, int change_to_lane_id, int cur_cell_id, double cur_speed, int cf_cell_id, double cf_speed, double& new_speed);
}


