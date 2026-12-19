// Line.cpp: implementation of the CLane class.
//
//////////////////////////////////////////////////////////////////////
#include "pch.h"
#include "Lane.h"
#include "Global.h"
#include "Cell.h"
#include "math.h"
#include <algorithm>
#include <cmath>
#include <stdexcept>

//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////
//Derived(int x,int y):Base1(y),Base2(x)
CLane::CLane()
{
	Left_Turn = false;
	Right_Turn = false;
	Straight_Turn = false;
	Phase = NULL;

	Lane_Cell = new CCell * [Max_Lane_Cell_Number];
	for (int i = 0; i < Max_Lane_Cell_Number; ++i) {
		Lane_Cell[i] = NULL;
	}
}


CLane::~CLane()
{
	delete[] Lane_Cell;
}


void CLane::Set_Value(Cpoint p1, Cpoint p2) //p1: start point; p2: end point
{
	Cpoint Start_Point, End_Point;
	double Lane_Length;
	Start_Point = p1;
	End_Point = p2;
	Lane_Length = Point_Distance(Start_Point, End_Point);
	Cell_Number = Set_Lane_Cell(Start_Point, End_Point);
	Prohibit_Change_Lane_Cell_ID = Cell_Number - (int)(PROHIBIT_CHANGE_LANE_DISTANCE / Pixel_Per_Cell);
}

//return cell_number
int CLane::Set_Lane_Cell(Cpoint End_Point, Cpoint Start_Point)
{
	double x, y;
	Cpoint Cell_Edge;  //middle point of cell edge line
	Cell_Edge.x = End_Point.x;
	Cell_Edge.y = End_Point.y;

	int Line_Length = (int)sqrt((Start_Point.x - End_Point.x) * (Start_Point.x - End_Point.x) + (Start_Point.y - End_Point.y) * (Start_Point.y - End_Point.y));
	int Cell_Number = (int)(Line_Length / Pixel_Per_Cell);// Pixel_Per_Cell=1
	double sink = fabs((Start_Point.y - End_Point.y) / Line_Length);
	double cosk = fabs((Start_Point.x - End_Point.x) / Line_Length);

	int Quad_Number;
	if (End_Point.x > Start_Point.x && End_Point.y > Start_Point.y)
		Quad_Number = 1;
	if (End_Point.x < Start_Point.x && End_Point.y > Start_Point.y)
		Quad_Number = 2;
	if (End_Point.x < Start_Point.x && End_Point.y < Start_Point.y)
		Quad_Number = 3;
	if (End_Point.x > Start_Point.x && End_Point.y < Start_Point.y)
		Quad_Number = 4;
	if (End_Point.y == Start_Point.y)
		Quad_Number = 5;
	if (End_Point.x == Start_Point.x)
		Quad_Number = 6;
	int i;

	switch (Quad_Number)
	{

	case 1:
		for (i = 0; i < Cell_Number; i++)
		{
			x = Cell_Edge.x - Pixel_Per_Cell * cosk / 2;
			y = Cell_Edge.y - Pixel_Per_Cell * sink / 2;

			Lane_Cell[i] = new CCell(x, y, i);

			Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell * cosk;
			Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell * sink;
		}
		break;

	case 2:
		for (i = 0; i < Cell_Number; i++)
		{
			x = Cell_Edge.x + Pixel_Per_Cell * cosk / 2;
			y = Cell_Edge.y - Pixel_Per_Cell * sink / 2;

			Lane_Cell[i] = new CCell(x, y, i);

			Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell * cosk;
			Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell * sink;
		}
		break;

	case 3:
		for (i = 0; i < Cell_Number; i++)
		{
			x = Cell_Edge.x + Pixel_Per_Cell * cosk / 2;
			y = Cell_Edge.y + Pixel_Per_Cell * sink / 2;

			Lane_Cell[i] = new CCell(x, y, i);

			Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell * cosk;
			Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell * sink;
		}
		break;

	case 4:
		for (i = 0; i < Cell_Number; i++)
		{
			x = Cell_Edge.x - Pixel_Per_Cell * cosk / 2;
			y = Cell_Edge.y + Pixel_Per_Cell * sink / 2;

			Lane_Cell[i] = new CCell(x, y, i);

			Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell * cosk;
			Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell * sink;
		}
		break;

	case 5:
		if (End_Point.x > Start_Point.x)
		{
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x - Pixel_Per_Cell / 2;
				y = Cell_Edge.y;

				Lane_Cell[i] = new CCell(x, y, i);

				Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell;
			}
		}
		else
		{
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x + Pixel_Per_Cell / 2;
				y = Cell_Edge.y;

				Lane_Cell[i] = new CCell(x, y, i);

				Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell;
			}

		}
		break;

	case 6:
		if (End_Point.y > Start_Point.y)
		{
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x;
				y = Cell_Edge.y - Pixel_Per_Cell / 2;

				Lane_Cell[i] = new CCell(x, y, i);

				Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell;
			}
		}
		else
		{
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x;
				y = Cell_Edge.y + Pixel_Per_Cell / 2;

				Lane_Cell[i] = new CCell(x, y, i);

				Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell;
			}
		}
		break;

	}

	return Cell_Number;
}

