// Host-side FP16 RCR packing. CPU references retain the original padded matrices.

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

// Generic gfx1100 ASM host tool with three independent modes:
//   --verify  validate metadata, run once, check C elements and padding against CPU reference
//   --bench   validate metadata, run multi-round HIP-event timing (optional cache check)
//   --trace   validate metadata, run clean warmup + traced dispatches for rocprofv3 --att
// Also keeps --dispatch-probe for hardware calibration provenance.
#include <amd_comgr/amd_comgr.h>
#include <hip/hip_runtime.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <random>
#include <set>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

static void check(hipError_t status, const char* action) {
    if (status != hipSuccess)
        throw std::runtime_error(std::string(action) + " " + hipGetErrorString(status));
}
static void check(amd_comgr_status_t status, const char* action) {
    if (status != AMD_COMGR_STATUS_SUCCESS)
        throw std::runtime_error(std::string("invalid code object: ") + action);
}
#define CHECK(f) check((f), #f)

struct Shape {
    unsigned m, n, k, lda, ldb, ldc;
    std::string layout;
};

struct Kernel {
    std::string symbol;
    unsigned grid, threads, lds;
    hipFunction_t fn{};
};

struct CompiledInfo {
    std::vector<std::pair<std::string, unsigned long>> fields;
};

struct Metadata {
    amd_comgr_metadata_node_t node{};
    explicit Metadata(amd_comgr_data_t data) { CHECK(amd_comgr_get_data_metadata(data, &node)); }
    Metadata(const Metadata& parent, const char* key) {
        CHECK(amd_comgr_metadata_lookup(parent.node, key, &node));
    }
    Metadata(const Metadata& parent, size_t index) {
        CHECK(amd_comgr_index_list_metadata(parent.node, index, &node));
    }
    Metadata(const Metadata&) = delete;
    Metadata& operator=(const Metadata&) = delete;
    ~Metadata() { amd_comgr_destroy_metadata(node); }

    size_t count() const {
        size_t n;
        CHECK(amd_comgr_get_metadata_list_size(node, &n));
        return n;
    }
    bool has(const char* key) const {
        amd_comgr_metadata_node_t field{};
        if (amd_comgr_metadata_lookup(node, key, &field) != AMD_COMGR_STATUS_SUCCESS) return false;
        amd_comgr_destroy_metadata(field);
        return true;
    }
    std::string get(const char* key) const {
        Metadata field(*this, key);
        size_t n;
        CHECK(amd_comgr_get_metadata_string(field.node, &n, nullptr));
        std::vector<char> text(n + 1);
        CHECK(amd_comgr_get_metadata_string(field.node, &n, text.data()));
        return text.data();
    }
    unsigned long number(const char* key) const { return std::stoul(get(key)); }
};

static CompiledInfo validateMetadata(const std::string& bytes, const Kernel& kernel) {
    amd_comgr_data_t data{};
    CHECK(amd_comgr_create_data(AMD_COMGR_DATA_KIND_EXECUTABLE, &data));
    CompiledInfo info;
    try {
        CHECK(amd_comgr_set_data(data, bytes.size(), bytes.data()));
        Metadata root(data);
        const auto target = root.get("amdhsa.target");
        if (target.substr(0, target.find(':')) != "amdgcn-amd-amdhsa--gfx1100")
            throw std::runtime_error("expected a gfx1100 code object");
        Metadata kernels(root, "amdhsa.kernels");
        bool found = false;
        for (size_t i = 0; i < kernels.count(); ++i) {
            Metadata entry(kernels, i);
            if (entry.get(".name") != kernel.symbol) continue;
            found = true;
            if (entry.number(".wavefront_size") != 32 ||
                entry.number(".max_flat_workgroup_size") < kernel.threads)
                throw std::runtime_error("wave size or workgroup limit incompatible with plan");
            auto lds = entry.number(".group_segment_fixed_size");
            if (lds != kernel.lds)
                throw std::runtime_error("LDS mismatch: compiled " + std::to_string(lds) +
                                         ", plan " + std::to_string(kernel.lds));
            Metadata args(entry, ".args");
            size_t n = 0;
            for (size_t j = 0; j < args.count(); ++j) {
                Metadata arg(args, j);
                const auto kind = arg.get(".value_kind");
                if (kind.rfind("hidden_", 0) == 0) continue;
                if (n >= 9 || kind != (n < 3 ? "global_buffer" : "by_value") ||
                    arg.number(".size") != (n < 3 ? 8 : 4) ||
                    arg.number(".offset") != (n < 3 ? 8 * n : 12 + 4 * n))
                    throw std::runtime_error("GEMM ABI mismatch at argument " + std::to_string(n));
                ++n;
            }
            if (n != 9) throw std::runtime_error("expected nine GEMM arguments");
            for (const char* field : {".group_segment_fixed_size", ".wavefront_size",
                                      ".max_flat_workgroup_size", ".vgpr_count", ".sgpr_count",
                                      ".private_segment_fixed_size", ".vgpr_spill_count",
                                      ".sgpr_spill_count"}) {
                if (!entry.has(field)) continue;
                info.fields.emplace_back(field + 1, entry.number(field));
            }
            break;
        }
        if (!found) throw std::runtime_error("kernel missing from code object: " + kernel.symbol);
    } catch (...) {
        amd_comgr_release_data(data);
        throw;
    }
    CHECK(amd_comgr_release_data(data));
    return info;
}

