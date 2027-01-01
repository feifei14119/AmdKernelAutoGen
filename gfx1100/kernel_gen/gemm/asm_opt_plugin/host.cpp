// Reuse the baseline's metadata admission, CPU reference and launch ABI verbatim.
#define main baseline_main
#include "../S3_asm/bench.cpp"
#undef main
#include <openssl/sha.h>
#include <memory>

struct Module {
    Kernel kernel;
    hipModule_t handle{};
    CompiledInfo info;
    std::string bytes, hash;
    Module(const char *path, Kernel k) : kernel(k) {
        std::ifstream file(path, std::ios::binary);
        if (!file)
            throw std::runtime_error("missing CO");
        bytes.assign(std::istreambuf_iterator<char>(file), {});
        info = validateMetadata(bytes, k);
        unsigned char h[SHA256_DIGEST_LENGTH];
        SHA256(reinterpret_cast<const unsigned char *>(bytes.data()), bytes.size(), h);
        for (unsigned char c : h) {
            char buf[3];
            std::snprintf(buf, 3, "%02x", c);
            hash += buf;
        }
        CHECK(hipModuleLoadData(&handle, bytes.data()));
        CHECK(hipModuleGetFunction(&kernel.fn, handle, k.symbol.c_str()));
    }
    ~Module() { (void)hipModuleUnload(handle); }
};

static void execute(const std::string &mode, Shape s, Module &a, Module &b,
                    const std::string &sequence, int repeats, unsigned seed) {
    const size_t bytes = storage(s.layout[2], s.m, s.n, s.ldc) * sizeof(float);
    auto x = makeInput<_Float16>(s.layout[0], s.m, s.k, s.lda, 182 + seed);
    auto y = makeInput<_Float16>(s.layout[1], s.k, s.n, s.ldb, 721 + seed);
    InputPacking pack(a.kernel.symbol);
    if (pack.a) x = packPanels(x, s.m, s.k, s.lda, pack.a);
    if (pack.b) y = packPanels(y, s.n, s.k, s.ldb, pack.b);
    void *dx = nullptr, *dy = nullptr, *dz = nullptr;
    CHECK(hipMalloc(&dx, x.size() * 2));
    CHECK(hipMalloc(&dy, y.size() * 2));
    CHECK(hipMalloc(&dz, bytes));
    CHECK(hipMemcpy(dx, x.data(), x.size() * 2, hipMemcpyHostToDevice));
    CHECK(hipMemcpy(dy, y.data(), y.size() * 2, hipMemcpyHostToDevice));
    void *args[] = {&dx, &dy, &dz, &s.m, &s.n, &s.k, &s.lda, &s.ldb, &s.ldc};
    if (mode == "verify") {
        auto output = [&](Kernel &k) {
            std::vector<unsigned char> result(bytes);
            CHECK(hipMemset(dz, 0x5a, bytes));
            launchKernel(k, args);
            CHECK(hipMemcpy(result.data(), dz, bytes, hipMemcpyDeviceToHost));
            return result;
        };
        if (output(a.kernel) != output(b.kernel))
            throw std::runtime_error("bitwise or padding mismatch");
    } else if (mode == "pairs") {
        Rotation inputs(args, x.size() * 2, y.size() * 2, bytes, (size_t(s.m) + s.n) * s.k * 2);
        inputs.prime(a.kernel);
        std::cerr << "rotate_abc copies=" << inputs.copies
                  << " intervening_AB=" << inputs.intervening << "\n";
        hipEvent_t start{}, stop{};
        CHECK(hipEventCreate(&start));
        CHECK(hipEventCreate(&stop));
        for (int i = 0; i < 8; i++) {
            timedBatch(a.kernel, args, repeats, start, stop, &inputs);
            timedBatch(b.kernel, args, repeats, start, stop, &inputs);
        }
        std::cout << "[";
        for (size_t i = 0; i < sequence.size(); i++) {
            double us[2];
            for (int j = 0; j < 2; j++) {
                int side = (sequence[i] - '0') ^ j;
                if (side < 0 || side > 1)
                    throw std::runtime_error("invalid side");
                us[side] =
                    1000 * timedBatch(side ? b.kernel : a.kernel, args, repeats, start, stop, &inputs);
            }
            std::cout << (i ? "," : "") << "[" << us[0] << "," << us[1] << "]";
        }
        std::cout << "]";
        CHECK(hipEventDestroy(start));
        CHECK(hipEventDestroy(stop));
        inputs.finish();
    } else
        throw std::runtime_error("invalid measurement mode");
    CHECK(hipFree(dx));
    CHECK(hipFree(dy));
    CHECK(hipFree(dz));
}

// One process per design. Check the reference once against double precision,
// then compare every byte (including padding) for both independent inputs.
struct Regression {
    Shape s;
    unsigned grid;
    void *a = nullptr, *b = nullptr, *c = nullptr;
    std::vector<unsigned char> expected;

