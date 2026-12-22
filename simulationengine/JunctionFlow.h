#pragma once
class CCross_Lane;
void ResolveJunctionRequests();
int ConnectorAdvance(const CCross_Lane& lane, double speed);
class CVeh;
bool BoundaryQueueFull(const CVeh& car);
