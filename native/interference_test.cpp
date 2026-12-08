#include "Interference.h"

#include <cmath>
#include <cstdlib>

using namespace networksim;

int main()
{
    if (parseInterferenceModel("aggregate") != InterferenceModel::Aggregate
            || !includesNeighbor(InterferenceModel::Aggregate, true, false)
            || includesNeighbor(InterferenceModel::Overlap, true, false)
            || !includesNeighbor(InterferenceModel::Overlap, true, true)
            || includesNeighbor(InterferenceModel::Aggregate, false, false))
        return 1;
    if (fadingPower(1, 1, 0) != 1 || std::abs(fadingPower(0, 0, 3) - 0.75) > 1e-12
            || std::abs(addRatiosDb(-3500, -3500) + 3496.98970004336) > 1e-10
            || previousSlot(999999) != 0 || previousSlot(2000000) != 1)
        return 2;

    setenv("NETWORK_SIM_FADING_SEED", "17", 1);
    setenv("NETWORK_SIM_RICIAN_K_DB", "6", 1);
    for (const auto model : {InterferenceModel::Rayleigh, InterferenceModel::Rician}) {
        const double first = linkFadingPower(model, 1, 9, 2);
        if (first != linkFadingPower(model, 1, 9, 2) ||
                first == linkFadingPower(model, 1, 9, 3) ||
                first == linkFadingPower(model, 2, 9, 2))
            return 3;
        double mean = 0;
        for (uint64_t slot = 0; slot < 20000; ++slot)
            mean += linkFadingPower(model, 1, 9, slot) / 20000;
        if (std::abs(mean - 1) > 0.03)
            return 4;
    }
}
