#pragma once
#include <memory>
struct Struct_Shortest_Path;
std::shared_ptr<Struct_Shortest_Path> DepartureRoute(std::shared_ptr<Struct_Shortest_Path> path);
class CCross_Lane;
void ResolveJunctionRequests();
int ConnectorAdvance(const CCross_Lane& lane, double speed);
class CVeh;
bool BoundaryQueueFull(const CVeh& car);
