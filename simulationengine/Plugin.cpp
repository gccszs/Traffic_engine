#include "Plugin.h"

#ifndef _WINDLL

#include <Windows.h>
#include <iostream>
#include <sstream>
#include <fstream>
#include <algorithm>
#include <memory>

#include "BLog.h"
#include "Utils.h"

// C++20是支持filesystem的
// 但既然项目依赖了boost就使用boost的filesystem了
#include <boost/filesystem.hpp> 

// 用于json相关
#include <boost/json.hpp>

// 用于嵌入python解释器
#include <pybind11/embed.h>

//用于测试path
//#include <pybind11/stl.h> 

namespace SimPlugin
{	
	// 将json中代表control type的字符串转为enum
	int GetControlTypeEnum(std::string type)
	{
		if (type == "pv")
			return PLUGININFO::CONTROLTYPE::kProduceVeh;
		if (type == "cf")
			return PLUGININFO::CONTROLTYPE::kCarFollowing;
		if (type == "cl")
			return PLUGININFO::CONTROLTYPE::kCarChangeLane;
		if (type == "lr")
			return PLUGININFO::CONTROLTYPE::kLinkRun;
		if (type == "cr")
			return PLUGININFO::CONTROLTYPE::kCrossRun;
		if (type == "cu")
			return PLUGININFO::CONTROLTYPE::kControllerRun;
		return -1;
	}

	// 将代表control type的常量转为json中的key
	std::string ConvertControlType(PLUGININFO::CONTROLTYPE type)
	{
		std::string json_str;
		switch (type)
		{
		case SimPlugin::PLUGININFO::kProduceVeh:
			json_str = "pv";
			break;
		case SimPlugin::PLUGININFO::kCarFollowing:
			json_str = "cf";
			break;
		case SimPlugin::PLUGININFO::kCarChangeLane:
			json_str = "cl";
			break;
		case SimPlugin::PLUGININFO::kLinkRun:
			json_str = "lr";
			break;
		case SimPlugin::PLUGININFO::kCrossRun:
			json_str = "cr";
			break;
		case SimPlugin::PLUGININFO::kControllerRun:
			json_str = "cu";
			break;
		default:
			break;
		}
		return json_str;
	}

	// 序列化结构体为JSON
	void tag_invoke(boost::json::value_from_tag, boost::json::value& jv, PLUGININFO const& c) {
		auto& jo = jv.emplace_object();
		jo["name"] = c.name;
		jo["file"] = c.file;
		jo["enable_main"] = c.enable_main;

		boost::json::object control_obj;
		for (auto& ct : c.control)
		{
			boost::json::object tmp_obj;
			tmp_obj["call"] = ct.second.call;
			tmp_obj["frequency"] = ct.second.frequency;
			tmp_obj["enable"] = ct.second.enable;

			std::string json_key_str = ConvertControlType(ct.first);
			if (!json_key_str.empty())
				control_obj[json_key_str] = tmp_obj;
		}
		jo["control"] = control_obj;
	}

	// 反序列化JSON为结构体
	PLUGININFO tag_invoke(boost::json::value_to_tag<PLUGININFO>, boost::json::value const& jv) {
		auto& jo = jv.as_object();
		PLUGININFO ret_info;
		ret_info.name = jo.at("name").as_string().c_str();
		ret_info.file = jo.at("file").as_string().c_str();
		ret_info.enable_main = jo.at("enable_main").as_bool();

		for (auto& it : jo.at("control").as_object())
		{
			std::string it_key = it.key();
			if (it.value().if_object())//value为object时才是正确的
			{
				boost::json::object it_value = it.value().as_object();

				PLUGININFO::CONTROLVALUE tmp_ctrl;
				tmp_ctrl.call = it_value.at("call").as_string().c_str();
				tmp_ctrl.frequency = it_value.at("frequency").as_int64();
				tmp_ctrl.enable = it_value.at("enable").as_bool();

				int enum_key = GetControlTypeEnum(it_key);
				if (enum_key != -1)
				{
					PLUGININFO::CONTROLTYPE t_ = (PLUGININFO::CONTROLTYPE)enum_key;
					ret_info.control[t_] = tmp_ctrl;
				}		
			}
		}

		return ret_info;
	}

