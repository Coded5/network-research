#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

class TraceTable {
    using Key = std::tuple<std::string, std::string, int64_t>;
    using Sample = std::pair<int64_t, double>;
    std::map<Key, std::vector<Sample>> links;

public:
    explicit TraceTable(const std::string& file)
    {
        std::ifstream in(file);
        if (!in)
            throw std::runtime_error("Cannot open gain table: " + file);
        std::string line;
        while (std::getline(in, line)) {
            std::istringstream row(line);
            std::string tx, rx, frequency, stamp, gain;
            if (!std::getline(row, tx, ',') || !std::getline(row, rx, ',') ||
                !std::getline(row, frequency, ',') || !std::getline(row, stamp, ',') ||
                !std::getline(row, gain) || tx.empty() || rx.empty())
                throw std::runtime_error("Invalid gain row");
            size_t used;
            const auto hz = std::stoll(frequency, &used);
            if (used != frequency.size() || hz <= 0)
                throw std::runtime_error("Invalid carrier frequency");
            const auto time = std::stoll(stamp, &used);
            if (used != stamp.size())
                throw std::runtime_error("Invalid gain timestamp");
            const double db = std::stod(gain, &used);
            if (used != gain.size() || !std::isfinite(db))
                throw std::runtime_error("Invalid gain");
            auto& samples = links[{tx, rx, hz}];
            if ((samples.empty() && time != 0) || (!samples.empty() && time <= samples.back().first))
                throw std::runtime_error("Invalid gain timestamps");
            samples.emplace_back(time, db);
        }
        if (links.empty() || in.bad())
            throw std::runtime_error("Empty or unreadable gain table");
    }

    double gain(const std::string& tx, const std::string& rx, int64_t hz, int64_t ns) const
    {
        const auto link = links.find({tx, rx, hz});
        if (link == links.end())
            throw std::runtime_error("Unknown trace link: " + tx + " -> " + rx);
        const auto& samples = link->second;
        if (ns < 0 || ns > samples.back().first)
            throw std::runtime_error("Trace query outside time coverage");
        const auto next = std::upper_bound(samples.begin(), samples.end(), ns,
            [](int64_t time, const Sample& sample) { return time < sample.first; });
        return std::prev(next)->second;
    }
};