static void printCompiledJson(const CompiledInfo& info) {
    std::cout << "{";
    for (size_t i = 0; i < info.fields.size(); ++i) {
        if (i) std::cout << ",";
        std::cout << '"' << info.fields[i].first << "\":" << info.fields[i].second;
    }
    std::cout << "}";
}

static size_t indexOf(char layout, unsigned r, unsigned c, unsigned ld) {
    return layout == 'r' ? size_t(r) * ld + c : size_t(c) * ld + r;
}

static size_t storage(char layout, unsigned rows, unsigned cols, unsigned ld) {
    return size_t(layout == 'r' ? rows : cols) * ld;
}

template <class T>
static T encode(int v) {
    if constexpr (std::is_same_v<T, int8_t>) return static_cast<T>(v);
    float x = float(v) / 8;
    if constexpr (std::is_same_v<T, uint16_t>) {
        uint32_t bits;
        std::memcpy(&bits, &x, sizeof(x));
        return static_cast<uint16_t>(bits >> 16);  // BF16, exact for dyadic inputs
    }
    return static_cast<T>(x);
}

template <class T>
static float decode(T v) {
    if constexpr (std::is_same_v<T, uint16_t>) {
        uint32_t bits = uint32_t(v) << 16;
        float x;
        std::memcpy(&x, &bits, sizeof(x));
        return x;
    }
    return float(v);
}

template <class T>
static std::vector<T> makeInput(char layout, unsigned rows, unsigned cols, unsigned ld, unsigned seed) {
    std::mt19937 rng(seed);
    std::vector<T> result(storage(layout, rows, cols, ld), encode<T>(67));
    for (unsigned r = 0; r < rows; ++r)
        for (unsigned c = 0; c < cols; ++c)
            result[indexOf(layout, r, c, ld)] = encode<T>(int(rng() % 15) - 7);
    return result;
}

static void launchKernel(const Kernel& kernel, void** args) {
    CHECK(hipModuleLaunchKernel(kernel.fn, kernel.grid, 1, 1, kernel.threads, 1, 1, 0, nullptr,
                                args, nullptr));
}

// The primary timing protocol on gfx1100 displaces inputs across launches.
// Only useful A/B bytes count toward reuse distance, never padding or stores.
struct Rotation {
    static constexpr size_t target = 192ull << 20; // twice Navi31 Infinity Cache
    size_t copies, stride, cursor = 0, intervening;
    unsigned char* pool = nullptr;
    void* original[3];
    size_t offset[3];
    void** args;

    Rotation(void** argv, size_t a, size_t b, size_t c, size_t useful) : args(argv) {
        auto align = [](size_t n) { return (n + 255) & ~size_t(255); };
        offset[0] = 0;
        offset[1] = align(a);
        offset[2] = offset[1] + align(b);
        stride = offset[2] + align(c);
        copies = 2 + target / useful;
        intervening = (copies - 1) * useful;
        size_t avail, total;
        CHECK(hipMemGetInfo(&avail, &total));
        if (stride > avail / (copies - 1))
            throw std::runtime_error("insufficient memory for rotated GEMM benchmark");
        for (int j = 0; j < 3; ++j) original[j] = *static_cast<void**>(args[j]);
        CHECK(hipMalloc(&pool, stride * (copies - 1)));
        CHECK(hipMemcpyAsync(pool, original[0], a, hipMemcpyDeviceToDevice));
        CHECK(hipMemcpyAsync(pool + offset[1], original[1], b, hipMemcpyDeviceToDevice));
        for (size_t done = 1; done < copies - 1; done *= 2) {
            size_t batch = std::min(done, copies - 1 - done);
            CHECK(hipMemcpyAsync(pool + stride * done, pool, stride * batch, hipMemcpyDeviceToDevice));
        }
        CHECK(hipDeviceSynchronize());
    }
    void next() {
        for (int j = 0; j < 3; ++j)
            *static_cast<void**>(args[j]) = cursor ? pool + (cursor - 1) * stride + offset[j] : original[j];
        cursor = (cursor + 1) % copies;
    }
    void prime(const Kernel& kernel) {
        for (size_t i = 0; i < copies; ++i) {
            next();
            launchKernel(kernel, args);
        }
        CHECK(hipDeviceSynchronize());
    }
    void finish() {
        for (int j = 0; j < 3; ++j) *static_cast<void**>(args[j]) = original[j];
        CHECK(hipFree(pool));
    }
};