//for curve lane support -- by wayne
int CLane::Set_Curve_Lane_Cell(Cpoint End_Point, Cpoint Start_Point, Struct_BaseLine& sb, int lane_number)//ÐèÒªÐÞ¸Ä
{
	double x, y;
	double sink, cosk;
	double lane_width = (lane_number + 0.5) * LANE_WIDTH;
	Cpoint* tempP[2];
	Cpoint temp_Point;
	int Cell_Number = 0;
	int anchors = 0;
	int* pts = sb.m_anchors;

	anchors = sb.m_anchorCount;

	int direction = 0;
	double deltax = 0, deltay = 0;
	double d1 = (End_Point.x - pts[0]) * (End_Point.x - pts[0]) + (End_Point.y - pts[1]) * (End_Point.y - pts[1]);
	double d2 = (Start_Point.x - pts[0]) * (Start_Point.x - pts[0]) + (Start_Point.y - pts[1]) * (Start_Point.y - pts[1]);
	if (d1 < d2)
	{
		direction = 0;
		//		deltax = End_Point.x - pts[0];
		//		deltay = End_Point.y - pts[1];
	}
	else
	{
		direction = 1;
		//		deltax = Start_Point.x - pts[0];
		//		deltay = Start_Point.y - pts[1];
	}

	if (direction == 0)
	{
		for (int i = 0; i < anchors - 1; i++)
		{
			temp_Point.x = pts[i * 2 + 2];
			temp_Point.y = pts[i * 2 + 3];
			if (i == 0)
			{
				tempP[0] = new Cpoint(pts[i * 2 + 0], pts[i * 2 + 1]);
			}
			sink = double(temp_Point.y - tempP[0]->y) / (sqrt(double(temp_Point.y - tempP[0]->y) * double(temp_Point.y - tempP[0]->y) + double(temp_Point.x - tempP[0]->x) * double(temp_Point.x - tempP[0]->x)));
			cosk = double(temp_Point.x - tempP[0]->x) / (sqrt(double(temp_Point.y - tempP[0]->y) * double(temp_Point.y - tempP[0]->y) + double(temp_Point.x - tempP[0]->x) * double(temp_Point.x - tempP[0]->x)));
			deltax = 0.0 - lane_width * sink;
			deltay = 0.0 + lane_width * cosk;
			tempP[1] = Set_Curve_Lane_Element_Cell(tempP[0], temp_Point, deltax, deltay, Cell_Number);
			tempP[0] = tempP[1];

		}
	}
	else
	{
		for (int i = anchors - 1; i > 0; i--)
		{

			temp_Point.x = pts[i * 2 - 2];
			temp_Point.y = pts[i * 2 - 1];
			if (i == anchors - 1)
			{
				tempP[0] = new Cpoint(pts[i * 2 + 0], pts[i * 2 + 1]);
			}
			sink = double(temp_Point.y - tempP[0]->y) / (sqrt(double(temp_Point.y - tempP[0]->y) * double(temp_Point.y - tempP[0]->y) + double(temp_Point.x - tempP[0]->x) * double(temp_Point.x - tempP[0]->x)));
			cosk = double(temp_Point.x - tempP[0]->x) / (sqrt(double(temp_Point.y - tempP[0]->y) * double(temp_Point.y - tempP[0]->y) + double(temp_Point.x - tempP[0]->x) * double(temp_Point.x - tempP[0]->x)));
			deltax = 0.0 - lane_width * sink;
			deltay = 0.0 + lane_width * cosk;
			tempP[1] = Set_Curve_Lane_Element_Cell(tempP[0], temp_Point, deltax, deltay, Cell_Number);
			tempP[0] = tempP[1];
		}
	}

	//	delete[] tempP;
	return Cell_Number;
}