	// 将文件路径转为python的import 路径
	std::string FilePathToModulePath(std::string file_path)
	{
		if (file_path.empty()) return std::string();

		std::string module_path = file_path;
		if (file_path[0] == '.') module_path = file_path.substr(2); // 去掉.\\或./
		module_path = module_path.substr(0, module_path.rfind('.'));// 去掉后缀名

		std::replace(module_path.begin(), module_path.end(), '/', '.');
		std::replace(module_path.begin(), module_path.end(), '\\', '.');

		return module_path;
	}

	/******************************以下为插件逻辑的实现***********************************/
	namespace py = pybind11;
	namespace bf = boost::filesystem;

	//Py相关
	std::unique_ptr<py::scoped_interpreter> interpreter;	//Python解释器
	std::string g_plugin_dir;								//插件目录		
	bool g_is_enable_env = false;							//是否启用插件环境
	//用于多线程相关
	std::unique_ptr<py::gil_scoped_release> main_gil_release;

	//用于插件信息
	std::list<SimPlugin::PLUGININFO>				g_plugin_info;
	std::map<PLUGININFO::CONTROLTYPE, std::string>	g_plugin_main;		//主插件信息<接管行为:插件描述文件名>

	bool GetSimPluginEnvState()
	{
		return g_is_enable_env;
	}

	bool StartSimPluginEnv(std::string py_home, std::string plugin_dir)
	{
		try
		{
			PyConfig config;
			PyConfig_InitPythonConfig(&config);
			config.parse_argv = 0;
			config.install_signal_handlers = 0;
			PyStatus status = PyConfig_SetString(&config, &(config.home), SimUtils::Utf8ToUnicode(py_home).c_str());//设置python home
			if (PyStatus_Exception(status) != 0) {
				PyConfig_Clear(&config);
				throw std::runtime_error(PyStatus_IsError(status) != 0 ? status.err_msg
					: "Failed to prepare python config");
			}

			interpreter.reset(new py::scoped_interpreter{ &config });
            PyConfig_Clear(&config);
		}
		catch (const std::exception& e)
		{
			LOG_ERROR("[!] InitErr: " << e.what());
			return false;
		}

		//将插件路径导入python全局路径
		py::module sys = py::module::import("sys");
		sys.attr("path").attr("insert")(1, plugin_dir);
		
		//DEBUG 查看环境变量
		/*
		py::list sys_path = sys.attr("path");
		auto tmp_vec = sys_path.cast<std::vector<std::string>>();
		for (auto &item : tmp_vec) {
			std::cout << item << std::endl;
		}
		*/

		g_plugin_dir = plugin_dir;

		g_is_enable_env = true;

		return true;
	}

	void ShutdownSimPluginEnv()
	{
		interpreter.reset();
		g_is_enable_env = false;
	}

	int InitSimPluginAll()
	{
		if (!g_is_enable_env) return 0;

		int plugin_num = 0;
		bf::path dir_ = g_plugin_dir;
		if (bf::exists(dir_) && bf::is_directory(dir_))
		{
			for (const auto& entry : bf::directory_iterator(dir_))
			{
				if (bf::is_directory(entry)) {
					for (const auto& sub_entry: bf::directory_iterator(entry))
					{
						if (bf::is_regular_file(sub_entry)) //判断是否为.json 不再进行递归深层遍历 
						{
							bf::path file_path = sub_entry.path();
							if (file_path.extension() == ".json")
							{
								if (InstallPlugin(file_path.string()))
								{
									//安装成功, 数量+1
									plugin_num += 1;
									break;//一个目录只允许存在一个插件
								}
							}
						}

					}
				}

			}
		}
		return plugin_num;
	}

