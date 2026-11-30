#include "Utils.h"

#include <Windows.h>
#include <istream>
#include <sstream>
#include <stdexcept>
#include <processthreadsapi.h>

#include <boost/filesystem.hpp> 
#include <boost/date_time/posix_time/posix_time.hpp>
#include <boost/date_time/posix_time/ptime.hpp>
#include <boost/date_time/local_time/local_time.hpp>
#include <boost/date_time/time_duration.hpp>
#include <boost/locale.hpp>

namespace SimUtils
{
	std::wstring Utf8ToUnicode(std::string utf8_str)
	{
		if (utf8_str.empty())
			return std::wstring();

		const auto size_needed = MultiByteToWideChar(CP_UTF8, 0, &utf8_str.at(0), (int)utf8_str.size(), nullptr, 0);
		if (size_needed <= 0)
		{
			throw std::runtime_error("MultiByteToWideChar() failed: " + std::to_string(size_needed));
		}

		std::wstring result(size_needed, 0);
		MultiByteToWideChar(CP_UTF8, 0, &utf8_str.at(0), (int)utf8_str.size(), &result.at(0), size_needed);
		return result;
	}

	std::string UnicodeToUtf8(std::wstring utf16_str)
	{
		if (utf16_str.empty())
			return std::string();

		const auto size_needed = WideCharToMultiByte(CP_UTF8, 0, &utf16_str.at(0), (int)utf16_str.size(), nullptr, 0, nullptr, nullptr);
		if (size_needed <= 0)
		{
			throw std::runtime_error("WideCharToMultiByte() failed: " + std::to_string(size_needed));
		}

		std::string result(size_needed, 0);
		WideCharToMultiByte(CP_UTF8, 0, &utf16_str.at(0), (int)utf16_str.size(), &result.at(0), size_needed, nullptr, nullptr);
		return result;
	}

	std::vector<std::string> SplitString(std::string in_string, const char delimiter)
	{
		// 使用 std::istringstream 分割字符串
		std::istringstream inputStream(in_string);
		std::string token;
		std::vector<std::string> tokens;

		while (std::getline(inputStream, token, delimiter)) {
			tokens.push_back(token);
		}

		return tokens;
	}

	bool IsFileExist(std::string file_path)
	{
		return boost::filesystem::exists(file_path);
	}

	bool SetThreadName(uint64_t thread_id, std::string thread_name)
	{
		if ((thread_id < -1) || (thread_name.empty())) return false;

		// 取前15个字符
		std::string min_name = thread_name;
		if (thread_name.length() > 15)
		{
			min_name = thread_name.substr(0, 15);
		}

		HANDLE hThread = (HANDLE)thread_id;
		std::wstring wName = Utf8ToUnicode(thread_name);
		HRESULT r = SetThreadDescription(hThread, wName.c_str());
		if (r != S_OK)
			return false;
		return true;
	}

    std::string TimestampConvert(const std::string& value, const std::string& precision) {
        using namespace boost::posix_time;

        if (precision != "seconds" && precision != "milliseconds") {
            return "-1";  // 错误返回
        }

        // 1970年1月1日0点0分0秒的POSIX时间(UNIX纪元)
        ptime epoch(boost::gregorian::date(1970, boost::gregorian::Jan, 1));
        if (value == "-1") {
            // 返回当前时间戳
            if (precision == "seconds") {
                time_duration time_from_epoch = second_clock::universal_time() - epoch;
                int64_t s_time = time_from_epoch.total_seconds();
                return std::to_string(s_time);
            }
            else {
                // 获取毫秒时间戳
                time_duration time_from_epoch = microsec_clock::universal_time() - epoch;
                auto m_time = time_from_epoch.total_microseconds() / 1000;
                return std::to_string(m_time);
            }
        }

        // 如果传入的是一个时间字符串
        if (value.empty()) {
            // 如果 value 是空字符串，返回当前时间的字符串形式
            ptime current_time = second_clock::local_time();
            std::string formatted_time = to_iso_extended_string(current_time);
            if (precision == "milliseconds") {
                current_time = microsec_clock::local_time();
                std::string all_m_time = to_iso_extended_string(current_time);
                formatted_time = all_m_time.substr(0, all_m_time.length() - 3);
            }
            return formatted_time;
        }

        try {
            // 判断 value 是否是纯数字（时间戳）
            bool pure_digit = std::all_of(value.begin(), value.end(), [](unsigned char c) { return std::isdigit(c); });
            if (pure_digit) {
                long long timestamp = std::stoll(value);

                if (precision == "seconds") {
                    ptime timestamp_time = from_time_t(timestamp);
                    std::string time_str = to_simple_string(timestamp_time);
                    return time_str;
                }
                else {
                    ptime timestamp_time = from_time_t(timestamp / 1000);
                    std::string time_str = to_simple_string(timestamp_time);
                    return time_str;
                }
            }
            else {
                // value 是时间字符串，尝试解析时间
                std::string time_seconds = value;
                if (precision == "milliseconds") {
                    size_t dot_pos = value.find_last_of('.');
                    time_seconds = value.substr(0, dot_pos);
                }

                boost::posix_time::ptime pt = time_from_string(value);
                // 获取本地时区偏差，中国是 UTC+8 时区
                boost::posix_time::time_duration local_offset = boost::posix_time::hours(8);
                pt -= local_offset; //转为UTC时间

                time_duration duration_since_epoch = pt - epoch;
                std::time_t timestamp_s = duration_since_epoch.total_seconds();
                std::string timestamp = std::to_string(timestamp_s);
                if (precision == "milliseconds") {
                    size_t dot_pos = value.find_last_of('.');
                    timestamp += value.substr(dot_pos + 1);
                }
                return timestamp;
            }
        }
        catch (const std::exception& e) {
            std::cerr << "Error parsing input: " << e.what() << std::endl;
            return "-1";  // 捕获异常，返回错误
        }

        return "-1";  // 默认返回-1，表示出错
    }
}
