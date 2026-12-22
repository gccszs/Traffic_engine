#pragma once
#include "Origin.h"
#include <map>
#include <vector>

void Seed_MultiDest_Random(unsigned int seed);

class CMultiDestOrigin : public COrigin {
public:
	CMultiDestOrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real, std::vector<int> Dests, std::vector<float> Probs);
	CMultiDestOrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real, std::map<int, float> Links);


	~CMultiDestOrigin() {}

	std::shared_ptr<Struct_Shortest_Path> Get_Veh_SPI() override;
	CMultiDestOrigin* GetClassType(void) override;
	int* Get_Veh_Link_Time() override;
	void Set_Trial_Destinations(int straight, int left, int left_percent);
    void Set_Round_Robin(const std::vector<distributionParm>& destinations);

private:
	std::map<int, float> End_Links;
    std::vector<int> rotation;

	int Get_End_Link();

	
};
