#pragma once
//CA-model
#define DEFAULT_MAX_LANE_CELL_NUMBER_A      500          //CF--5000      //NS--500
#define DEFAULT_METER_PER_CELL_A			7    //CF--1           //NS--7          //the length of a cell in reality. one cell: 4 meters
#define DEFAULT_CELL_LENGTH_A               8               //CF--1           //NS--8         //cell length in screen  
#define ENTERING_BOUNDRY_A                  6                //see comments of Entering_Boundry
#define CHECKING_REGION_A                   14              //see comments of Checking_Region

//CF-model
#define DEFAULT_MAX_LANE_CELL_NUMBER_F      5000          //CF--5000      //NS--500
#define DEFAULT_METER_PER_CELL_F            1               //CF--1           //NS--7          //the length of a cell in reality. one cell: 4 meters
#define DEFAULT_CELL_LENGTH_F               1               //CF--1           //NS--8         //cell length in screen  
#define ENTERING_BOUNDRY_F                  6     //convert from CA     //see comments of Entering_Boundry
#define CHECKING_REGION_F                   (14*7)        //see comments of Checking_Region   

//地图全局属性
#define MAX_MARGINALPOINT_NUMBER                50
#define MAX_CROSS_NUMBER                        200
#define MAX_LINK_NUMBER                         400    

//Intersection 路口、相位、信号灯相关--------------------------------------------------------------------------
#define MAX_DETECTOR_NUMBER                     			3		    	//3 个信号灯
#define LINK_IN_ONE_PHASE									2				//个人理解为一个相位指示两条Link
#define MAX_PHASE_NUMBER									6				//6个相位
#define MAX_ENTER_LINK										4             //4 links intersection; i.e., crossing
#define MAX_CROSS_LANE_NUMBER								600       //max lane # in a crossing
#define MAX_CROSS_LANE_CELL_NUMBER							500        // max cell # in a crossing lane
#define DETECTOR_IN_BEGINNING						       -11
#define INITIAL_VALUE_OF_LAST_REFRESH_TIME					-1    
#define MAX_FixedOD_NUMBER									100          //the max number of the OD get from XML
#define INIT_CONTROL_CYCLE									30			//路口控制系统周期
#define ALL_GREEN											100			//最初时，绿灯所占的比例
#define START_TIME_ALL_GREEN								0	
#define MAX_ENTER_LINK_T                                    3            //3 links intersection; i.e., crossing(T字路口)
#define MAX_ENTER_LINK_R4                                   4
#define MAX_ENTER_LINK_R5                                   5
#define RADIUS_PERCENT_OF_DISTANCE							0.8       //the fraction of radius and chord used in drawing the outline of crossing
#define CELL_LENGTH_IN_CROSS								8           
#define INTERVAL_IN_CHORD									CELL_LENGTH_IN_CROSS
#define SCAN_REGION                                         8+1       //detector compares this region every time
#define NCURVE_RECORD_FREQ									20     //How many secs does it record veh count.


//Link 相关
#define MAX_ORIGIN_NUMBER									100
#define MAX_LANE_INFO										12
#define MAX_LANE_NUMBER										5           //max lane number in one link
#define LANE_WIDTH                                          10 
#define CROSS_DETECTOR_LOCATION								0
#define QUEUE_DETECTOR_LOCATION								29
#define PROHIBIT_CHANGE_LANE_DISTANCE						35        //within this distance, lane-change is not allowed
#define GUIDANCE_LOCATION			                        50        //the location of guidance board
#define LONG_TIME_WAIT_REGION                               (PROHIBIT_CHANGE_LANE_DISTANCE+35)    //in this range, veh will check if long time waiting. consider Wait_Cell_ID, so it is 5
#define RE_ROUTE_LOCATION                                   (LONG_TIME_WAIT_REGION+105) 

//冲突区域
#define MAX_CONFLICT_AREA_ID_NUMBER							20           //a conflict cell in left-turn lane belongs to how many conflict area maximumly.
#define MAX_CONFLICT_AREA_NUMBER							200           //max conflict number in a crossing
#define MAX_CONFLICT_CELL_NUMBER							10           //max cell number in a conflict area
#define LEFT_CONFLICT_SCOPE									1            //2       //search conflicted or not in this scope 
#define TROUGH_CONFLICT_SCOPE								3             //3

//直接读取地图有关
#define DEVIATION_XML										0            //the beginning number of serial number in XML
#define MAX_DEMAND_NUMBER									24            //24 hours per day

//其它
#define MAX_GUIDANCE_DESTINATION							5 
#define MAX_TURNING_DIRECTION								5     
#define MAX_ROUTE_LENGTH									50           //max link number in a route

//关于前端输入配置的地图参数
#define MAX_ROAD_NUMBER										100
#define MAX_SIGNAL_NUMBER									100

//车辆
#define VEHICLE_LENGTH                                      5
#define MAX_SPEED_PERCENT_1                                 1  
#define MAX_SPEED_PERCENT_2                                 0.5
#define MAX_SPEED_PERCENT_3                                 1
#define DEFAULT_P                                           0.01  
#define DEFAULT_P2                                          0.5
#define WAVE_SPEED                                          1    //1cell/s=4m/s     wave speed: 50.0/9=5.56(m/s)             recycle:   double(5.56/(2*Meter_Per_Cell)) 
#define MAX_DENSITY                                         1   // 1veh/cell         max density: 3.0/20 = 0.15(veh/m)                     recycle:   double(0.15*Meter_Per_Cell) 
#define DBTEST_SWITCH										1
#define MAX_DEST_LANE_NUMBER                                MAX_LANE_NUMBER   //max destination lane number
#define PROB_OF_CHANGE_LANE									(1.0/4)    //(1.0/4), changing line if one has 4 chances,  from 0.25, increase to 0.5
#define SPEED_IN_CROSS										1            //veh has a constant speed in crossing
// 动态路径规划标识 2022
#define Dynamic_Route_Flag		                            0

//driver behavior
#define MAX_WAITING_TIME                                    10        //after this time, drivers change their routes.

//traffic flow theory
#define FREE_FLOW_SPEED                                     8    //3cell/s=12m/s    free flow speed: 100/3=33.3(m/s)                    recycle:    double(33.33/(2*Meter_Per_Cell))

#define SIM_THREAD_NUMBER									1      //具体仿真线程数量
