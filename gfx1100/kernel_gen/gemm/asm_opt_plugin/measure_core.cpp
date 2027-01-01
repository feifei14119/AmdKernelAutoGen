#include "../common/preshuffle.inc"
// gfx1100 FP16 RCR, 20 x BK. Input rows: index, symbol, M, N, plain CO, clock
// CO.
#include <algorithm>
#include <cmath>
#include <cstring>
#include <chrono>
#include <thread>
#include <cstdio>
#include <cstdlib>
#include <hip/hip_runtime.h>
#include <iostream>
#include <glob.h>
#include <fstream>
#include <map>
#include <future>
#include <random>
#include <set>
#include <string>
#include <vector>

using namespace std;
#define OK(x)                                                                  \
  do {                                                                         \
    auto e = (x);                                                              \
    if (e != hipSuccess) {                                                     \
      fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(e));                   \
      exit(1);                                                                 \
    }                                                                          \
  } while (0)

unsigned K = 640;
constexpr unsigned WGPS = 48;
struct Stamp {
  unsigned hw, start, end, lane;
};
struct Args {
  void *a, *b, *c;
  unsigned m, n, k, lda, ldb, ldc;
};
static_assert(sizeof(Args) == 48 && sizeof(Stamp) == 16);

struct Input {
  vector<_Float16> A, B;
  vector<double> ref;
  vector<float> observed;

  void init(unsigned M, unsigned N, unsigned seed, unsigned K) {
    if (!ref.empty())
      return;
    A.resize(M * K);
    B.resize(N * K);
    ref.resize(M * N);
    mt19937 rng(seed);
    for (auto v : {&A, &B})
      for (auto &x : *v)
        x = (_Float16)(seed % 2 ? (int(rng() % 31) - 15) / 16.f
                                : (int(rng() % 2047) - 1023) / 1024.f);
    // Transpose B once to vectorize independent FP64 accumulators.
    vector<double> bt(N * K);
    for (unsigned j = 0; j < N; ++j)
      for (unsigned k = 0; k < K; ++k)
        bt[k * N + j] = B[j * K + k];
    for (unsigned i = 0; i < M; ++i)
      for (unsigned k = 0; k < K; ++k) {
        double a = A[i * K + k];
        for (unsigned j = 0; j < N; ++j)
          ref[i * N + j] += a * bt[k * N + j];
      }
  }
};

