#include "../common/preshuffle.inc"
// Validate a single frozen gfx1100 GEMM candidate. run.sh supplies the plan fields.
#include <amd_comgr/amd_comgr.h>
#include <hip/hip_runtime.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <random>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

static void check(hipError_t status, const char* action) {
    if (status != hipSuccess) throw std::runtime_error(std::string(action) + " " + hipGetErrorString(status));
}
static void check(amd_comgr_status_t status, const char* action) {
    if (status != AMD_COMGR_STATUS_SUCCESS) throw std::runtime_error(std::string("invalid code object: ") + action);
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

// Read the ELF metadata through ROCm so validation does not depend on pretty-printed LLVM output.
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
        std::vector<char> text(n+1);
        CHECK(amd_comgr_get_metadata_string(field.node, &n, text.data()));
        return text.data();
    }
    unsigned long number(const char* key) const { return std::stoul(get(key)); }
};

static void validate(const Metadata& root, const Kernel& kernel) {
    const auto target = root.get("amdhsa.target");
    if (target.substr(0, target.find(':')) != "amdgcn-amd-amdhsa--gfx1100")
        throw std::runtime_error("expected a gfx1100 code object");
    Metadata kernels(root, "amdhsa.kernels");
    for (size_t i = 0; i < kernels.count(); ++i) {
        Metadata entry(kernels, i);
        if (entry.get(".name") != kernel.symbol) continue;
        if (entry.number(".wavefront_size") != 32 || entry.number(".max_flat_workgroup_size") < kernel.threads)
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
                arg.number(".size") != (n < 3 ? 8 : 4) || arg.number(".offset") != (n < 3 ? 8*n : 12+4*n))
                throw std::runtime_error("GEMM ABI mismatch at argument " + std::to_string(n));
            ++n;
        }
        if (n != 9) throw std::runtime_error("expected nine GEMM arguments");
        // Resource information is descriptive. Register usage and spills do not gate correctness.
        std::cout << "{\"compiled\":{";
        const char* separator = "";
        for (const char* field : {".group_segment_fixed_size", ".wavefront_size", ".max_flat_workgroup_size",
                                  ".vgpr_count", ".sgpr_count", ".private_segment_fixed_size",
                                  ".vgpr_spill_count", ".sgpr_spill_count"}) {
            if (!entry.has(field)) continue;
            std::cout << separator << '"' << (field+1) << "\":" << entry.number(field);
            separator = ",";
        }
        std::cout << "},";
        return;
    }
    throw std::runtime_error("kernel missing from code object: " + kernel.symbol);
}

static size_t indexOf(char layout, unsigned r, unsigned c, unsigned ld) {
    return layout == 'r' ? size_t(r)*ld+c : size_t(c)*ld+r;
}
static size_t storage(char layout, unsigned rows, unsigned cols, unsigned ld) {
    return size_t(layout == 'r' ? rows : cols) * ld;
}
template<class T>
static T encode(int v) {
    if constexpr (std::is_same_v<T, int8_t>) return static_cast<T>(v);
    float x = float(v) / 8;
    if constexpr (std::is_same_v<T, uint16_t>) {
        uint32_t bits;
        std::memcpy(&bits, &x, sizeof(x));
        return static_cast<uint16_t>(bits >> 16);  // BF16, input is exactly representable
    }
    return static_cast<T>(x);
}
template<class T>
static float decode(T v) {
    if constexpr (std::is_same_v<T, uint16_t>) {
        uint32_t bits = uint32_t(v) << 16;
        float x;
        std::memcpy(&x, &bits, sizeof(x));
        return x;
    }
    return float(v);
}

template<class T>
static std::vector<T> input(char layout, unsigned rows, unsigned cols, unsigned ld, unsigned seed) {
    std::mt19937 rng(seed);
    std::vector<T> result(storage(layout, rows, cols, ld), encode<T>(67));
    for (unsigned r = 0; r < rows; ++r)
        for (unsigned c = 0; c < cols; ++c)
            result[indexOf(layout,r,c,ld)] = encode<T>(int(rng()%15)-7);
    return result;
}

