#pragma once

#include "Interference.h"

#include <cmath>
#include <complex>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace networksim {

enum class BeamModel { None, Ideal, Codebook, Sweep };

inline BeamModel beamModel()
{
    static const auto model = [] {
        const char *selection = std::getenv("NETWORK_SIM_BEAM");
        const std::string_view name = selection ? selection : "none";
        if (name == "none") return BeamModel::None;
        if (name == "ideal") return BeamModel::Ideal;
        if (name == "codebook") return BeamModel::Codebook;
        if (name == "sweep") return BeamModel::Sweep;
        throw std::runtime_error("Unknown network-sim beam model");
    }();
    return model;
}

// Half-wavelength UPA (TR 38.901 element pattern) steered to (steerAzDeg, steerZenDeg), gain toward (azDeg, zenDeg) in dBi.
inline double beamPatternDb(double azDeg, double zenDeg, double steerAzDeg, double steerZenDeg, int rows, int cols)
{
    const double rad = 0.017453292519943295;
    const double h = azDeg / 65, v = (zenDeg - 90) / 65;
    const double element = 8 - std::min(std::min(12 * h * h, 30.0) + std::min(12 * v * v, 30.0), 30.0);
    const double dy = 3.141592653589793 * (std::sin(zenDeg * rad) * std::sin(azDeg * rad)
            - std::sin(steerZenDeg * rad) * std::sin(steerAzDeg * rad));
    const double dz = 3.141592653589793 * (std::cos(zenDeg * rad) - std::cos(steerZenDeg * rad));
    std::complex<double> columns = 0, rowSum = 0;
    for (int n = 0; n < cols; ++n) columns += std::polar(1.0, n * dy);
    for (int m = 0; m < rows; ++m) rowSum += std::polar(1.0, m * dz);
    return element + 10 * std::log10(std::max(std::norm(columns * rowSum), 1e-10) / (rows * cols));
}

struct BeamConfig {
    int rows, cols, count;
    int64_t periodNs;
    std::vector<double> boresight, traceGain;
};

inline const BeamConfig& beamConfig()
{
    static const BeamConfig config = [] {
        BeamConfig c{static_cast<int>(envNumber("NETWORK_SIM_BEAM_ROWS")), static_cast<int>(envNumber("NETWORK_SIM_BEAM_COLS")),
                static_cast<int>(envNumber("NETWORK_SIM_BEAM_COUNT")), static_cast<int64_t>(envNumber("NETWORK_SIM_BEAM_PERIOD_NS")), {}, {}};
        for (auto [name, values] : {std::make_pair("NETWORK_SIM_BEAM_BORESIGHT", &c.boresight),
                                    std::make_pair("NETWORK_SIM_BEAM_TRACE_GAIN", &c.traceGain)}) {
            std::stringstream list(std::getenv(name));
            for (std::string item; std::getline(list, item, ',');)
                values->push_back(std::stod(item));
        }
        return c;
    }();
    return config;
}

// A site has three panels, facing 0, 120 and 240 degrees from its boresight. azDeg is relative to the panel.
struct BeamSteer {
    double azDeg, zenDeg;
    int panel, index;
};

inline double steeredGainDb(double azDeg, double zenDeg, const BeamSteer& steer)
{
    const auto& c = beamConfig();
    return beamPatternDb(std::remainder(azDeg - 120 * steer.panel, 360), zenDeg, steer.azDeg, steer.zenDeg, c.rows, c.cols);
}

inline BeamSteer exactSteer(double azDeg, double zenDeg)
{
    const int panel = (std::lround(azDeg / 120) + 3) % 3;
    return {std::remainder(azDeg - 120 * panel, 360), zenDeg, panel, -1};
}

// Best beam of the nearest panel. The panels mirror each other, so no other panel has a better one.
inline BeamSteer codebookSteer(double azDeg, double zenDeg)
{
    const auto& c = beamConfig();
    const int panel = exactSteer(azDeg, zenDeg).panel;
    BeamSteer best{};
    double bestDb = -1e300;
    for (int k = 0; k < c.count; ++k)
        for (int j = 0; j < c.rows; ++j) {
            // Even steps in cos(zenith) below the horizon. A single row cannot tilt.
            const double zenith = c.rows == 1 ? 90 : std::acos(-(j + 0.5) / c.rows) * 57.29577951308232;
            const BeamSteer beam{-60 + 120 * (k + 0.5) / c.count, zenith, panel, (panel * c.count + k) * c.rows + j};
            const double db = steeredGainDb(azDeg, zenDeg, beam);
            if (db > bestDb) {
                bestDb = db;
                best = beam;
            }
        }
    return best;
}

inline std::map<uint64_t, BeamSteer>& lastServed()
{
    static std::map<uint64_t, BeamSteer> served;
    return served;
}

// Azimuth from the boresight and zenith (degrees) of the UE as seen from gNB `gnb` (MacNodeId, so cell index + 1).
template <class C>
std::pair<double, double> beamAngles(uint64_t gnb, const C& gnbPos, const C& uePos)
{
    const double dx = uePos.x - gnbPos.x, dy = uePos.y - gnbPos.y, dz = uePos.z - gnbPos.z;
    const double distance = std::sqrt(dx * dx + dy * dy + dz * dz);
    const double deg = 57.29577951308232;
    return {std::remainder(std::atan2(dy, dx) * deg - beamConfig().boresight.at(gnb - 1), 360),
            distance == 0 ? 90 : std::acos(dz / distance) * deg};
}

// Beam gain, less the antenna gain that a generated trace already contains for this gNB.
template <class C>
double beamGainDb(uint64_t gnb, uint64_t ue, const C& gnbPos, const C& uePos, int64_t timeNs, const char *ueName)
{
    static std::map<std::pair<uint64_t, uint64_t>, std::pair<int64_t, BeamSteer>> held;
    const auto& c = beamConfig();
    const auto angles = beamAngles(gnb, gnbPos, uePos);
    const double az = angles.first, zen = angles.second;
    BeamSteer steer = exactSteer(az, zen);
    if (beamModel() == BeamModel::Codebook) {
        steer = codebookSteer(az, zen);
    }
    else if (beamModel() == BeamModel::Sweep) {
        auto& [epoch, beam] = held.try_emplace(std::make_pair(gnb, ue), -1, steer).first->second;
        if (epoch != timeNs / c.periodNs) {
            epoch = timeNs / c.periodNs;
            beam = codebookSteer(az, zen);
        }
        steer = beam;
    }
    const double gain = steeredGainDb(az, zen, steer);
    if (ueName) {
        lastServed()[gnb] = steer;
        static std::ofstream out(std::getenv("NETWORK_SIM_BEAM_CSV"));
        if (!out)
            throw std::runtime_error("Cannot write beam observations");
        out << timeNs << ",gnb[" << gnb - 1 << "]," << ueName << ',' << steer.index << ',' << gain << std::endl;
    }
    return gain - c.traceGain.at(gnb - 1);
}

// Gain of gNB `gnb` toward a UE it is not serving: its last served beam, or one element if it has served nobody.
template <class C>
double interfererBeamGainDb(uint64_t gnb, const C& gnbPos, const C& uePos)
{
    const auto [az, zen] = beamAngles(gnb, gnbPos, uePos);
    const auto served = lastServed().find(gnb);
    const double local = exactSteer(az, zen).azDeg;
    return (served == lastServed().end() ? beamPatternDb(local, zen, local, zen, 1, 1)
                                         : steeredGainDb(az, zen, served->second)) - beamConfig().traceGain.at(gnb - 1);
}

} // namespace networksim