	void EnableMutliThreads()
	{
		if (!g_is_enable_env || main_gil_release) return;
		// Initialize pybind11's thread state on the interpreter thread before
		// a worker can acquire the GIL for the first plugin call.
		main_gil_release = std::make_unique<py::gil_scoped_release>();
	}

	void EndEnableMutliThreads()
	{
		main_gil_release.reset();
	}

	boost::optional<PLUGININFO&> GetPluginInfo(std::string name_path)
	{
		for (auto& p_ : g_plugin_info)
		{
			if ((p_.self_file_name == name_path) || (p_.file == name_path) || (p_.name == name_path))
			{
				return boost::optional<PLUGININFO&>(p_);
			}
		}

		return boost::optional<PLUGININFO&>();
	}

	std::vector<PLUGININFO> GetPluginInfos(PLUGININFO::CONTROLTYPE type)
	{
		std::vector<PLUGININFO> ret_p;
		for (auto& p_ : g_plugin_info)
		{
			for (auto& ele : p_.control)
			{
				if (ele.first == type)
				{
					ret_p.push_back(p_);
					break;
				}
			}
		}

		return ret_p;
	}

	int GetPluginNum()
	{
		return g_plugin_info.size();
	}

	bool InstallPlugin(std::string file_path, bool import_in_mem)
	{
		bool install_ok = false;

		std::ifstream ifs(file_path, std::ios::in);
		if (ifs.is_open())
		{
			std::stringstream ss;
			ss << ifs.rdbuf();
			std::string json_txt(ss.str());

			//解析JSON
			boost::json::parse_options opts;
			opts.allow_comments = true;			// 允许注释
			opts.allow_invalid_utf8 = false;	// 不允许UTF8之外的编码格式
			opts.allow_trailing_commas = true;	// 允许多余的逗号

			auto json_obj = boost::json::parse(json_txt, {}, opts);
			if (!json_obj.is_null())
			{
				PLUGININFO pi = boost::json::value_to<PLUGININFO>(json_obj);
				if (!(pi.name.empty()))
				{
					//TODO: 判断file是否存在
					//TODO: 判断插件是否重名

					//获取导入名
					bf::path tmp_path = file_path;
					pi.module_name = FilePathToModulePath(pi.file);
					pi.self_file_name = tmp_path.stem().string();

					g_plugin_info.push_back(pi);// 加入全局链表
					LOG_DEBUG("[#] Find: " << pi.name << " | " << pi.self_file_name << " | " << pi.file << " | " << pi.module_name);
					install_ok = true;

					if (import_in_mem && g_is_enable_env)
					{//加载进内存
						py::module_::import(pi.module_name.c_str());
					}
				}
			}
		}
		ifs.close();

		return install_ok;
	}

	int UnInstallPlugin(std::string name_path, bool del_local)
	{
		if (name_path.empty()) return GetPluginNum();

		auto plugin_ = GetPluginInfo(name_path);
		if (!plugin_) return GetPluginNum();//不存在name_path的插件
		
		// 先从链表中删除
		PLUGININFO& pi = plugin_.get();
		std::string del_cmd = "del " + pi.module_name;
		std::string local_path = pi.file, json_file = pi.self_file_name;
		for (auto it = g_plugin_info.begin(); it != g_plugin_info.end();)
		{
			if (it->self_file_name == pi.self_file_name)
			{
				g_plugin_info.erase(it);
				break;
			}
		}

		// 从嵌入解释器中删除模块访问权限
		py::exec(del_cmd.c_str());

		// 从主插件中删除模块
		for (auto& p_ : g_plugin_main)
		{
			if (json_file == p_.second)
			{
				g_plugin_main.erase(p_.first);
				break;
			}
		}

		//TODO: 从本地删除文件
		if (del_local)
		{
			//bf::path del_path = local_path;


		}

		return GetPluginNum();
	}

