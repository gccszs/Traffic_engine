#pragma once
#include <string>
using namespace std;
class SimTime
{
private:
	unsigned int m_hours;
	unsigned int m_minutes;
	unsigned int m_seconds;
public:
	SimTime(unsigned int seconds);
	SimTime();

	SimTime(unsigned int hours, unsigned int minutes, unsigned int seconds);

	void setTime(unsigned int seconds);

	void setTime(unsigned int hours, unsigned int minutes, unsigned int seconds);

	void setHours(unsigned int hours);

	void setMinutes(unsigned int minutes);

	void setSeconds(unsigned int seconds);

	unsigned int getHours();

	unsigned int getMinutes();

	unsigned int getSeconds();

	unsigned long getSecondsTotal();

	string getTimeStr();
};