static double timedBatch(const Kernel& kernel, void** args, int repeats, hipEvent_t begin,
                         hipEvent_t end, Rotation* rotation = nullptr) {
    CHECK(hipEventRecord(begin, nullptr));
    for (int i = 0; i < repeats; ++i) {
        if (rotation) rotation->next();
        launchKernel(kernel, args);
    }
    CHECK(hipEventRecord(end, nullptr));
    CHECK(hipEventSynchronize(end));
    float ms = 0.f;
    CHECK(hipEventElapsedTime(&ms, begin, end));
    return double(ms) / repeats;
}

// Read every line with the compute units before the displaced-cache sample.
__global__ void sweepCache(uint4* data, unsigned count, unsigned* checksums, bool initialize) {
    unsigned id = blockIdx.x * blockDim.x + threadIdx.x;
    unsigned sum = 0;
    for (unsigned i = id; i < count; i += blockDim.x * gridDim.x) {
        if (initialize) {
            unsigned v = i * 2654435761u;
            data[i] = make_uint4(v, v ^ 0x92dab311u, ~v, v + i);
        } else {
            uint4 v = data[i];
            sum += (v.x ^ v.z) + v.y + v.w;
        }
    }
    checksums[id] = sum;
}

static double median(std::vector<double> times) {
    std::sort(times.begin(), times.end());
    return (times[(times.size() - 1) / 2] + times[times.size() / 2]) / 2.0;
}

__global__ void emptyDispatch(void*, void*, void*, unsigned, unsigned, unsigned, unsigned, unsigned,
                              unsigned) {}

static void dispatchProbe() {
    Kernel k{"emptyDispatch", 1, 32, 0};
    CHECK(hipGetFuncBySymbol(&k.fn, reinterpret_cast<const void*>(emptyDispatch)));
    void* ptr = nullptr;
    unsigned n = 1;
    void* args[] = {&ptr, &ptr, &ptr, &n, &n, &n, &n, &n, &n};
    hipEvent_t begin{}, end{};
    CHECK(hipEventCreate(&begin));
    CHECK(hipEventCreate(&end));
    timedBatch(k, args, 128, begin, end);
    std::vector<double> samples;
    for (int i = 0; i < 9; ++i) samples.push_back(1000.0 * timedBatch(k, args, 128, begin, end));
    std::cout << median(samples) << '\n';
    CHECK(hipEventDestroy(begin));
    CHECK(hipEventDestroy(end));
}