	bool SetMainPlugin(PLUGININFO::CONTROLTYPE type, std::string name_path)
	{
		if (name_path.empty()) return false;

		auto plugin_ = GetPluginInfo(name_path);
		if (!plugin_) return false;//不存在name_path的插件
		
		bool is_find = false;//判断该插件是否接管了type行为
		PLUGININFO& p_ = plugin_.get();
		for (auto& ct : p_.control)
		{
			if (type == ct.first)
			{
				is_find = true;
				break;
			}
		}

		if (is_find)
			g_plugin_main[type] = p_.self_file_name;
		return is_find;
	}

	boost::optional<PLUGININFO&> GetMainPlugin(PLUGININFO::CONTROLTYPE type)
	{
		if (g_plugin_main.count(type) > 0)
		{
			std::string plugin_self_name = g_plugin_main[type];
			return GetPluginInfo(plugin_self_name);
		}
		return boost::optional<PLUGININFO&>();
	}

	bool RunPluginCall(std::string module_name, std::string call_name, std::string arg, std::string& result)
	{
		if (!g_is_enable_env || module_name.empty() || call_name.empty()) return false;

		bool err_state = true;
		py::gil_scoped_acquire gil;
		try
		{
			auto p_module = py::module_::import(module_name.c_str());
			auto call_result = p_module.attr(call_name.c_str())(arg);
			result = call_result.cast<std::string>();
		}
		catch (const std::exception& e)
		{
			LOG_ERROR("[!] Call Err: " << e.what());
			err_state = false;
		}

		return err_state;
	}

	bool RunPluginMain(PLUGININFO::CONTROLTYPE type, std::string arg, std::string& result)
	{
		if (!g_is_enable_env) return false;

		std::string plugin_self_name = g_plugin_main[type];
		if (plugin_self_name.empty()) return false;
		
		auto plugin_ = GetPluginInfo(plugin_self_name);
		if (!plugin_) return false;

		PLUGININFO& p_info = plugin_.get();
		std::string call_name = p_info.control[type].call;

		//后面改成了在plugin文件夹内再创建一个和.json同名的文件夹 所以import名称是 文件夹名.插件inter文件夹名.插件名
		std::string true_module_name = p_info.self_file_name + "." + p_info.module_name;
		if (!RunPluginCall(true_module_name, call_name, arg, result))
			return false;
	
		return true;
	}

	//仅用于执行python相关命令行
	std::string RunPipeCmd(std::string cmd_)
	{
        FILE* fp = _popen(cmd_.c_str(), "r");
        if (!fp) return {};
        char buf[256];
        std::string result;
        while (fgets(buf, sizeof(buf), fp)) result += buf;
        _pclose(fp);
        return result;
	}

	bool CheckPythonEnv()
	{
		//通过python --version命令测试
		std::string result = RunPipeCmd("python --version");
		if (result.find("Python 3") != std::string::npos)
			return true;
		return false;
	}

	bool CheckPython311Env()
	{
		std::string py_path = GetLocalPythonPath();
		if (py_path.empty()) return false;
		std::string py_dll;
#ifdef _DEBUG
		py_dll = "python311_d.dll";
#else
		py_dll = "python311.dll";
#endif

		py_path += ("\\" + py_dll);
		if (bf::exists(py_path))//判断python目录下是否存在python311.dll
			return true;
		return false;
	}

	std::string GetLocalPythonPath()
	{
		bf::path py_path = RunPipeCmd("where python");
		if (!py_path.empty())
		{
			//可能会有几个python路径 取第一个
			size_t pos = 0;
			std::string py_path_ = py_path.string(), py_path_first;
			if ((pos = py_path_.find_first_of('\n')) != std::string::npos)
			{
				py_path_first = py_path_.substr(0, pos);
				py_path = py_path_first;
			}
			return py_path.parent_path().string();
		}

		return std::string();
	}

}
#endif