Cpoint* CLane::Set_Curve_Lane_Element_Cell(Cpoint* End_Point, Cpoint Start_Point, double deltax, double deltay, int& element_cell_number)
{
	double x, y;
	Cpoint* tempP;
	Cpoint Cell_Edge;  //middle point of cell edge line
	Cell_Edge.x = (*End_Point).x;
	Cell_Edge.y = (*End_Point).y;

	int Line_Length = (int)sqrt((Start_Point.x - (*End_Point).x) * (Start_Point.x - (*End_Point).x) + (Start_Point.y - (*End_Point).y) * (Start_Point.y - (*End_Point).y));
	int Cell_Number = (int)(Line_Length / Pixel_Per_Cell);// Pixel_Per_Cell=1
	double sink = fabs((Start_Point.y - (*End_Point).y) / Line_Length);
	double cosk = fabs((Start_Point.x - (*End_Point).x) / Line_Length);

	int Quad_Number;
	if ((*End_Point).x > Start_Point.x && (*End_Point).y > Start_Point.y)
		Quad_Number = 1;
	if ((*End_Point).x < Start_Point.x && (*End_Point).y > Start_Point.y)
		Quad_Number = 2;
	if ((*End_Point).x < Start_Point.x && (*End_Point).y < Start_Point.y)
		Quad_Number = 3;
	if ((*End_Point).x > Start_Point.x && (*End_Point).y < Start_Point.y)
		Quad_Number = 4;
	if ((*End_Point).y == Start_Point.y)
		Quad_Number = 5;
	if ((*End_Point).x == Start_Point.x)
		Quad_Number = 6;

	if (Cell_Number == 0)
	{
		x = ((*End_Point).x + Start_Point.x) / 2 + deltax;
		y = ((*End_Point).y + Start_Point.y) / 2 + deltay;
		Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
		element_cell_number++;
		tempP = new Cpoint(((*End_Point).x + Start_Point.x) / 2, ((*End_Point).y + Start_Point.y) / 2);
		return tempP;
	}
	else
	{
		int i;
		switch (Quad_Number)
		{

		case 1:
			for (i = 0; i < Cell_Number; i++)
			{
				x = (Cell_Edge.x - Pixel_Per_Cell * cosk / 2) + deltax;
				y = (Cell_Edge.y - Pixel_Per_Cell * sink / 2) + deltay;

				Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
				element_cell_number++;
				if (i == Cell_Number - 1)
				{
					tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
					return tempP;
				}
				Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell * cosk;
				Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell * sink;

			}
			break;

		case 2:
			for (i = 0; i < Cell_Number; i++)
			{
				x = (Cell_Edge.x + Pixel_Per_Cell * cosk / 2) + deltax;
				y = (Cell_Edge.y - Pixel_Per_Cell * sink / 2) + deltay;

				Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
				element_cell_number++;
				if (i == Cell_Number - 1)
				{
					tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
					return tempP;
				}

				Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell * cosk;
				Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell * sink;
			}
			break;

		case 3:
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x + Pixel_Per_Cell * cosk / 2 + deltax;
				y = Cell_Edge.y + Pixel_Per_Cell * sink / 2 + deltay;

				Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
				element_cell_number++;
				if (i == Cell_Number - 1)
				{
					tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
					return tempP;
				}

				Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell * cosk;
				Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell * sink;
			}
			break;

		case 4:
			for (i = 0; i < Cell_Number; i++)
			{
				x = Cell_Edge.x - Pixel_Per_Cell * cosk / 2 + deltax;
				y = Cell_Edge.y + Pixel_Per_Cell * sink / 2 + deltay;

				Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
				element_cell_number++;
				if (i == Cell_Number - 1)
				{
					tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
					return tempP;
				}
				Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell * cosk;
				Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell * sink;
			}
			break;

		case 5:
			if ((*End_Point).x > Start_Point.x)
			{
				for (i = 0; i < Cell_Number; i++)
				{
					x = Cell_Edge.x - Pixel_Per_Cell / 2 + deltax;
					y = Cell_Edge.y + deltay;

					Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
					element_cell_number++;
					if (i == Cell_Number - 1)
					{
						tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
						return tempP;
					}

					Cell_Edge.x = Cell_Edge.x - Pixel_Per_Cell;
				}
			}
			else
			{
				for (i = 0; i < Cell_Number; i++)
				{
					x = Cell_Edge.x + Pixel_Per_Cell / 2 + deltax;
					y = Cell_Edge.y + deltay;

					Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
					element_cell_number++;
					if (i == Cell_Number - 1)
					{
						tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
						return tempP;
					}

					Cell_Edge.x = Cell_Edge.x + Pixel_Per_Cell;
				}

			}
			break;

		case 6:
			if ((*End_Point).y > Start_Point.y)
			{
				for (i = 0; i < Cell_Number; i++)
				{
					x = Cell_Edge.x + deltax;
					y = Cell_Edge.y - Pixel_Per_Cell / 2 + deltay;

					Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
					element_cell_number++;
					if (i == Cell_Number - 1)
					{
						tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
						return tempP;
					}

					Cell_Edge.y = Cell_Edge.y - Pixel_Per_Cell;
				}
			}
			else
			{
				for (i = 0; i < Cell_Number; i++)
				{
					x = Cell_Edge.x + deltax;
					y = Cell_Edge.y + Pixel_Per_Cell / 2 + deltay;

					Lane_Cell[element_cell_number] = new CCell(x, y, element_cell_number);
					element_cell_number++;
					if (i == Cell_Number - 1)
					{
						tempP = new Cpoint(Cell_Edge.x - Pixel_Per_Cell * cosk / 2, Cell_Edge.y - Pixel_Per_Cell * sink / 2);
						return tempP;
					}
					Cell_Edge.y = Cell_Edge.y + Pixel_Per_Cell;
				}
			}
			break;

		}

	}

}