template <class T, class Out>
static void runVerify(const Shape& s, const Kernel& kernel, const CompiledInfo& info,
                      const std::string& deviceLabel, uint64_t checkPoints) {
    const size_t na = storage(s.layout[0], s.m, s.k, s.lda);
    const size_t nb = storage(s.layout[1], s.k, s.n, s.ldb);
    const size_t nc = storage(s.layout[2], s.m, s.n, s.ldc);
    size_t freeBytes = 0, totalBytes = 0;
    CHECK(hipMemGetInfo(&freeBytes, &totalBytes));
    if (na + nb > freeBytes / sizeof(T) || nc > (freeBytes - (na + nb) * sizeof(T)) / sizeof(Out))
        throw std::runtime_error("matrices exceed available device memory");

    auto a = makeInput<T>(s.layout[0], s.m, s.k, s.lda, 182);
    auto b = makeInput<T>(s.layout[1], s.k, s.n, s.ldb, 721);
    std::vector<Out> out(nc);

    void *da = nullptr, *db = nullptr, *dc = nullptr;
    CHECK(hipMalloc(&da, na * sizeof(T)));
    CHECK(hipMalloc(&db, nb * sizeof(T)));
    CHECK(hipMalloc(&dc, nc * sizeof(Out)));
    InputPacking pack(kernel.symbol);
    const auto pa = packPanels(a, s.m, s.k, s.lda, pack.a);
    const auto pb = packPanels(b, s.n, s.k, s.ldb, pack.b);
    CHECK(hipMemcpy(da, pack.a ? pa.data() : a.data(), na * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemcpy(db, pack.b ? pb.data() : b.data(), nb * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemset(dc, 0x5a, nc * sizeof(Out)));

    unsigned m = s.m, n = s.n, k = s.k, lda = s.lda, ldb = s.ldb, ldc = s.ldc;
    void* args[] = {&da, &db, &dc, &m, &n, &k, &lda, &ldb, &ldc};
    launchKernel(kernel, args);
    CHECK(hipMemcpy(out.data(), dc, nc * sizeof(Out), hipMemcpyDeviceToHost));

    int activeBlocks = 0;
    CHECK(hipModuleOccupancyMaxActiveBlocksPerMultiprocessor(&activeBlocks, kernel.fn,
                                                             kernel.threads, 0));
    CHECK(hipFree(dc));
    CHECK(hipFree(db));
    CHECK(hipFree(da));

    const uint64_t totalOutputs = uint64_t(s.m) * s.n;
    const bool full = (checkPoints == 0 || checkPoints >= totalOutputs);
    uint64_t verified = 0;

    if (full) {
        // Pre-decode A[m,k] and B^T[n,k] into contiguous float buffers for fast double dot products.
        std::vector<float> ad(size_t(s.m) * s.k);
        std::vector<float> bt(size_t(s.n) * s.k);
        for (unsigned r = 0; r < s.m; ++r)
            for (unsigned kk = 0; kk < s.k; ++kk)
                ad[size_t(r) * s.k + kk] = decode(a[indexOf(s.layout[0], r, kk, s.lda)]);
        for (unsigned c = 0; c < s.n; ++c)
            for (unsigned kk = 0; kk < s.k; ++kk)
                bt[size_t(c) * s.k + kk] = decode(b[indexOf(s.layout[1], kk, c, s.ldb)]);

        for (unsigned r = 0; r < s.m; ++r) {
            const float* aRow = ad.data() + size_t(r) * s.k;
            for (unsigned c = 0; c < s.n; ++c) {
                const float* bRow = bt.data() + size_t(c) * s.k;
                double expected = 0.0;
                for (unsigned kk = 0; kk < s.k; ++kk)
                    expected += double(aRow[kk]) * double(bRow[kk]);
                double got = double(out[indexOf(s.layout[2], r, c, s.ldc)]);
                double tol = std::is_integral_v<Out> ? 0.0 : 2e-5 * std::max(1.0, std::abs(expected));
                if (!std::isfinite(got) || std::abs(got - expected) > tol) {
                    std::fprintf(stderr, "%s C[%u,%u] got %g expected %g\n", kernel.symbol.c_str(),
                                 r, c, got, expected);
                    throw std::runtime_error("GEMM correctness check failed");
                }
            }
        }
        verified = totalOutputs;
    } else {
        std::set<uint64_t> points;
        const std::vector<unsigned> edges = {0, 1, 15, 16, 31, 32, 63, 64, 127, 128};
        for (unsigned r : edges)
            for (unsigned c : edges)
                if (r < s.m && c < s.n) points.insert(uint64_t(r) * s.n + c);
        for (unsigned r : {0u, s.m / 2, s.m - 1})
            for (unsigned c : {0u, s.n / 2, s.n - 1})
                points.insert(uint64_t(r) * s.n + c);
        std::mt19937_64 rng(9837);
        while (points.size() < checkPoints) points.insert(rng() % totalOutputs);
        for (uint64_t idx : points) {
            unsigned r = unsigned(idx / s.n), c = unsigned(idx % s.n);
            double expected = 0.0;
            for (unsigned kk = 0; kk < s.k; ++kk)
                expected += double(decode(a[indexOf(s.layout[0], r, kk, s.lda)])) *
                            double(decode(b[indexOf(s.layout[1], kk, c, s.ldb)]));
            double got = double(out[indexOf(s.layout[2], r, c, s.ldc)]);
            double tol = std::is_integral_v<Out> ? 0.0 : 2e-5 * std::max(1.0, std::abs(expected));
            if (!std::isfinite(got) || std::abs(got - expected) > tol) {
                std::fprintf(stderr, "%s C[%u,%u] got %g expected %g\n", kernel.symbol.c_str(), r,
                             c, got, expected);
                throw std::runtime_error("GEMM correctness check failed");
            }
        }
        verified = points.size();
    }

    unsigned major = s.layout[2] == 'r' ? s.m : s.n;
    unsigned minor = s.layout[2] == 'r' ? s.n : s.m;
    for (unsigned i = 0; minor < s.ldc && i < major; ++i) {
        for (unsigned j = minor; j < s.ldc; ++j) {
            uint32_t bits = 0;
            std::memcpy(&bits, &out[size_t(i) * s.ldc + j], 4);
            if (bits != 0x5a5a5a5a)
                throw std::runtime_error(kernel.symbol + " overwrote C padding");
        }
    }

    std::cout << "{\"device\":\"" << deviceLabel << "\",\"compiled\":";
    printCompiledJson(info);
    std::cout << ",\"hip_active_blocks_per_mp\":" << activeBlocks
              << ",\"verification\":{\"mode\":\"" << (full ? "full" : "sampled")
              << "\",\"verified_outputs\":" << verified
              << ",\"total_outputs\":" << totalOutputs
              << ",\"padding_elements\":" << (nc - totalOutputs)
              << ",\"passed\":true}}\n";
}

template <class T, class Out>
static void runBench(const Shape& s, const Kernel& kernel, const CompiledInfo& info,
                     const hipDeviceProp_t& prop, const std::string& deviceLabel, int rounds,
                     int forcedRepeats, bool doCacheCheck) {
    const size_t na = storage(s.layout[0], s.m, s.k, s.lda);
    const size_t nb = storage(s.layout[1], s.k, s.n, s.ldb);
    const size_t nc = storage(s.layout[2], s.m, s.n, s.ldc);
    size_t freeBytes = 0, totalBytes = 0;
    CHECK(hipMemGetInfo(&freeBytes, &totalBytes));
    if (na + nb > freeBytes / sizeof(T) || nc > (freeBytes - (na + nb) * sizeof(T)) / sizeof(Out))
        throw std::runtime_error("matrices exceed available device memory");

    auto a = makeInput<T>(s.layout[0], s.m, s.k, s.lda, 182);
    auto b = makeInput<T>(s.layout[1], s.k, s.n, s.ldb, 721);

    void *da = nullptr, *db = nullptr, *dc = nullptr;
    CHECK(hipMalloc(&da, na * sizeof(T)));
    CHECK(hipMalloc(&db, nb * sizeof(T)));
    CHECK(hipMalloc(&dc, nc * sizeof(Out)));
    InputPacking pack(kernel.symbol);
    const auto pa = packPanels(a, s.m, s.k, s.lda, pack.a);
    const auto pb = packPanels(b, s.n, s.k, s.ldb, pack.b);
    CHECK(hipMemcpy(da, pack.a ? pa.data() : a.data(), na * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemcpy(db, pack.b ? pb.data() : b.data(), nb * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemset(dc, 0, nc * sizeof(Out)));

    unsigned m = s.m, n = s.n, k = s.k, lda = s.lda, ldb = s.ldb, ldc = s.ldc;
    void* args[] = {&da, &db, &dc, &m, &n, &k, &lda, &ldb, &ldc};

    int activeBlocks = 0;
    CHECK(hipModuleOccupancyMaxActiveBlocksPerMultiprocessor(&activeBlocks, kernel.fn,
                                                             kernel.threads, 0));

    hipEvent_t begin{}, end{};
    CHECK(hipEventCreate(&begin));
    CHECK(hipEventCreate(&end));

    // Warmup + pilot batch to calibrate repeats per timed round.
    Rotation inputs(args, na * sizeof(T), nb * sizeof(T), nc * sizeof(Out),
                    (size_t(m) + n) * k * sizeof(T));
    inputs.prime(kernel);
    double pilot = timedBatch(kernel, args, 4, begin, end, &inputs);
    int repeats = forcedRepeats > 0 ? forcedRepeats
                                    : std::clamp(int(2.0 / std::max(pilot, 0.001)), 1, 128);

    std::vector<double> msSamples;
    msSamples.reserve(size_t(rounds));
    for (int i = 0; i < rounds; ++i)
        msSamples.push_back(timedBatch(kernel, args, repeats, begin, end, &inputs));
    inputs.finish();

    std::vector<double> warmMs, displacedMs;
    unsigned sweepBytes = 0;
    if (doCacheCheck) {
        constexpr unsigned bytes = 192u << 20;
        constexpr unsigned count = bytes / sizeof(uint4);
        constexpr unsigned groups = 384, threads = 256;
        sweepBytes = bytes;
        uint4* buffer = nullptr;
        unsigned* checksums = nullptr;
        CHECK(hipMalloc(&buffer, bytes));
        CHECK(hipMalloc(&checksums, groups * threads * sizeof(unsigned)));
        sweepCache<<<groups, threads>>>(buffer, count, checksums, true);
        CHECK(hipGetLastError());
        warmMs.reserve(size_t(rounds));
        displacedMs.reserve(size_t(rounds));
        for (int i = 0; i < rounds; ++i) {
            double sample[2] = {0.0, 0.0};
            for (int j = 0; j < 2; ++j) {
                bool displaced = ((i + j) % 2) != 0;
                if (displaced) launchKernel(kernel, args);
                sweepCache<<<groups, threads>>>(buffer, count, checksums, false);
                CHECK(hipGetLastError());
                if (!displaced) launchKernel(kernel, args);
                sample[displaced ? 1 : 0] = timedBatch(kernel, args, 1, begin, end);
            }
            warmMs.push_back(sample[0]);
            displacedMs.push_back(sample[1]);
        }
        CHECK(hipFree(buffer));
        CHECK(hipFree(checksums));
    }

    CHECK(hipEventDestroy(begin));
    CHECK(hipEventDestroy(end));
    CHECK(hipFree(dc));
    CHECK(hipFree(db));
    CHECK(hipFree(da));

    std::cout << std::setprecision(9);
    std::cout << "{\"device\":\"" << deviceLabel << "\",\"device_props\":{"
              << "\"wgp\":" << prop.multiProcessorCount
              << ",\"shared_per_mp_B\":" << prop.sharedMemPerMultiprocessor
              << ",\"gfx_clock_khz\":" << prop.clockRate
              << ",\"mem_clock_khz\":" << prop.memoryClockRate
              << ",\"bus_width_bits\":" << prop.memoryBusWidth << "},\"compiled\":";
    printCompiledJson(info);
    std::cout << ",\"hip_active_blocks_per_mp\":" << activeBlocks
              << ",\"rotation\":{\"copies\":" << inputs.copies
              << ",\"intervening_bytes\":" << inputs.intervening << "}"
              << ",\"rounds\":" << rounds << ",\"repeats\":" << repeats << ",\"ms\":[";
    for (size_t i = 0; i < msSamples.size(); ++i) {
        if (i) std::cout << ",";
        std::cout << msSamples[i];
    }
    std::cout << "]";
    if (doCacheCheck) {
        std::cout << ",\"cache_check\":{\"sweep_bytes\":" << sweepBytes << ",\"warm_ms\":[";
        for (size_t i = 0; i < warmMs.size(); ++i) {
            if (i) std::cout << ",";
            std::cout << warmMs[i];
        }
        std::cout << "],\"displaced_ms\":[";
        for (size_t i = 0; i < displacedMs.size(); ++i) {
            if (i) std::cout << ",";
            std::cout << displacedMs[i];
        }
        std::cout << "]}";
    }
    std::cout << "}\n";
}

template <class T, class Out>
static void runTrace(const Shape& s, const Kernel& kernel, const CompiledInfo& info,
                     const std::string& deviceLabel, int warmup, int iters) {
    const size_t na = storage(s.layout[0], s.m, s.k, s.lda);
    const size_t nb = storage(s.layout[1], s.k, s.n, s.ldb);
    const size_t nc = storage(s.layout[2], s.m, s.n, s.ldc);
    size_t freeBytes = 0, totalBytes = 0;
    CHECK(hipMemGetInfo(&freeBytes, &totalBytes));
    if (na + nb > freeBytes / sizeof(T) || nc > (freeBytes - (na + nb) * sizeof(T)) / sizeof(Out))
        throw std::runtime_error("matrices exceed available device memory");

    auto a = makeInput<T>(s.layout[0], s.m, s.k, s.lda, 182);
    auto b = makeInput<T>(s.layout[1], s.k, s.n, s.ldb, 721);

    void *da = nullptr, *db = nullptr, *dc = nullptr;
    CHECK(hipMalloc(&da, na * sizeof(T)));
    CHECK(hipMalloc(&db, nb * sizeof(T)));
    CHECK(hipMalloc(&dc, nc * sizeof(Out)));
    InputPacking pack(kernel.symbol);
    const auto pa = packPanels(a, s.m, s.k, s.lda, pack.a);
    const auto pb = packPanels(b, s.n, s.k, s.ldb, pack.b);
    CHECK(hipMemcpy(da, pack.a ? pa.data() : a.data(), na * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemcpy(db, pack.b ? pb.data() : b.data(), nb * sizeof(T), hipMemcpyHostToDevice));
    CHECK(hipMemset(dc, 0, nc * sizeof(Out)));

    unsigned m = s.m, n = s.n, k = s.k, lda = s.lda, ldb = s.ldb, ldc = s.ldc;
    void* args[] = {&da, &db, &dc, &m, &n, &k, &lda, &ldb, &ldc};

    int activeBlocks = 0;
    CHECK(hipModuleOccupancyMaxActiveBlocksPerMultiprocessor(&activeBlocks, kernel.fn,
                                                             kernel.threads, 0));

    const int total = warmup + iters;
    for (int i = 0; i < total; ++i) launchKernel(kernel, args);
    CHECK(hipDeviceSynchronize());

    CHECK(hipFree(dc));
    CHECK(hipFree(db));
    CHECK(hipFree(da));

    std::cout << "{\"device\":\"" << deviceLabel << "\",\"compiled\":";
    printCompiledJson(info);
    std::cout << ",\"hip_active_blocks_per_mp\":" << activeBlocks
              << ",\"warmup\":" << warmup << ",\"iters\":" << iters
              << ",\"total_launches\":" << total << "}\n";
}

static unsigned parseUnsigned(const char* s, const char* name) {
    unsigned long v = std::stoul(s);
    if (v > 0x7fffffffUL) throw std::runtime_error(std::string("out of range: ") + name);
    return static_cast<unsigned>(v);
}

int main(int argc, char** argv) try {
    if (argc == 2 && std::string(argv[1]) == "--dispatch-probe") {
        int count = 0, device = 0;
        CHECK(hipGetDeviceCount(&count));
        hipDeviceProp_t prop{};
        for (; device < count; ++device) {
            CHECK(hipGetDeviceProperties(&prop, device));
            if (std::string(prop.gcnArchName).substr(0, 7) == "gfx1100" && prop.warpSize == 32)
                break;
        }
        if (device == count) throw std::runtime_error("no visible gfx1100 wave32 device");
        CHECK(hipSetDevice(device));
        dispatchProbe();
        return 0;
    }

    if (argc < 22) {
        throw std::runtime_error(
            "usage: host (--verify|--bench|--trace) CO SYMBOL DTYPE LAYOUT M N K LDA LDB LDC GRID "
            "THREADS LDS POLICY BM BN BK ALIGN_A ALIGN_B ALIGN_C [mode options...]");
    }

    const std::string mode = argv[1];
    const std::string coPath = argv[2];
    const std::string dtype = argv[4];
    Shape s{parseUnsigned(argv[6], "M"),   parseUnsigned(argv[7], "N"),
            parseUnsigned(argv[8], "K"),   parseUnsigned(argv[9], "LDA"),
            parseUnsigned(argv[10], "LDB"), parseUnsigned(argv[11], "LDC"),
            argv[5]};
    Kernel kernel{argv[3], parseUnsigned(argv[12], "GRID"), parseUnsigned(argv[13], "THREADS"),
                  parseUnsigned(argv[14], "LDS")};

    if (s.layout.size() != 3 || s.layout.find_first_not_of("rc") != std::string::npos ||
        !s.m || !s.n || !s.k || s.lda < (s.layout[0] == 'r' ? s.k : s.m) ||
        s.ldb < (s.layout[1] == 'r' ? s.n : s.k) || s.ldc < (s.layout[2] == 'r' ? s.n : s.m))
        throw std::runtime_error("invalid shape or layout");

    // Recheck the plan-derived launch contract before opening the CO or initializing HIP.
    const std::string policy = argv[15];
    const unsigned bm = parseUnsigned(argv[16], "BM"), bn = parseUnsigned(argv[17], "BN"),
                   bk = parseUnsigned(argv[18], "BK");
    if (!bm || !bn || !bk || (policy != "full_tiles" && policy != "native_only") ||
        (policy == "full_tiles" && (s.m % bm || s.n % bn || s.k % bk)) ||
        uint64_t((s.m - 1) / bm + 1) * ((s.n - 1) / bn + 1) != kernel.grid ||
        !kernel.threads || kernel.threads > 1024 || uint64_t(kernel.grid) * kernel.threads >= (1ull << 32))
        throw std::runtime_error("invalid tile or launch extent");
    auto checkMatrix = [&](unsigned axis, unsigned rows, unsigned cols, unsigned ld, unsigned width) {
        unsigned multiple = parseUnsigned(argv[19 + axis], "LD alignment");
        uint64_t stride = uint64_t(ld) * width;
        if (!multiple || ld % multiple || ld > 0x7fffffff || stride >= (1ull << 32) ||
            stride * (s.layout[axis] == 'r' ? rows : cols) > (1ull << 32))
            throw std::runtime_error("invalid LD alignment or byte offset");
    };
    unsigned elem = dtype == "int8" ? 1 : dtype == "fp32" ? 4 : 2;
    checkMatrix(0, s.m, s.k, s.lda, elem);
    checkMatrix(1, s.k, s.n, s.ldb, elem);
    checkMatrix(2, s.m, s.n, s.ldc, 4);

    std::ifstream file(coPath, std::ios::binary);
    if (!file) throw std::runtime_error("cannot read code object: " + coPath);
    std::string bytes((std::istreambuf_iterator<char>(file)), {});
    CompiledInfo info = validateMetadata(bytes, kernel);

    int count = 0, device = 0;
    CHECK(hipGetDeviceCount(&count));
    hipDeviceProp_t prop{};
    for (; device < count; ++device) {
        CHECK(hipGetDeviceProperties(&prop, device));
        if (std::string(prop.gcnArchName).substr(0, 7) == "gfx1100" && prop.warpSize == 32) break;
    }
    if (device == count) throw std::runtime_error("no visible gfx1100 wave32 device");
    CHECK(hipSetDevice(device));
    if (!kernel.grid || !kernel.threads || kernel.grid > unsigned(prop.maxGridSize[0]) ||
        kernel.threads > unsigned(prop.maxThreadsPerBlock) || kernel.lds > prop.sharedMemPerBlock)
        throw std::runtime_error("launch exceeds device limits");

    const std::string deviceLabel =
        std::string(prop.name) + " (" + prop.gcnArchName + "), HIP device " + std::to_string(device);
    std::cerr << deviceLabel << '\n';

    hipModule_t mod{};
    CHECK(hipModuleLoad(&mod, coPath.c_str()));
    CHECK(hipModuleGetFunction(&kernel.fn, mod, kernel.symbol.c_str()));

    auto dispatchMode = [&](auto tag) {
        using T = typename decltype(tag)::Input;
        using Out = typename decltype(tag)::Output;
        if (mode == "--verify") {
            uint64_t checkPoints = 0;
            for (int i = 22; i < argc; ++i) {
                if (std::string(argv[i]) == "--check-points" && i + 1 < argc) {
                    checkPoints = std::stoull(argv[++i]);
                } else {
                    throw std::runtime_error(std::string("unknown --verify option: ") + argv[i]);
                }
            }
            runVerify<T, Out>(s, kernel, info, deviceLabel, checkPoints);
        } else if (mode == "--bench") {
            if (argc < 23) throw std::runtime_error("--bench requires ROUNDS");
            int rounds = std::stoi(argv[22]);
            if (rounds < 1) throw std::runtime_error("ROUNDS must be positive");
            int forcedRepeats = 0;
            bool doCacheCheck = false;
            for (int i = 23; i < argc; ++i) {
                std::string opt = argv[i];
                if (opt == "--repeats" && i + 1 < argc) {
                    forcedRepeats = std::stoi(argv[++i]);
                    if (forcedRepeats < 0) throw std::runtime_error("--repeats must be non-negative");
                } else if (opt == "--cache-check") {
                    doCacheCheck = true;
                } else {
                    throw std::runtime_error("unknown --bench option: " + opt);
                }
            }
            runBench<T, Out>(s, kernel, info, prop, deviceLabel, rounds, forcedRepeats,
                             doCacheCheck);
        } else if (mode == "--trace") {
            int warmup = 2;
            int iters = 1;
            if (argc >= 23) warmup = std::stoi(argv[22]);
            if (argc >= 24) iters = std::stoi(argv[23]);
            if (argc > 24 || warmup < 0 || iters < 1)
                throw std::runtime_error("invalid --trace arguments (expected WARMUP [ITERS])");
            runTrace<T, Out>(s, kernel, info, deviceLabel, warmup, iters);
        } else {
            throw std::runtime_error("unknown mode: " + mode);
        }
    };

    struct FP16 { using Input = _Float16; using Output = float; };
    struct BF16 { using Input = uint16_t; using Output = float; };
    struct INT8 { using Input = int8_t;   using Output = int32_t; };
    struct FP32 { using Input = float;    using Output = float; };

    if (dtype == "fp16") dispatchMode(FP16{});
    else if (dtype == "bf16") dispatchMode(BF16{});
    else if (dtype == "int8") dispatchMode(INT8{});
    else if (dtype == "fp32") dispatchMode(FP32{});
    else throw std::runtime_error("unsupported dtype: " + dtype);

    CHECK(hipModuleUnload(mod));
    return 0;
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
