#ifndef SIGCONTRL_H
#define SIGCONTRL_H

#define SIM_INTERVAL 1

#define  EAST 0			//added by weng
#define  WEST 1			//added by weng
#define  SOUTH 2		//added by weng
#define  NORTH 3		//added by weng

struct Position {
	int x, y;
};

struct SigPhase
{
	Position sigarea[4];	//存放路口锚点
	int step;
	int sig_id;
	int road_id;
	int sig_ser;//0--east,1--west,2--south,3--north
	int gt;//green time
	int rt;//ret time
	int gt_ori, rt_ori;
	void UpDate() {
		if (gt_ori > 0 && rt_ori == 0)
		{
			if (gt > 0)
			{
				gt -= SIM_INTERVAL;
				if (gt == 0)
				{
					rt = gt_ori;
				}
			}
			else
			{
				rt -= SIM_INTERVAL;
				if (rt == 0)
				{
					gt = gt_ori;
				}
			}
		}
		if (gt_ori == 0 && rt_ori > 0)
		{
			if (gt > 0)
			{
				gt -= SIM_INTERVAL;
				if (gt == 0)
				{
					rt = rt_ori;
				}
			}
			else
			{
				rt -= SIM_INTERVAL;
				if (rt == 0)
				{
					gt = rt_ori;
				}
			}
		}
		//	if (gt == 0)
		//	{
		//		rt = rt_ori;
		//	}
		//	if (rt == 0)
		//	{
		//		gt = gt_ori;
		//	}
	}
	int GetState() {
		if (gt == 0)
		{
			return 1;//green
		}
		else
		{
			return 2;//red
		}
	}
};


#endif