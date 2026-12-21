#include "pch.h"
#include "Link.h"
#include "Global.h"
#include "Cross.h"
#include <cmath>
#include <stdexcept>
CLink::CLink(CMyObject* start, CMyObject* end)
{
	if (start->Object_Type == 'M')
		Start_Object = (CMarginalPoint*)start;
	if (start->Object_Type == 'C')
		Start_Object = (CCross*)start;
	if (end->Object_Type == 'M')
		End_Object = (CMarginalPoint*)end;
	if (end->Object_Type == 'C')
		End_Object = (CCross*)end;

	for (int i = 0; i < MAX_DETECTOR_NUMBER; i++)
		Detector_Array[i] = NULL;

	Explicit_Approach = End_Object->Object_Type == 'C' && static_cast<ACross*>(End_Object)->Cross_type == EXPLICIT_MOVEMENT_CROSS;
	Explicit_Layout = Explicit_Approach || (Start_Object->Object_Type == 'C' &&
		static_cast<ACross*>(Start_Object)->Cross_type == EXPLICIT_MOVEMENT_CROSS);
	Next_Left_Link = -1;
	Next_UTurn_Link = -1;
	Next_Right_Link = -1;
	Next_Straight_Link = -1;

	this->Next_ROne_Link = -1;
	this->Next_RTwo_Link = -1;
	this->Next_RThree_Link = -1;
	this->Next_RFour_Link = -1;

	Queue_Length_0_for_Control = 0;
	Queue_Length_1_for_Control = 0;
	Queue_Length_2_for_Control = 0;
	Queue_Length_0_for_Guidance = 0;
	Queue_Length_1_for_Guidance = 0;
	Queue_Length_2_for_Guidance = 0;

	isShowGuidanceBoard = false;

	this->On_Link_Veh_Number = 0;
	this->Sum_Of_Speed = 0;

	Current_On_Link_Time = 0;

	Is_Origin = false;
	Is_Dest = false;
	Limited_Speed = 0;

	for (int i = 0; i < MAX_ORIGIN_NUMBER; i++)
		this->Origin_Array[i] = NULL;
	Origin_Number = 0;
	this->Dest = NULL;
}

void CLink::Enlarge_Element_Link(Cpoint* Old, Cpoint* New)
{
	if (Old[0].x - Old[1].x == 0)
	{
		if (Old[0].y - Old[1].y < 0)
		{
			New[0].x = Old[0].x - LANE_WIDTH;
			New[0].y = Old[0].y;
			New[1].x = Old[1].x - LANE_WIDTH;
			New[1].y = Old[1].y;
		}
		else
		{
			New[0].x = Old[0].x + LANE_WIDTH;
			New[0].y = Old[0].y;
			New[1].x = Old[1].x + LANE_WIDTH;
			New[1].y = Old[1].y;
		}
	}
	else
	{
		double sink, cosk;
		sink = double(Old[1].y - Old[0].y) / (sqrt(double(Old[0].y - Old[1].y) * double(Old[0].y - Old[1].y) + double(Old[0].x - Old[1].x) * double(Old[0].x - Old[1].x)));
		cosk = double(Old[1].x - Old[0].x) / (sqrt(double(Old[0].y - Old[1].y) * double(Old[0].y - Old[1].y) + double(Old[0].x - Old[1].x) * double(Old[0].x - Old[1].x)));
		New[0].x = Old[0].x - LANE_WIDTH * sink;
		New[0].y = Old[0].y + LANE_WIDTH * cosk;
		New[1].x = Old[1].x - LANE_WIDTH * sink;
		New[1].y = Old[1].y + LANE_WIDTH * cosk;
	}
}

