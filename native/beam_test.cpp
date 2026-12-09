#include "Beam.h"

#include <iterator>

using namespace networksim;

struct Point {
    double x, y, z;
};

int main()
{
    for (const char *setting : {"NETWORK_SIM_BEAM=sweep", "NETWORK_SIM_BEAM_ROWS=8", "NETWORK_SIM_BEAM_COLS=8",
                                "NETWORK_SIM_BEAM_COUNT=16", "NETWORK_SIM_BEAM_PERIOD_NS=1000",
                                "NETWORK_SIM_BEAM_BORESIGHT=0", "NETWORK_SIM_BEAM_CSV=beam-fixture.csv"})
        putenv(const_cast<char *>(setting));

    const double peak = 8 + 10 * std::log10(64);
    if (beamModel() != BeamModel::Sweep || std::abs(beamPatternDb(0, 90, 0, 90, 8, 8) - peak) > 1e-9
            || std::abs(beamPatternDb(0, 90, 0, 90, 1, 1) - 8) > 1e-9)
        return 1;
    if (beamPatternDb(30, 90, 0, 90, 8, 8) >= peak - 10)
        return 2;

    const Point gnb{0, 0, 0};
    const double g0 = beamGainDb(1, 2, gnb, Point{10, 0, 0}, 0, "ue[0]");
    const double g1 = beamGainDb(1, 2, gnb, Point{10, 10, 0}, 500, "ue[0]");
    const double g2 = beamGainDb(1, 2, gnb, Point{10, 10, 0}, 1000, "ue[0]");
    if (g1 >= g0 - 3 || g2 <= g1)
        return 3;
    if (std::abs(interfererBeamGainDb(1, gnb, Point{10, 10, 0}) - g2) > 1e-9)
        return 4;

    if (!std::isfinite(beamGainDb(1, 3, gnb, gnb, 0, nullptr))
            || !std::isfinite(beamGainDb(1, 3, gnb, Point{0, 0, -5}, 0, nullptr)))
        return 5;

    std::ifstream in("beam-fixture.csv");
    const std::string csv((std::istreambuf_iterator<char>(in)), {});
    if (csv.find(",gnb[0],ue[0],") == std::string::npos)
        return 6;
}
