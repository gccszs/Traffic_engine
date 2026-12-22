#pragma once

class CDest
{
public:
	CDest(int Located_Link_ID, int Located_Cell_ID);
	~CDest(void);

	int Located_Link_ID;
	int Located_Cell_ID;
    int exited_count = 0;
};