void CLink::Enlarge_Curve_Link(Struct_BaseLine& sb)
{
	Cpoint start_new_p[2];
	Cpoint start_old_p[2];
	Cpoint end_new_p[2];
	Cpoint end_old_p[2];
	Cpoint tmpP;
	int* pts = sb.m_anchors.data();
	int anchors = sb.m_anchorCount;

	// Compiled baselines are directed and already terminate at the junction gates.
	if (Explicit_Layout)
	{
		const int last = 2 * (anchors - 1);
		const auto station = [&](int origin, int adjacent, double lateral) {
			const double dx = pts[adjacent] - pts[origin], dy = pts[adjacent + 1] - pts[origin + 1];
			const double signed_offset = adjacent > origin ? -lateral : lateral;
			const double length = std::hypot(dx, dy);
			if (length == 0) throw std::runtime_error("Degenerate explicit approach baseline");
			Cpoint p;
			p.x = pts[origin] - signed_offset * dy / length;
			p.y = pts[origin + 1] + signed_offset * dx / length;
			return p;
		};
		Leftest_Line_Start = station(0, 2, 0);
		Leftest_Line_End = station(last, last - 2, 0);
		for (int lane = 0; lane < Lane_Number; ++lane)
		{
			Lane_Start_Point[lane] = station(0, 2, (lane + 1) * Lane_Width);
			Lane_End_Point[lane] = station(last, last - 2, (lane + 1) * Lane_Width);
			Lane_Middle_Start_Point[lane] = station(0, 2, (lane + .5) * Lane_Width);
			Lane_Middle_End_Point[lane] = station(last, last - 2, (lane + .5) * Lane_Width);
		}
		Rightest_Line_Start = Lane_Start_Point[Lane_Number - 1];
		Rightest_Line_End = Lane_End_Point[Lane_Number - 1];
		return;
	}


	start_old_p[0] = Start_Object->Object_Coodinate;
	end_old_p[1] = End_Object->Object_Coodinate;
	// A straight baseline can use inset gates while the topology still points
	// to the centre of a junction. Use those gates for actual lane/cell endpoints.
	if (!Is_Curve && anchors == 2 && (Start_Object->Object_Type == 'C' || End_Object->Object_Type == 'C'))
	{
		const auto start = Start_Object->Object_Coodinate;
		const auto end = End_Object->Object_Coodinate;
		const double dx = end.x - start.x, dy = end.y - start.y;
		const double length2 = dx * dx + dy * dy;
		const auto offset = [&](int point) {
			return (pts[point] - start.x) * dx + (pts[point + 1] - start.y) * dy;
		};
		const auto collinear = [&](int point) {
			return fabs((pts[point] - start.x) * dy - (pts[point + 1] - start.y) * dx) < 1e-6;
		};
		const int first = offset(0) <= offset(2) ? 0 : 2, last = 2 - first;
		const double a = offset(first), b = offset(last);
		if (a >= 0 && b <= length2 && a < b && collinear(first) && collinear(last) &&
			(Start_Object->Object_Type == 'C' || a == 0) &&
			(End_Object->Object_Type == 'C' || b == length2) && (a > 0 || b < length2))
		{
			const double length = sqrt(length2), nx = -dy / length, ny = dx / length;
			const auto station = [&](int point, double lateral) {
				Cpoint p;
				p.x = pts[point] + lateral * nx;
				p.y = pts[point + 1] + lateral * ny;
				return p;
			};
			Leftest_Line_Start = station(first, 0);
			Leftest_Line_End = station(last, 0);
			for (int lane = 0; lane < Lane_Number; ++lane)
			{
				Lane_Start_Point[lane] = station(first, (lane + 1) * LANE_WIDTH);
				Lane_End_Point[lane] = station(last, (lane + 1) * LANE_WIDTH);
				Lane_Middle_Start_Point[lane] = station(first, (lane + .5) * LANE_WIDTH);
				Lane_Middle_End_Point[lane] = station(last, (lane + .5) * LANE_WIDTH);
			}
			Rightest_Line_Start = station(first, Lane_Number * LANE_WIDTH);
			Rightest_Line_End = station(last, Lane_Number * LANE_WIDTH);
			return;
		}
	}
	//	Leftest_Line_Start = start_old_p[0];
	//	Leftest_Line_End = end_old_p[1];
	if (Start_Object->Object_Type == 'M' || End_Object->Object_Type == 'M')
	{
		if (Start_Object->Object_Type == 'M')
		{
			if (start_old_p[0].x == pts[0] && start_old_p[0].y == pts[1])
			{//compare with 0th and 1th points of anchor points.

				tmpP.x = pts[2];
				tmpP.y = pts[3];
				start_old_p[1] = tmpP;
				tmpP.x = pts[2 * anchors - 2];
				tmpP.y = pts[2 * anchors - 1];
				end_old_p[0] = tmpP;
			}
			else
			{
				tmpP.x = pts[2 * anchors - 4];
				tmpP.y = pts[2 * anchors - 3];
				start_old_p[1] = tmpP;
				tmpP.x = pts[0];
				tmpP.y = pts[1];
				end_old_p[0] = tmpP;
			}
			Leftest_Line_Start = start_old_p[0];
			Leftest_Line_End = end_old_p[0];
			for (int j = 0; j < Lane_Number; j++)
			{
				Enlarge_Element_Link(start_old_p, start_new_p);
				Enlarge_Element_Link(end_old_p, end_new_p);

				Lane_Start_Point[j] = start_new_p[0];
				Lane_End_Point[j] = end_new_p[0];
				if (j == Lane_Number - 1)
				{
					Rightest_Line_Start = start_new_p[0];
					Rightest_Line_End = end_new_p[0];
				}
				Lane_Middle_Start_Point[j].x = (start_old_p[0].x + start_new_p[0].x) / 2;
				Lane_Middle_Start_Point[j].y = (start_old_p[0].y + start_new_p[0].y) / 2;
				Lane_Middle_End_Point[j].x = (end_old_p[0].x + end_new_p[0].x) / 2;
				Lane_Middle_End_Point[j].y = (end_old_p[0].y + end_new_p[0].y) / 2;
				start_old_p[0] = start_new_p[0];
				start_old_p[1] = start_new_p[1];
				end_old_p[0] = end_new_p[0];
				end_old_p[1] = end_new_p[1];
			}
		}
		else
		{//compare with n-1th and nth points of anchor points.
			if (End_Object->Object_Coodinate.x == pts[0] && End_Object->Object_Coodinate.y == pts[1])
			{
				tmpP.x = pts[2 * anchors - 2];
				tmpP.y = pts[2 * anchors - 1];
				start_old_p[1] = tmpP;
				tmpP.x = pts[2];
				tmpP.y = pts[3];
				end_old_p[0] = tmpP;
			}
			else
			{
				tmpP.x = pts[0];
				tmpP.y = pts[1];
				start_old_p[1] = tmpP;
				tmpP.x = pts[2 * anchors - 4];
				tmpP.y = pts[2 * anchors - 3];
				end_old_p[0] = tmpP;
			}
			Leftest_Line_Start = start_old_p[1];
			Leftest_Line_End = end_old_p[1];
			for (int j = 0; j < Lane_Number; j++)
			{
				Enlarge_Element_Link(start_old_p, start_new_p);
				Enlarge_Element_Link(end_old_p, end_new_p);

				Lane_Start_Point[j] = start_new_p[1];
				Lane_End_Point[j] = end_new_p[1];
				if (j == Lane_Number - 1)
				{
					Rightest_Line_Start = start_new_p[1];
					Rightest_Line_End = end_new_p[1];
				}
				Lane_Middle_Start_Point[j].x = (start_old_p[1].x + start_new_p[1].x) / 2;
				Lane_Middle_Start_Point[j].y = (start_old_p[1].y + start_new_p[1].y) / 2;
				Lane_Middle_End_Point[j].x = (end_old_p[1].x + end_new_p[1].x) / 2;
				Lane_Middle_End_Point[j].y = (end_old_p[1].y + end_new_p[1].y) / 2;
				start_old_p[0] = start_new_p[0];
				start_old_p[1] = start_new_p[1];
				end_old_p[0] = end_new_p[0];
				end_old_p[1] = end_new_p[1];
			}
		}
	}
	else
	{
		double dis[2];
		dis[0] = sqrt(double(start_old_p[0].y - pts[1]) * double(start_old_p[0].y - pts[1]) + double(start_old_p[0].x - pts[0]) * double(start_old_p[0].x - pts[0]));
		dis[1] = sqrt(double(start_old_p[0].y - pts[2 * anchors - 1]) * double(start_old_p[0].y - pts[2 * anchors - 1]) + double(start_old_p[0].x - pts[2 * anchors - 2]) * double(start_old_p[0].x - pts[2 * anchors - 2]));
		if (dis[0] <= dis[1])
		{
			tmpP.x = pts[0];
			tmpP.y = pts[1];
			start_old_p[1] = tmpP;
			tmpP.x = pts[2 * anchors - 2];
			tmpP.y = pts[2 * anchors - 1];
			end_old_p[0] = tmpP;
		}
		else
		{
			tmpP.x = pts[2 * anchors - 2];
			tmpP.y = pts[2 * anchors - 1];
			start_old_p[1] = tmpP;
			tmpP.x = pts[0];
			tmpP.y = pts[1];
			end_old_p[0] = tmpP;
		}
		Leftest_Line_Start = start_old_p[1];
		Leftest_Line_End = end_old_p[0];
		for (int j = 0; j < Lane_Number; j++)
		{
			Enlarge_Element_Link(start_old_p, start_new_p);
			Enlarge_Element_Link(end_old_p, end_new_p);

			Lane_Start_Point[j] = start_new_p[1];
			Lane_End_Point[j] = end_new_p[0];
			if (j == Lane_Number - 1)
			{
				Rightest_Line_Start = start_new_p[1];
				Rightest_Line_End = end_new_p[0];
			}
			Lane_Middle_Start_Point[j].x = (start_old_p[1].x + start_new_p[1].x) / 2;
			Lane_Middle_Start_Point[j].y = (start_old_p[1].y + start_new_p[1].y) / 2;
			Lane_Middle_End_Point[j].x = (end_old_p[0].x + end_new_p[0].x) / 2;
			Lane_Middle_End_Point[j].y = (end_old_p[0].y + end_new_p[0].y) / 2;
			start_old_p[0] = start_new_p[0];
			start_old_p[1] = start_new_p[1];
			end_old_p[0] = end_new_p[0];
			end_old_p[1] = end_new_p[1];
		}
	}
}

void CLink::Add_Origin(COrigin* An_Origin)
{
	if (Origin_Number >= MAX_ORIGIN_NUMBER)
	{
		Origin_Number = 0;
	}
	this->Origin_Array[Origin_Number] = An_Origin;
	this->Origin_Number++;
}
