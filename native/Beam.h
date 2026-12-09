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
    std::vector<double> boresight;
};

inline const BeamConfig& beamConfig()
{
    static const BeamConfig config = [] {
        BeamConfig c{static_cast<int>(envNumber("NETWORK_SIM_BEAM_ROWS")), static_cast<int>(envNumber("NETWORK_SIM_BEAM_COLS")),
                static_cast<int>(envNumber("NETWORK_SIM_BEAM_COUNT")), static_cast<int64_t>(envNumber("NETWORK_SIM_BEAM_PERIOD_NS")), {}};
        std::stringstream list(std::getenv("NETWORK_SIM_BEAM_BORESIGHT"));
        for (std::string item; std::getline(list, item, ',');)
            c.boresight.push_back(std::stod(item));
        return c;
    }();
    return config;
}

struct BeamSteer {
    double azDeg, zenDeg;
    int index;
};

inline std::map<uint64_t, BeamSteer>& lastServed()
{
    static std::map<uint64_t, BeamSteer> served;
    return served;
}

// Local azimuth/zenith (degrees) of the UE as seen from gNB `gnb` (MacNodeId, so cell index + 1).
template <class C>
std::pair<double, double> beamAngles(uint64_t gnb, const C& gnbPos, const C& uePos)
{
    const double dx = uePos.x - gnbPos.x, dy = uePos.y - gnbPos.y, dz = uePos.z - gnbPos.z;
    const double distance = std::sqrt(dx * dx + dy * dy + dz * dz);
    const double deg = 57.29577951308232;
    return {std::remainder(std::atan2(dy, dx) * deg - beamConfig().boresight.at(gnb - 1), 360),
            distance == 0 ? 90 : std::acos(dz / distance) * deg};
}

template <class C>
double beamGainDb(uint64_t gnb, uint64_t ue, const C& gnbPos, const C& uePos, int64_t timeNs, const char *ueName)
{
    static std::map<std::pair<uint64_t, uint64_t>, std::pair<int64_t, BeamSteer>> held;
    const auto& c = beamConfig();
    const auto angles = beamAngles(gnb, gnbPos, uePos);
    const double az = angles.first, zen = angles.second;
    const auto bestBeam = [&] {
        BeamSteer best{0, 90, -1};
        double bestDb = -1e300;
        for (int k = 0; k < c.count; ++k) {
            const double steer = -60 + 120 * (k + 0.5) / c.count;
            const double db = beamPatternDb(az, zen, steer, 90, c.rows, c.cols);
            if (db > bestDb) {
                bestDb = db;
                best = {steer, 90, k};
            }
        }
        return best;
    };
    BeamSteer steer{az, zen, -1};
    if (beamModel() == BeamModel::Codebook) {
        steer = bestBeam();
    }
    else if (beamModel() == BeamModel::Sweep) {
        auto& [epoch, beam] = held.try_emplace(std::make_pair(gnb, ue), -1, steer).first->second;
        if (epoch != timeNs / c.periodNs) {
            epoch = timeNs / c.periodNs;
            beam = bestBeam();
        }
        steer = beam;
    }
    const double gain = beamPatternDb(az, zen, steer.azDeg, steer.zenDeg, c.rows, c.cols);
    if (ueName) {
        lastServed()[gnb] = steer;
        static std::ofstream out(std::getenv("NETWORK_SIM_BEAM_CSV"));
        if (!out)
            throw std::runtime_error("Cannot write beam observations");
        out << timeNs << ",gnb[" << gnb - 1 << "]," << ueName << ',' << steer.index << ',' << gain << std::endl;
    }
    return gain;
}

// Gain of gNB `gnb` toward a UE it is not serving: its last served beam, or one element if it has served nobody.
template <class C>
double interfererBeamGainDb(uint64_t gnb, const C& gnbPos, const C& uePos)
{
    const auto& c = beamConfig();
    const auto [az, zen] = beamAngles(gnb, gnbPos, uePos);
    const auto served = lastServed().find(gnb);
    if (served == lastServed().end())
        return beamPatternDb(az, zen, az, zen, 1, 1);
    return beamPatternDb(az, zen, served->second.azDeg, served->second.zenDeg, c.rows, c.cols);
}

} // namespace networksim