void CLane::Set_Directed_Value(const Struct_BaseLine& baseline, int lane, double width)
{
	const int count = baseline.m_anchorCount;
	const auto* anchors = baseline.m_anchors;
	const double offset = (lane + .5) * width;
	auto normal = [&](int a, int b) {
		const double dx = anchors[2*b] - anchors[2*a], dy = anchors[2*b+1] - anchors[2*a+1];
		const double length = std::hypot(dx, dy);
		if (length == 0) throw std::runtime_error("Duplicate directed baseline point");
		return Cpoint(dy / length, -dx / length);
	};
	std::vector<Cpoint> centers;
	std::vector<double> stations{0};
	for (int i = 0; i < count; ++i) {
		const auto before = i == 0 ? normal(i, i + 1) : normal(i - 1, i);
		const auto after = i + 1 == count ? before : normal(i, i + 1);
		const double divisor = 1 + before.x * after.x + before.y * after.y;
		const auto miter = divisor > .25 ? Cpoint((before.x + after.x) / divisor, (before.y + after.y) / divisor) : after;
		const Cpoint point(anchors[2*i] + offset*miter.x, anchors[2*i+1] + offset*miter.y);
		if (!centers.empty()) {
			const double segment = std::hypot(point.x - centers.back().x, point.y - centers.back().y);
			if (segment < 1e-6) continue;
			stations.push_back(stations.back() + segment);
		}
		centers.push_back(point);
	}
	if (centers.size() < 2) throw std::runtime_error("Directed lane has no length");
	Cell_Number = (std::max)(1, static_cast<int>(stations.back() / Pixel_Per_Cell));
	if (Cell_Number > Max_Lane_Cell_Number) throw std::runtime_error("Directed lane exceeds cell capacity");
	size_t segment = 1;
	for (int i = 0; i < Cell_Number; ++i) {
		const double distance = (i + .5) * stations.back() / Cell_Number;
		while (stations[segment] < distance) ++segment;
		const auto& a = centers[segment - 1];
		const auto& b = centers[segment];
		const double t = (distance - stations[segment - 1]) / (stations[segment] - stations[segment - 1]);
		Lane_Cell[i] = new CCell(a.x + t*(b.x-a.x), a.y + t*(b.y-a.y), i);
	}
	Prohibit_Change_Lane_Cell_ID = Cell_Number - static_cast<int>(PROHIBIT_CHANGE_LANE_DISTANCE / Pixel_Per_Cell);
}

void CLane::Set_Curve_Value(Cpoint p1, Cpoint p2, Struct_BaseLine& sb, int lane_number)
{
	Cpoint Start_Point, End_Point;
	Start_Point = p1;
	End_Point = p2;
	Cell_Number = Set_Curve_Lane_Cell(Start_Point, End_Point, sb, lane_number);

	Prohibit_Change_Lane_Cell_ID = Cell_Number - (int)(PROHIBIT_CHANGE_LANE_DISTANCE / Pixel_Per_Cell);
}
