#pragma once
#include "constanceStruct.h"

//单机版将车辆数据和相位数据输出到工作目录下的不同文件/ DLL都会输出到kafka目录的同一个文件

void vehicleOutFun(VehiclePersistantStruct* vehicleData);
void phaseOutFun(PhasePersistantStruct* phaseData);
string getFormatTime();
void writeDataToFile(string content, string file_path);

/**
 * @brief 获取默认的文件输出目录
 * @param dir_num 0代表kafka输出目录 1代表测试用phase输出目录 2代表测试用vehicle输出目录
 * @return string 目录string
 */
string getDefaultOutPath(int dir_num);