    void evaluate(Kernel k, std::vector<unsigned char>& out) {
        k.grid = grid;
        void *args[] = {&a, &b, &c, &s.m, &s.n, &s.k, &s.lda, &s.ldb, &s.ldc};
        CHECK(hipMemset(c, 0x5a, out.size()));
        launchKernel(k, args);
        CHECK(hipMemcpy(out.data(), c, out.size(), hipMemcpyDeviceToHost));
    }

    Regression(Shape shape, Kernel k, unsigned seed) : s(shape), grid(k.grid) {
        auto x = makeInput<_Float16>('r', s.m, s.k, s.lda, 182 + seed);
        auto y = makeInput<_Float16>('c', s.k, s.n, s.ldb, 721 + seed);
        InputPacking pack(k.symbol);
        if (pack.a) x = packPanels(x, s.m, s.k, s.lda, pack.a);
        if (pack.b) y = packPanels(y, s.n, s.k, s.ldb, pack.b);
        expected.resize(storage('r', s.m, s.n, s.ldc) * sizeof(float));
        CHECK(hipMalloc(&a, x.size()*2));
        CHECK(hipMalloc(&b, y.size()*2));
        CHECK(hipMalloc(&c, expected.size()));
        CHECK(hipMemcpy(a, x.data(), x.size()*2, hipMemcpyHostToDevice));
        CHECK(hipMemcpy(b, y.data(), y.size()*2, hipMemcpyHostToDevice));
        evaluate(k, expected);
    }

    ~Regression() {
        (void)hipFree(a);
        (void)hipFree(b);
        (void)hipFree(c);
    }
};

int main(int argc, char **argv) try {
    if (argc != 11)
        throw std::runtime_error("MODE BASE CO SYMBOL THREADS LDS DEVICE BM BN BK");
    std::string mode = argv[1];
    unsigned bm = std::stoul(argv[8]), bn = std::stoul(argv[9]), bk = std::stoul(argv[10]);
    int device = std::stoi(argv[7]);
    hipDeviceProp_t props{};
    CHECK(hipSetDevice(device));
    CHECK(hipGetDeviceProperties(&props, device));
    if (std::string(props.gcnArchName).substr(0, 7) != "gfx1100" || props.warpSize != 32)
        throw std::runtime_error("need gfx1100 wave32");
    Kernel k{argv[4], 1, parseUnsigned(argv[5], "threads"), parseUnsigned(argv[6], "lds")};
    Module a(argv[2], k), b(argv[3], k);
    int driver, runtime;
    CHECK(hipDriverGetVersion(&driver));
    CHECK(hipRuntimeGetVersion(&runtime));
    std::cout.precision(12);
    std::cout << "{\"runtime\":" << runtime << ",\"driver\":" << driver << ",";
    std::cout << "\"base\":\"" << a.hash << "\",\"co\":\"" << b.hash << "\",\"device\":\""
              << props.name << "\",\"index\":" << device << ",\"arch\":\"" << props.gcnArchName
              << "\",\"compiled\":";
    printCompiledJson(b.info);
    std::cout << "}\n";
    Shape s{};
    int repeats;
    std::string sequence;
    std::vector<std::unique_ptr<Regression>> checks;
    while (std::cin >> s.m >> s.n >> s.k >> s.lda >> s.ldb >> s.ldc >> s.layout >> repeats >>
           sequence) {
        if (!bm || !bn || !bk || !s.m || !s.n || !s.k || s.m % bm || s.n % bn || s.k % bk ||
            s.layout != "rcr" || s.lda < s.k || s.ldb < s.k || s.ldc < s.n || s.lda % 8 ||
            s.ldb % 8 || repeats <= 0)
            throw std::runtime_error("invalid full tile request");
        a.kernel.grid = b.kernel.grid = (s.m / bm) * (s.n / bn);
        if (mode == "batch") {
            runVerify<_Float16, float>(s, a.kernel, a.info, props.name, 0);
            for (unsigned seed : {0u, 37u})
                checks.emplace_back(new Regression(s, a.kernel, seed));
            if (sequence == "last") break;
        } else if (mode == "verify") {
            execute(mode, s, a, b, sequence, repeats, 0);
            execute(mode, s, a, b, sequence, repeats, 37);
            runVerify<_Float16, float>(s, b.kernel, b.info, props.name, 0);
        } else if (mode == "trace") {
            runTrace<_Float16, float>(s, b.kernel, b.info, props.name, 2, 1);
        } else {
            execute(mode, s, a, b, sequence, repeats, 0);
            std::cout << "\n";
        }
    }
    if (mode == "batch") {
        if (checks.empty() || sequence != "last") throw std::runtime_error("missing cases");
        std::string file;
        std::cout << "READY" << std::endl;
        while (std::cin >> file) {
            Module trial(file.c_str(), k);
            for (auto& check : checks) {
                std::vector<unsigned char> out(check->expected.size());
                check->evaluate(trial.kernel, out);
                if (out != check->expected) throw std::runtime_error("full regression mismatch");
            }
            std::cout << trial.hash << std::endl;
        }
    }
    return 0;
} catch (const std::exception &e) {
    std::cerr << e.what() << "\n";
    return 1;
}
