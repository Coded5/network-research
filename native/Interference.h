#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <stdexcept>
#include <string_view>

namespace networksim {

enum class InterferenceModel { Native, Constant, Aggregate, Overlap, Rayleigh, Rician };

inline InterferenceModel parseInterferenceModel(std::string_view model)
{
    if (model == "native") return InterferenceModel::Native;
    if (model == "constant") return InterferenceModel::Constant;
    if (model == "aggregate") return InterferenceModel::Aggregate;
    if (model == "overlap") return InterferenceModel::Overlap;
    if (model == "rayleigh") return InterferenceModel::Rayleigh;
    if (model == "rician") return InterferenceModel::Rician;
    throw std::runtime_error("Unknown network-sim interference model");
}

inline InterferenceModel interferenceModel()
{
    static const auto model = [] {
        const char *selection = std::getenv("NETWORK_SIM_INTERFERENCE");
        return parseInterferenceModel(selection ? selection : "native");
    }();
    return model;
}

inline bool usesFading(InterferenceModel model)
{
    return model == InterferenceModel::Rayleigh || model == InterferenceModel::Rician;
}

inline double envNumber(const char *name)
{
    const char *value = std::getenv(name);
    if (!value)
        throw std::runtime_error(name);
    char *end;
    const double result = std::strtod(value, &end);
    if (end == value || *end || !std::isfinite(result))
        throw std::runtime_error(name);
    return result;
}

inline double constantInterferenceW()
{
    static const double watts = envNumber("NETWORK_SIM_CONSTANT_W");
    if (watts < 0)
        throw std::runtime_error("Constant interference must be nonnegative");
    return watts;
}

inline bool includesNeighbor(InterferenceModel model, bool slotActive, bool rbActive)
{
    return model == InterferenceModel::Aggregate ? slotActive : rbActive;
}

inline double fadingPower(double x, double y, double k)
{
    return (std::pow(x + std::sqrt(2 * k), 2) + y * y) / (2 * (1 + k));
}

inline uint64_t mix(uint64_t value)
{
    value += 0x9e3779b97f4a7c15ULL;
    value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
    value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
    return value ^ (value >> 31);
}

inline double openUnit(uint64_t bits)
{
    return (static_cast<double>(bits >> 12) + 0.5) * 0x1p-52;
}

inline double linkFadingPower(InterferenceModel model, uint64_t tx, uint64_t rx, uint64_t slot)
{
    if (!usesFading(model))
        return 1;
    static const auto seed = static_cast<uint64_t>(envNumber("NETWORK_SIM_FADING_SEED"));
    // Order-independent samples, shared by both variants for an identical seed and link.
    const auto key = mix(mix(mix(mix(seed) ^ tx) ^ rx) ^ slot);
    const double radius = std::sqrt(-2 * std::log(openUnit(key)));
    const double angle = 6.283185307179586 * openUnit(mix(key));
    double k = 0;
    if (model == InterferenceModel::Rician) {
        static const double ricianK = std::pow(10.0, envNumber("NETWORK_SIM_RICIAN_K_DB") / 10);
        k = ricianK;
    }
    return fadingPower(radius * std::cos(angle), radius * std::sin(angle), k);
}

inline uint64_t previousSlot(int64_t timeNs)
{
    return static_cast<uint64_t>(std::max<int64_t>(0, timeNs / 1000000 - 1));
}

inline bool recordsInterference()
{
    return std::getenv("NETWORK_SIM_INTERFERENCE_CSV") != nullptr;
}

inline double addRatiosDb(double firstDb, double secondDb)
{
    const double larger = std::max(firstDb, secondDb);
    const double smaller = std::min(firstDb, secondDb);
    return larger + 10 * std::log10(1 + std::pow(10.0, (smaller - larger) / 10));
}

inline void recordInterference(int64_t timeNs, const char *tx, const char *rx, unsigned int rbCount,
                               double sumInterferenceW, double sumSinrDb)
{
    static std::ofstream out(std::getenv("NETWORK_SIM_INTERFERENCE_CSV"));
    if (!out)
        throw std::runtime_error("Cannot write interference observations");
    out << timeNs << ',' << tx << ',' << rx << ',' << rbCount << ',' << std::setprecision(17)
        << sumInterferenceW / rbCount << ',' << sumSinrDb - 10 * std::log10(rbCount) << '\n';
}

} // namespace networksim
