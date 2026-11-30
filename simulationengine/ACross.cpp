#include "pch.h"
#include "ACross.h"

ACross::ACross(void)
{
	int i;
	for (i = 0; i < 10; i++)
	{
		this->Connected_Link[i] = -1;
	}
	for (i = 0; i < 5; i++)
	{
		this->Linking_Cross_or_Marginal[i] = 0;

		this->Cross_Point[i].x = -1;
		this->Cross_Point[i].y = -1;

		this->CrossPoint[i].FarPoint.x = -1;
		this->CrossPoint[i].FarPoint.y = -1;
		this->CrossPoint[i].NearPoint.x = -1;
		this->CrossPoint[i].NearPoint.y = -1;
		this->CrossPoint[i].PathId = -1;
		this->CrossPoint[i].LinkId = -1;
	}

	this->Controller = NULL;
	this->Cross_Lane_Number = 0;
	this->Conflict_Area_Number = 0;
	this->Radius = 0;
	this->Cross_type = 0;
}


ACross::~ACross(void)
{
	// Non-owning inline array; adjacent objects are owned by the network.
	delete Controller;
}