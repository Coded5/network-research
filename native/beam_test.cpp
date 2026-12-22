#include "Beam.h"

#include <iterator>

using namespace networksim;

struct Point {
    double x, y, z;
};

int main()
{
    // Cell 1 faces 0 degrees. Cell 2 faces 90 degrees and has 15 dBi inside its trace.
    for (const char *setting : {"NETWORK_SIM_BEAM=sweep", "NETWORK_SIM_BEAM_ROWS=8", "NETWORK_SIM_BEAM_COLS=8",
                                "NETWORK_SIM_BEAM_COUNT=16", "NETWORK_SIM_BEAM_PERIOD_NS=1000",
                                "NETWORK_SIM_BEAM_BORESIGHT=0,90", "NETWORK_SIM_BEAM_TRACE_GAIN=0,15",
                                "NETWORK_SIM_BEAM_CSV=beam-fixture.csv"})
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

    // All around a 10 m site, the codebook stays close below exact steering, which never drops off behind a panel.
    for (double azimuth = -180; azimuth <= 180; azimuth += 1.5)
        for (double distance = 10; distance <= 500; distance *= 1.1) {
            const double zenith = std::acos(-8.5 / std::hypot(distance, 8.5)) * 57.29577951308232;
            const double exact = steeredGainDb(azimuth, zenith, exactSteer(azimuth, zenith));
            const double best = steeredGainDb(azimuth, zenith, codebookSteer(azimuth, zenith));
            if (best > exact + 1e-9 || best < exact - 2 || (distance > 30 && exact < 15))
                return 7;
        }

    // Panel 2, azimuth beam 0, first zenith beam: straight along -x, just below the horizon.
    const BeamSteer behind = codebookSteer(180, 93);
    if (behind.panel != 2 || behind.index != (2 * 16 + 0) * 8 + 0)
        return 8;

    // The beam replaces the antenna gain inside the trace, for the serving and the interfering signal.
    const double turned = beamGainDb(2, 4, gnb, Point{0, 10, 0}, 0, nullptr);
    if (std::abs(turned - (g0 - 15)) > 1e-9)
        return 9;
    if (std::abs(interfererBeamGainDb(2, gnb, Point{0, 10, 0}) - (8 - 15)) > 1e-9)
        return 10;
}
