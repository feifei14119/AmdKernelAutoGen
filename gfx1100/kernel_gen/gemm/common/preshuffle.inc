// Host-side FP16 RCR packing. CPU references retain the original padded matrices.
#pragma once
#include <algorithm>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

struct InputPacking {
    unsigned a = 0, b = 0;

    explicit InputPacking(const std::string& symbol) {
        const auto start = symbol.find("_pack");
        if (start == std::string::npos) return;
        const auto end = symbol.find('_', start + 5);
        const auto digits = symbol.find_first_of("0123456789", start + 5);
        if (end == std::string::npos || digits >= end || symbol.find("_pack", end) != std::string::npos)
            throw std::invalid_argument("invalid packing tag");
        const auto sides = symbol.substr(start + 5, digits - start - 5);
        const auto width = symbol.substr(digits, end - digits);
        const auto tile = std::stoul(width);
        if ((sides != "A" && sides != "B" && sides != "AB") ||
            !tile || tile % 16 || tile > std::numeric_limits<unsigned>::max() ||
            std::to_string(tile) != width)
            throw std::invalid_argument("invalid packing contract");
        if (sides.front() == 'A') a = tile;
        if (sides.back() == 'B') b = tile;
    }
};

// Logical [rows,K] to compact [K/TileK,rows,TileK]. Padding moves to the end.
template<class T>
static std::vector<T> packPanels(const std::vector<T>& raw, unsigned rows,
                                 unsigned k, unsigned ld, unsigned tile) {
    if (!tile) return {};
    if (sizeof(T) != 2 || !rows || !k || k % tile || ld < k ||
        raw.size() != size_t(rows) * ld ||
        size_t(rows) * k > (size_t(1) << 32) / sizeof(T))
        throw std::invalid_argument("invalid packed panel dimensions");
    std::vector<T> out(raw.size());
    for (unsigned q = 0; q < k; q += tile)
        for (unsigned i = 0; i < rows; ++i)
            std::copy_n(raw.data() + size_t(i) * ld + q, tile,
                        out.data() + size_t(q) * rows + size_t(i) * tile);
    return out;
}
