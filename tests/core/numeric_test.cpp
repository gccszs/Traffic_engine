#include <cmath>
#include <limits>
#include <stdexcept>
#include <iostream>
#include "VehicleGenerating.h"
#include "CarFollowingModels.h"
#define CHECK(x) do { if (!(x)) throw std::runtime_error(#x); } while (0)
#include "Mobil.h"
int main() {
    const double nan = std::numeric_limits<double>::quiet_NaN();
    CHECK(Speed_From_Gipps(0, 5, 20, 5, 0) == 0);
    CHECK(Speed_From_Gipps(0, nan, 20, 5, 15) == 0);
    CHECK(Speed_From_Standard_IDM(10, 5, 10, 5, 15) == 0);
    CHECK(Speed_From_Standard_IDM(0, 5, 10, 5, 0) == 0);
    CHECK(Speed_From_Standard_IDM(0, 5, VEHICLE_LENGTH, 5, 15) == 0);
    const double idm_free = 5 + 1.7 * (1 - std::pow(5.0 / 15, 4) - std::pow(9.5 / (10000 - VEHICLE_LENGTH), 2));
    CHECK(std::abs(Speed_From_Standard_IDM(0, 5, 10000, 5, 15) - idm_free) < 1e-9);
    CHECK(Speed_From_Standard_IDM(0, 8, 30, 0, 15) < Speed_From_Standard_IDM(0, 8, 30, 8, 15));
    CHECK(Speed_From_VDR(10, 5, 10, 10) == 0);
    CHECK(Speed_From_VDR(10, 5, 11, 10) == 0);
    CHECK(Speed_From_Newell(20, 3) == 3);
    CHECK(Speed_From_Newell(-5, 3) == 0);
    // tau=1 sec means tau/2=0.5, not integer zero.
    const double vfree = std::ceil(4 + 2.5*1.7*(1-4.0/15)*std::sqrt(0.025+4.0/15));
    const double vsafe = std::floor(-3 + std::sqrt(9 + 3*(2*(12-VEHICLE_LENGTH)-4+4.0/2.8)));
    CHECK(mobil::safe(2,2,0,-3.9));
    CHECK(!mobil::safe(1.9,5,0,0));
    CHECK(!mobil::safe(5,1.9,0,0));
    CHECK(!mobil::safe(5,5,0,-4.0));
    CHECK(mobil::incentive(0,1,0,0,0,-3) < mobil::threshold);
    CHECK(mobil::incentive(0,1,0,1,0,-1) > mobil::threshold);
    CHECK(Speed_From_Gipps(0,4,12,2,15) == std::fmax(0.0,std::fmin(vfree,vsafe)));
    for (int gap=-1; gap<80; ++gap) for (int speed=0; speed<20; ++speed) {
        double g=Speed_From_Gipps(0,speed,gap,3,15);
        double i=Speed_From_Standard_IDM(0,speed,gap,3,15);
        int c=Speed_From_VDR(0,speed,gap,15);
        CHECK(std::isfinite(g) && g>=0 && g<=15);
        CHECK(std::isfinite(i) && i>=0 && i<=15);
        CHECK(c>=0 && c<=15);
    }
    CHECK(!VehicleGenModel::from(0,0,0));
    for (int policy=0; policy<4; ++policy) {
        auto model=VehicleGenModel::from(policy,60,2);
        CHECK(model);
        for (int j=0;j<1000;++j) { double x=(*model)(); CHECK(std::isfinite(x) && x>=0); }
    }
    bool threw=false;
    try { VehicleGenModel::from(2,60,0); } catch (const std::invalid_argument&) { threw=true; }
    CHECK(threw);
    threw=false;
    try { VehicleGenModel::from(0,-1,0); } catch (const std::invalid_argument&) { threw=true; }
    CHECK(threw);
    threw=false;
    try { GammaInterval bad(0,1); } catch (const std::invalid_argument&) { threw=true; }
    CHECK(threw);
    // A normal interval must never schedule the next departure in the past.
    NormalInterval normal(0.1,5);
    for (int j=0;j<10000;++j) CHECK(normal()>0);
    std::cout << "Core numeric regression passed\n";
}
