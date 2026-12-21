#pragma once
#include <cstddef>
class CCell;

// All scene construction runs on the engine worker. The budget guards growth
// during loading, not the working set of the UI or the recording process.
void BeginNetwork();
void ClearNetwork();
void ChargeNetwork(size_t count, size_t bytes);
CCell* NewCell(double x = -1, double y = -1, int id = -1);
int CellCount(double count);
