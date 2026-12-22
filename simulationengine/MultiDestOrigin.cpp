#include "pch.h"
#include "Global.h"
#include "MultiDestOrigin.h"
#include "JunctionFlow.h"
#include <random>
#include <assert.h>

using namespace std;
static mt19937& destination_generator()
{
    static mt19937 generator(random_device{}());
    return generator;
}

void Seed_MultiDest_Random(unsigned int seed)
{
    destination_generator().seed(seed);
}

CMultiDestOrigin::CMultiDestOrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real,
	vector<int> Dests, vector<float> Probs)
	: COrigin(Located_Link_ID, Located_Cell_ID, Demand, Is_Real) {
	assert(Dests.size() == Probs.size());

	auto piter = Probs.begin();
	for (auto diter = Dests.begin(); diter != Dests.end(); ++diter, ++piter) {
		End_Links.emplace(*diter, *piter);
	}
}

CMultiDestOrigin::CMultiDestOrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real, std::map<int, float> Links)
	: COrigin(Located_Link_ID, Located_Cell_ID, Demand, Is_Real), End_Links(Links)
{
}

std::shared_ptr<Struct_Shortest_Path> CMultiDestOrigin::Get_Veh_SPI()
{
	const int dest = Get_End_Link();
    auto path = Get_Shortest_Path(Located_Link_ID, dest);
    if (!rotation.empty() && path && Link_Array[Located_Link_ID]->Explicit_Approach)
        return DepartureRoute(std::move(path));
    return path;
}

void CMultiDestOrigin::Set_Trial_Destinations(int straight, int left, int left_percent)
{
    const float share = left_percent / 100.0f;
    std::map<int, float> next{{straight, 1.0f - share}};
    if (left_percent) next.emplace(left, share);
    End_Links.swap(next);
    rotation.clear();
}

void CMultiDestOrigin::Set_Round_Robin(const std::vector<distributionParm>& destinations)
{
    rotation.clear();
    rotation.reserve(destinations.size());
    for (const auto& entry : destinations) rotation.push_back(entry.dest);
}

int CMultiDestOrigin::Get_End_Link()
{
    // A blocked departure must not consume the next exit's share.
    if (!rotation.empty()) return rotation[generated_count % rotation.size()];
	uniform_real_distribution<float> distribution(0.0, 1.0);

	float number = distribution(destination_generator());
	float prob = 0.0;
	int last_positive = End_Links.rbegin()->first;
	for (auto pair : End_Links) {
		if (pair.second <= 0.0f) continue;
		last_positive = pair.first;
		prob += pair.second;

		if (number < prob)
			return pair.first;
	}

	return last_positive;
}
//add 2022 
int* CMultiDestOrigin::Get_Veh_Link_Time()
{
	int* Time_Array;
	Time_Array = new int[G_Link_Number]{};
	for (int i = 0; i < G_Link_Number; i++){
		if (Link_Array[i]->Time_Distribution_Type == 1) {
			double average_interval = Link_Array[i]->Time_Distribution_P1;
			double stddev = Link_Array[i]->Time_Distribution_P2; 
			std::normal_distribution<double> distribution(average_interval, stddev);
			double time = distribution(destination_generator());
			if (time < Lane_Array[i][0]->Cell_Number / 14) {
				time = Lane_Array[i][0]->Cell_Number / 14;
			}
			if (time < 0) printf("time<0!");
			Time_Array[i] = time;
		}
	}	

	return Time_Array;
}

CMultiDestOrigin* CMultiDestOrigin::GetClassType(void)
{
	return this;
}
