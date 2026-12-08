#pragma once
#include "TraceTable.h"
#include <cstdlib>
#include <iomanip>

namespace networksim {
inline const char *traceFile()
{
    return std::getenv("NETWORK_SIM_TRACE");
}

inline double attenuation(const char *site, const char *tx, const char *rx, int64_t hz,
                          int64_t ns, double txPower)
{
    static const TraceTable trace(traceFile());
    static std::ofstream log;
    if (!log.is_open()) {
        if (const auto filename = std::getenv("NETWORK_SIM_RADIO"))
            log.open(filename);
        if (!log)
            throw std::runtime_error("Cannot open trace radio log");
    }
    const double gain = trace.gain(tx, rx, hz, ns);
    log << ns << ',' << tx << ',' << rx << ',' << std::setprecision(17)
        << txPower + gain << ',' << site << '\n';
    return -gain;
}
}