template<class T, class Out>
static void verify(Shape s, const Kernel& kernel) {
    const size_t na = storage(s.layout[0],s.m,s.k,s.lda), nb = storage(s.layout[1],s.k,s.n,s.ldb);
    const size_t nc = storage(s.layout[2],s.m,s.n,s.ldc);
    size_t freeBytes, total;
    CHECK(hipMemGetInfo(&freeBytes,&total));
    if (na + nb > freeBytes / sizeof(T) || nc > (freeBytes - (na+nb)*sizeof(T)) / sizeof(Out))
        throw std::runtime_error("matrices exceed available device memory");
    auto a = input<T>(s.layout[0],s.m,s.k,s.lda,182);
    auto b = input<T>(s.layout[1],s.k,s.n,s.ldb,721);
    std::vector<Out> out(nc);
    void *da, *db, *dc;
    CHECK(hipMalloc(&da,na*sizeof(T)));
    CHECK(hipMalloc(&db,nb*sizeof(T)));
    CHECK(hipMalloc(&dc,nc*sizeof(Out)));
    InputPacking pack(kernel.symbol);
    const auto pa = packPanels(a, s.m, s.k, s.lda, pack.a);
    const auto pb = packPanels(b, s.n, s.k, s.ldb, pack.b);
    CHECK(hipMemcpy(da, pack.a ? pa.data() : a.data(),na*sizeof(T),hipMemcpyHostToDevice));
    CHECK(hipMemcpy(db, pack.b ? pb.data() : b.data(),nb*sizeof(T),hipMemcpyHostToDevice));
    CHECK(hipMemset(dc,0x5a,nc*sizeof(Out)));
    void* args[] = {&da,&db,&dc,&s.m,&s.n,&s.k,&s.lda,&s.ldb,&s.ldc};
    CHECK(hipModuleLaunchKernel(kernel.fn,kernel.grid,1,1,kernel.threads,1,1,0,nullptr,args,nullptr));
    CHECK(hipMemcpy(out.data(),dc,nc*sizeof(Out),hipMemcpyDeviceToHost));
    CHECK(hipFree(dc));
    CHECK(hipFree(db));
    CHECK(hipFree(da));

    for (unsigned r = 0; r < s.m; ++r) {
        for (unsigned c = 0; c < s.n; ++c) {
            double expected = 0;
            for (unsigned k = 0; k < s.k; ++k)
                expected += double(decode(a[indexOf(s.layout[0],r,k,s.lda)])) *
                            decode(b[indexOf(s.layout[1],k,c,s.ldb)]);
            double got = out[indexOf(s.layout[2],r,c,s.ldc)];
            double tol = std::is_integral_v<Out> ? 0. : 2e-5 * std::max(1.,std::abs(expected));
            if (!std::isfinite(got) || std::abs(got-expected) > tol) {
                std::fprintf(stderr,"%s C[%u,%u] got %g expected %g\n",kernel.symbol.c_str(),r,c,got,expected);
                throw std::runtime_error("GEMM correctness check failed");
            }
        }
    }
    unsigned major = s.layout[2]=='r' ? s.m : s.n, minor = s.layout[2]=='r' ? s.n : s.m;
    for (unsigned i = 0; i < major; ++i) {
        for (unsigned j = minor; j < s.ldc; ++j) {
            uint32_t bits;
            std::memcpy(&bits,&out[size_t(i)*s.ldc+j],4);
            if (bits != 0x5a5a5a5a) throw std::runtime_error("kernel overwrote C padding");
        }
    }
    size_t outputs = size_t(s.m)*s.n;
    std::cout << "\"verification\":{\"verified_outputs\":" << outputs
              << ",\"padding_elements\":" << nc-outputs << ",\"passed\":true}}\n";
}

int main(int argc, char** argv) try {
    if (argc != 14)
        throw std::runtime_error("usage: verify CO SYMBOL DTYPE LAYOUT M N K LDA LDB LDC GRID THREADS LDS");
    auto number = [&](int i){ return static_cast<unsigned>(std::stoul(argv[i])); };
    Shape s{number(5),number(6),number(7),number(8),number(9),number(10),argv[4]};
    Kernel kernel{argv[2],number(11),number(12),number(13)};
    std::string dtype = argv[3];
    if (s.layout.size()!=3 || s.layout.find_first_not_of("rc")!=std::string::npos ||
        !s.m || !s.n || !s.k || s.lda < (s.layout[0]=='r'?s.k:s.m) ||
        s.ldb < (s.layout[1]=='r'?s.n:s.k) || s.ldc < (s.layout[2]=='r'?s.n:s.m))
        throw std::runtime_error("invalid shape or layout");

    std::ifstream file(argv[1],std::ios::binary);
    if (!file) throw std::runtime_error("cannot read code object");
    std::string bytes((std::istreambuf_iterator<char>(file)), {});
    amd_comgr_data_t data;
    CHECK(amd_comgr_create_data(AMD_COMGR_DATA_KIND_EXECUTABLE,&data));
    CHECK(amd_comgr_set_data(data,bytes.size(),bytes.data()));
    validate(Metadata(data),kernel);
    CHECK(amd_comgr_release_data(data));

    int count, device = 0;
    CHECK(hipGetDeviceCount(&count));
    hipDeviceProp_t prop{};
    for (; device < count; ++device) {
        CHECK(hipGetDeviceProperties(&prop,device));
        if (std::string(prop.gcnArchName).substr(0,7)=="gfx1100" && prop.warpSize==32) break;
    }
    if (device == count) throw std::runtime_error("no visible gfx1100 wave32 device");
    CHECK(hipSetDevice(device));
    if (!kernel.grid || !kernel.threads || kernel.grid > unsigned(prop.maxGridSize[0]) ||
        kernel.threads > unsigned(prop.maxThreadsPerBlock) || kernel.lds > prop.sharedMemPerBlock)
        throw std::runtime_error("launch exceeds device limits");
    std::cout << "\"device\":\"gfx1100 HIP device " << device << "\",";
    std::cerr << prop.name << " (" << prop.gcnArchName << "), HIP device " << device << '\n';
    hipModule_t mod;
    CHECK(hipModuleLoadData(&mod,bytes.data()));
    CHECK(hipModuleGetFunction(&kernel.fn,mod,kernel.symbol.c_str()));
    if (dtype=="fp16") verify<_Float16,float>(s,kernel);
    else if (dtype=="bf16") verify<uint16_t,float>(s,kernel);
    else if (dtype=="int8") verify<int8_t,int32_t>(s,kernel);
    else if (dtype=="fp32") verify<float,float>(s,kernel);
    else throw std::runtime_error("unsupported dtype");
    CHECK(hipModuleUnload(mod));
    return 0;
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
