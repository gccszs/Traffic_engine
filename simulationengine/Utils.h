#pragma once
/*****************************************************************//**
 * @file   Utils.h
 * @brief 一些常用的工具函数  
 * 
 * @author GuoTianyi
 * @date   2024.1.4
 *********************************************************************/

#include <vector>
#include <string>

namespace SimUtils
{
	/**
	 * @brief char转wchar_t.
	 * @param utf8_str char
	 * @return wchar_t
	 */
	std::wstring Utf8ToUnicode(std::string utf8_str);

	/**
	 * @brief wchar_t转char.
	 * @param utf16_str wchar_t
	 * @return char
	 */
	std::string UnicodeToUtf8(std::wstring utf16_str);

	/**
	 * @brief 按分隔符分割字符串.
	 * @param in_string 要分割的字符串
	 * @param delimter 分隔符
	 * @return 字符串vector
	 */
	std::vector<std::string> SplitString(std::string in_string, const char delimiter);

	/**
	 * @brief 使用boost::filesystem判断文件是否存在.
	 * @param 文件(夹)路径
	 * @return 存在返回true
	 */
	bool IsFileExist(std::string file_path);

	/**
	 * @brief 设置线程名称(方便调试).
	 *		  有两种方法(https://learn.microsoft.com/zh-cn/visualstudio/debugger/how-to-set-a-thread-name-in-native-code?view=vs-2022)
	 * @param thread_id 线程句柄
	 * @param thread_name 要设置的线程名称
	 * @return 是否设置成功
	 */
	bool SetThreadName(uint64_t thread_id, std::string thread_name);

	/**
	 * @brief 时间戳获取与转换工.
	 * @param value 当为"-1"时获取当前时间戳, 当为""时获取当前时间字符串, 或将时间字符串转为时间戳/将时间戳转为时间字符串
	 * @param precision 精度 seconds或milliseconds
	 * @return 失败返回"-1"
	 */
	std::string TimestampConvert(const std::string& value = "-1", const std::string& precision = "seconds");
}



