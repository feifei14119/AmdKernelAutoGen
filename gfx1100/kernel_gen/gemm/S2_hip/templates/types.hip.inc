#include <hip/hip_runtime.h>

namespace {
// ---- Wave32 geometry and register vectors ---------------------------------
using Half8 = _Float16 __attribute__((ext_vector_type(8)));
using Half16 = _Float16 __attribute__((ext_vector_type(16)));
using Float8 = float __attribute__((ext_vector_type(8)));

constexpr unsigned kWaveTileM = TileM / WaveM;
constexpr unsigned kWaveTileN = TileN / WaveN;
constexpr unsigned kWmmaM = 16;
constexpr unsigned kWmmaN = 16;
constexpr unsigned kWmmaK = 16;
constexpr unsigned kRepeatM = kWaveTileM / kWmmaM;
constexpr unsigned kRepeatN = kWaveTileN / kWmmaN;
constexpr unsigned kPackK = 8;
constexpr unsigned kPacks = TileK / kPackK;
