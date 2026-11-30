#pragma once
/*****************************************************************//** 
 * @file	Plugin.h
 * @brief	此模块用于以插件的形式调用模型 (C++与python进行上下文交互)
 * @version 1.0
 * 
 * @author	GuoTianyi
 * @date	2023.12.26
 *********************************************************************/

#include <map>
#include <string>
#include <vector>

// boost头文件 
#include <boost/optional.hpp>

namespace SimPlugin
{
	struct PLUGININFO
	{
		enum CONTROLTYPE
		{
			kProduceVeh = 0,
			kLinkRun,
			kCrossRun,
			kControllerRun,
			kCarFollowing,
			kCarChangeLane
		};

		struct CONTROLVALUE
		{
			std::string call;							//要调用的函数名 
			int	frequency;								//插件调用频率 0为自动调用 
			bool enable;								//是否开启此接管行为 
		};

		std::string	name;								//插件名称 
		std::map<CONTROLTYPE, CONTROLVALUE>	control;	//接管哪个行为<接管类型:配置> 
		std::string file;								//插件脚本路径 
		bool enable_main;								//插件总开关 
		std::string module_name;						//模块名称(import名称) 
		std::string self_file_name;						//插件描述文件的名字 (不包含后缀名) 
	};

	/**
	 * @brief 获取是否开启了插件环境.
	 * @return 开启了返回true
	 */
	bool GetSimPluginEnvState();

	/**
	 * @brief 启动插件环境.
	 * @param py_home python311路径
	 * @param plugin_dir 插件文件存放路径
	 * @return 是否启动成功
	 */
	bool StartSimPluginEnv(std::string py_home, std::string plugin_dir = ".\\simplugins");

	/**
	 * @brief 停止Python插件环境.
	 */
	void ShutdownSimPluginEnv();

	/**
	 * @brief 初始化插件目录下所有的插件信息(*.json).
	 * @return 返回加载成功的插件数量
	 */
	int InitSimPluginAll();
	
	/**
	 * @brief 允许C多线程 此函数必须由主线程调用.
	 */
	void EnableMutliThreads();

	/**
	 * @brief 结束允许C多线程 此函数必须由主线程调用.
	 */
	void EndEnableMutliThreads();

	/**
	 * @brief 根据 插件描述文件名/执行文件路径/插件名称 获取插件信息.
	 * @param [in] name_path 文件路径/插件名称
	 * @param [out] plugin_info 插件信息
	 * @return 返回PLUGININFO的引用
	 */
	boost::optional<PLUGININFO&> GetPluginInfo(std::string name_path);

	/**
	 * @brief 根据 接管行为 获取插件信息.
	 * @return 未找到则返回未赋值的结构体
	 */
	std::vector<PLUGININFO> GetPluginInfos(PLUGININFO::CONTROLTYPE type);

	/**
	 * @brief 获取插件数量.
	 */
	int GetPluginNum();

	/**
	 * @brief 安装插件.
	 * @param file_path 插件描述文件路径
	 * @param import_in_mem 是否同时import到内存中
	 * @return 是否安装成功
	 */
	bool InstallPlugin(std::string file_path, bool import_in_mem = false);

	/**
	 * @brief 卸载插件.
	 * @param 根据 插件描述文件名/执行脚本路径/插件名称 卸载插件
	 * @param 是否从本地删除插件文件
	 * @return 剩余的插件数量
	 */
	int UnInstallPlugin(std::string name_path, bool del_local = false);

	/**
	 * @brief 设置当前control的主插件.
	 * @param control 接管行为类型
	 * @param name_path 说明文件名/执行文件路径/插件名称
	 * @return 是否设置成功
	 */
	bool SetMainPlugin(PLUGININFO::CONTROLTYPE type, std::string name_path);

	/**
	 * @brief 获取当前设置的type接管行为的插件信息.
	 * @param [in] type 接管行为类型
	 * @return 返回PLUGININFO的引用
	 */
	boost::optional<PLUGININFO&> GetMainPlugin(PLUGININFO::CONTROLTYPE type);

	/**
	 * @brief 调用插件模块的执行函数.
	 * @param module_name 插件的模块名
	 * @param call_name 要调用的函数名称
	 * @param arg 调用参数 必须为文本
	 * @param result 插件执行函数的返回结果 必须为文本
	 * @return 是否调用成功
	 */
	bool RunPluginCall(std::string module_name, std::string call_name, std::string arg, std::string& result);

	/**
	 * @brief 调用设置好的主插件.
	 * @param control 接管类型
	 * @param arg 调用参数 必须为文本
	 * @param result 插件执行函数的返回结果 必须为文本
	 * @return 是否调用成功
	 */
	bool RunPluginMain(PLUGININFO::CONTROLTYPE type, std::string arg, std::string& result);

	/**
	 * @brief 检测是否存在Python环境.
	 * @return 存在返回true
	 */
	bool CheckPythonEnv();

	/**
	 * @brief 检测Python目录下是否存在python311.dll.
	 * @return 存在返回true
	 */
	bool CheckPython311Env();

	/**
	 * @brief 获取本地安装的Python路径.
	 * @return 失败返回空文本
	 */
	std::string GetLocalPythonPath();

}