int main(int argc, char **argv) {
  if (argc != 3 && argc != 4)
    return 2;
  int reps = atoi(argv[1]), seed = atoi(argv[2]);
  hipDeviceProp_t device;
  const bool geometry = argc == 4 && string(argv[3]) == "--geometry";
  if (geometry && reps <= 0) return 2;
  int ordinal = argc == 4 && !geometry ? atoi(argv[3]) : 0;
  OK(hipSetDevice(ordinal));
  OK(hipGetDeviceProperties(&device, ordinal));
  if (string(device.gcnArchName).substr(0, 7) != "gfx1100")
    return 2;
  fprintf(stderr, "%s %s\n", device.name, device.gcnArchName);
  const bool worker = reps == 0;
  const char *requested = getenv("GEMM_AUTO_PCI");
  // A standalone diagnostic has no lease manager. Verify the actual HIP
  // device before and after each batch even without a requested PCI address.
  const bool auto5 = !worker || requested != nullptr;
  // All AUTO samples stop at the first complete ring covering 128 launches.
  const bool settle = !auto5;
  const bool lookahead = worker && getenv("GEMM_CPU_NEXT_INPUT") != nullptr;
  int khz = 0;
  OK(hipDeviceGetAttribute(&khz, hipDeviceAttributeWallClockRate, ordinal));
  // A guarded event (<250 us) cannot wrap the 19-bit tick field.
  if (khz <= 0 || khz > 1000000) return 11;
  // Optional telemetry, outside the timed dispatch. Pair PCI identity
  // with the selected HIP ordinal rather than guessing a DRM card index.
  char pci[32] = {};
  OK(hipDeviceGetPCIBusId(pci, sizeof(pci), ordinal));
  string deviceId(pci);
  transform(deviceId.begin(), deviceId.end(), deviceId.begin(), ::tolower);
  const auto automatic = [&]() {
    string policy;
    ifstream("/sys/bus/pci/devices/" + deviceId +
             "/power_dpm_force_performance_level") >> policy;
    return (!requested || deviceId == requested) && policy == "auto";
  };
  string path = "/sys/bus/pci/devices/" + deviceId + "/hwmon/hwmon*/freq2_input";
  glob_t matches{};
  string mclk;
  if (!glob(path.c_str(), 0, nullptr, &matches) && matches.gl_pathc == 1)
    mclk = matches.gl_pathv[0];
  globfree(&matches);
  map<vector<unsigned>, Input> inputs;
  int input_seed = -1, next_seed = 0;
  // One host-only lookahead. The producer never touches HIP or the live input.
  future<Input> upcoming;
  vector<unsigned> upcoming_key;
  unsigned offset = 0, compact = 0;
  unsigned char *pool = nullptr;
  size_t capacity = 0;
  unsigned M, N, index, copies;
  string symbol, plain, clocked;
  while (cin >> index >> symbol >> M >> N >> copies >> plain >> clocked) {
    unsigned T = WGPS, waves = 4; // Legacy diagnostic input omits geometry.
    if (geometry &&
        (!(cin >> K >> waves >> T) || !K || !waves || waves > 16 || !T || T > WGPS))
      return 9;
    if (worker &&
        (!(cin >> reps >> seed >> offset >> compact >> K >> waves) ||
         (lookahead && !(cin >> next_seed)) ||
         reps <= 0 || !waves || waves > 16))
      return 9;
    const unsigned threads = 32 * waves;
    long long gap_us = 0;
    if (auto5) {
      if (!automatic()) return 13;
      auto start = chrono::steady_clock::now();
      this_thread::sleep_for(chrono::milliseconds(5));
      gap_us = chrono::duration_cast<chrono::microseconds>(
          chrono::steady_clock::now() - start).count();
    }
    unsigned oversized = 0;
    vector<unsigned> envelope;
    unsigned warmed = 0;
    long long memory_hz = 0;
    double warm_ms = 0;
    vector<hipEvent_t> begin, finish;
    if (worker) {
      begin.resize(reps);
      finish.resize(reps);
      for (int i = 0; i < reps; ++i) {
        OK(hipEventCreate(&begin[i]));
        OK(hipEventCreate(&finish[i]));
      }
    }
    if (input_seed != seed) {
      inputs.clear();
      input_seed = seed;
    }
    InputPacking pack(symbol);
    const unsigned depth = K;
    auto prepare = [M, N, depth, pack](unsigned value) {
      Input input;
      input.init(M, N, value, depth);
      if (pack.a) input.A = packPanels(input.A, M, depth, depth, pack.a);
      if (pack.b) input.B = packPanels(input.B, N, depth, depth, pack.b);
      return input;
    };
    auto key = [M, N, depth, pack](unsigned value) {
      return vector<unsigned>{M, N, depth, pack.a, pack.b, value};
    };
    auto &in = inputs[key(seed)];
    if (upcoming.valid() && upcoming_key.back() != unsigned(seed) &&
        upcoming_key.back() != unsigned(next_seed))
      upcoming.get();  // discard an unused prediction on a panel boundary
    if (in.ref.empty()) {
      if (upcoming.valid() && upcoming_key == key(seed))
        in = upcoming.get();
      else
        in = prepare(seed);
    }
    if (next_seed && !upcoming.valid()) {
      upcoming_key = key(next_seed);
      upcoming = async(launch::async, prepare, next_seed);
    }
    vector<float> C(M * N);
    vector<Stamp> logs(T * threads);
    size_t cbytes = C.size() * 4, logbytes = logs.size() * sizeof(Stamp);
    if (copies < 2)
      return 8;
    // Walk disjoint A, B and C regions even during warmup. Leave a full
    // rotation between initialization and sampling. No cache flush in-window.
    size_t ab = in.A.size() * 2, bb = in.B.size() * 2;
    size_t stride = ab + bb + cbytes + logbytes;
    if (capacity < stride * copies) {
      if (pool)
        OK(hipFree(pool));
      capacity = stride * copies;
      OK(hipMalloc(&pool, capacity));
    }
    OK(hipMemcpy(pool, in.A.data(), ab, hipMemcpyHostToDevice));
    OK(hipMemcpy(pool + ab, in.B.data(), bb, hipMemcpyHostToDevice));
    for (unsigned j = 1; j < copies; ++j)
      OK(hipMemcpyAsync(pool + j * stride, pool, ab + bb,
                        hipMemcpyDeviceToDevice));
    OK(hipDeviceSynchronize());
    unsigned cursor = offset % copies;
    // Keep each kernarg buffer stable until all dispatches have completed.
    vector<Args> slots(copies);
    for (unsigned j = 0; j < copies; ++j) {
      auto *base = pool + stride * j;
      slots[j] = {base, base + ab, base + ab + bb, M, N, K, K, K, N};
    }
    auto advance = [&]() -> Args & {
      auto &slot = slots[cursor];
      cursor = (cursor + 1) % copies;
      return slot;
    };
    unsigned warm = (1u + 127u / copies) * copies;
    fprintf(stderr,
            "index=%u copies=%u warmup=%u intervening_AB=%zu stride=%zu "
            "candidate=%s seed=%d offset=%u reps=%d M=%u N=%u K=%u pool=%p capacity=%zu\n",
            index, copies, warm, (copies - 1) * (ab + bb), stride, clocked.c_str(),
            seed, offset, reps, M, N, K, static_cast<void *>(pool), capacity);
    for (bool timing : {false, true}) {
      hipModule_t mod;
      hipFunction_t f;
      OK(hipModuleLoad(&mod, (timing ? clocked : plain).c_str()));
      OK(hipModuleGetFunction(&f, mod, symbol.c_str()));
      auto run = [&](Args &a) {
        size_t len = sizeof(a);
        void *extra[] = {HIP_LAUNCH_PARAM_BUFFER_POINTER, &a,
                         HIP_LAUNCH_PARAM_BUFFER_SIZE, &len, HIP_LAUNCH_PARAM_END};
        OK(hipModuleLaunchKernel(f, T, 1, 1, threads, 1, 1, 0, 0, nullptr,
                                 extra));
      };
      auto verify = [&](const Args &a, bool report) {
        OK(hipMemcpy(C.data(), a.c, cbytes, hipMemcpyDeviceToHost));
        // The reference output has already passed the full FP64 check.
        if (!report && worker && !in.observed.empty() &&
            !memcmp(C.data(), in.observed.data(), cbytes))
          return;
        double worst = 0;
        for (size_t j = 0; j < C.size(); ++j) {
          double err = fabs(in.ref[j] - C[j]);
          if (!isfinite(C[j]) ||
              err > (worker ? 1e-4 + 2e-5 * fabs(in.ref[j]) : 1e-4)) {
            fprintf(stderr, "slot=%td ", &a - slots.data());
            fprintf(stderr, "%u timing=%d mismatch [%zu] %a vs %a\n", index,
                    timing, j, in.ref[j], C[j]);
            exit(3);
          }
          worst = max(worst, err);
          if (worker && !in.observed.empty() && C[j] != in.observed[j]) {
            fprintf(stderr, "paired result differs at %zu\n", j);
            exit(3);
          }
        }
        if (worker && in.observed.empty())
          in.observed = C;
        if (report)
          fprintf(stderr, "%u timing=%d outputs=%zu max_error=%.9g\n", index,
                timing, C.size(), worst);
      };
      auto &first = advance();
      OK(hipMemset(first.c, 0xff, cbytes + logbytes));
      run(first);
      verify(first, true);
      if (timing) {
        // Keep async warmup faults out of the sample readback. A whole
        // rotation stays in order, and no synchronization enters a timed CO.
        fprintf(stderr, "warmup first_slot=%u count=%u\n", cursor, warm);
        // GPU elapsed budget in whole input rings. Preserve the measurement
        // slot across candidates irrespective of the number of rings.
        for (unsigned i = 0; i < warm; ++i) {
          if (worker && i % copies == 0) OK(hipEventRecord(begin[0], nullptr));
          run(advance());
          if ((i + 1) % copies == 0 || i + 1 == warm) {
            if (worker) OK(hipEventRecord(finish[0], nullptr));
            OK(hipDeviceSynchronize());
            warmed = i + 1;
            if (worker) {
              float ms = 0;
              OK(hipEventElapsedTime(&ms, begin[0], finish[0]));
              if (!isfinite(ms) || ms <= 0 || warmed > 1000000) return 12;
              warm_ms += ms;
              if (settle && warmed == warm && warm_ms < 40.0) warm += copies;
            }
            fprintf(stderr, "warmup_completed=%u next_slot=%u\n", i + 1, cursor);
          }
        }
        // No host round trip between dispatches. Collect each log before its
        // address is reused, including when --reps exceeds the ring size.
        vector<Args *> pending;
        for (int i = 0; i < reps; ++i) {
          if (i % copies == 0) {
            pending.clear();
            unsigned count = min(copies, unsigned(reps - i));
            fprintf(stderr, "sampling first_rep=%d first_slot=%u count=%u\n",
                    i, cursor, count);
            for (unsigned j = 0; j < count; ++j) {
              auto &slot = advance();
              pending.push_back(&slot);
              // Poison before the batch, outside the timed event pairs.
              OK(hipMemsetAsync(slot.c, 0xff, cbytes + logbytes));
            }
            for (unsigned j = 0; j < count; ++j) {
              if (worker) OK(hipEventRecord(begin[i + j], nullptr));
              run(*pending[j]);
              if (worker) OK(hipEventRecord(finish[i + j], nullptr));
            }
          }
          auto &sample = *pending[i % copies];
          verify(sample, i + 1 == reps);
          OK(hipMemcpy(logs.data(), (char *)sample.c + cbytes, logbytes,
                       hipMemcpyDeviceToHost));
          // Independent envelope only. Never rank by event time. At an
          // assumed maximum of 4 GHz, 250 us is under one 20-bit wrap.
          if (worker) {
            float ms = 0;
            OK(hipEventElapsedTime(&ms, begin[i], finish[i]));
            if (!isfinite(ms) || ms <= 0) return 10;
            envelope.push_back(unsigned(ceil(ms * 1.0e6)));
          }
          set<unsigned> wgps;
          for (unsigned t = 0; t < T; ++t) {
            set<unsigned> simds;
            unsigned id = logs[t * threads].hw & 0x1d3c00;
            for (unsigned w = 0; w < waves; ++w) {
              auto packet = &logs[t * threads + w * 32];
              auto s = packet[0];
              if (WGPS * threads > (1u << 13) && (s.start >> 20) != t)
                return 5;
              unsigned ticks = s.lane >> 13;
              unsigned elapsed = (s.end - s.start) & 0xfffff;
              if ((s.hw & 0x1d3c00) != id || !elapsed || (!worker && elapsed > 200000)) {
                fprintf(stderr, "bad sample %u %u %u %x %x %u\n", i, t, w, id,
                        s.hw, elapsed);
                return 4;
              }
              if (worker && (elapsed >= (1u << 19) || envelope.back() >= 250000 ||
                             elapsed > 4ull * envelope.back()))
                oversized = max(oversized, elapsed);
              for (unsigned l = 0; l < 32; ++l) {
                auto x = packet[l];
                if (x.hw != s.hw || x.start != s.start || x.end != s.end ||
                    (x.lane & 8191) != ((t * threads + w * 32 + l) & 8191) ||
                    (x.lane >> 13) != ticks) {
                  fprintf(stderr, "bad lane %u %u %u %u\n", i, t, w, l);
                  return 5;
                }
              }
              s.start &= 0xfffff; // TG tag, if present, is outside the clock field.
              unsigned simd = (s.hw >> 8) & 3;
              simds.insert(simd);
              if (compact)
                printf("%u %u ", elapsed, ticks);
              else if (worker)
                printf("%u,%d,%d,%u,%u,%u,%u,%u,%u,%u,%u\n", index, seed, i, t, w,
                       id, simd, s.start, s.end, ticks, elapsed);
              else
                printf("%u,%d,%d,%u,%u,%u,%u,%u,%u,%u\n", index, seed, i, t, w,
                       id, simd, s.start, s.end, elapsed);
            }
            if (simds.size() != min(4u, waves)) {
              fprintf(stderr, "bad SIMD coverage\n");
              return 6;
            }
            wgps.insert(id);
          }
          if (wgps.size() != T) {
            fprintf(stderr, "only %zu WGPs\n", wgps.size());
            return 7;
          }
        }
        if (worker && !mclk.empty()) ifstream(mclk) >> memory_hz;
      }
      OK(hipModuleUnload(mod));
    }
    if (auto5 && (!automatic() || gap_us < 5000)) return 13;
    if (!worker)
      fprintf(stderr, "AUTO5 index=%u gap_us=%lld warmed=%u copies=%u\n",
              index, gap_us, warmed, copies);
    if (worker) {
      if (compact)
        printf("\n");
      for (int i = 0; i < reps; ++i) {
        OK(hipEventDestroy(begin[i]));
        OK(hipEventDestroy(finish[i]));
      }
      if (auto5) printf("AUTO5 %lld\n", gap_us);
      printf("CLOCK %d %u %.9f %lld\n", khz, warmed, warm_ms, memory_hz);
      printf("ENVELOPE_NS");
      for (unsigned ns : envelope) printf(" %u", ns);
      printf("\n");
      if (oversized) {
        fprintf(stderr, "invalid timestamp window %s %d %u %u\n",
                clocked.c_str(), seed, offset, oversized);
        printf("OVERSIZED %u\n", oversized);
      }
      printf("DONE %u\n", index);
      fflush(stdout);
    }
  }
  if (pool)
    OK(hipFree(pool));
}
