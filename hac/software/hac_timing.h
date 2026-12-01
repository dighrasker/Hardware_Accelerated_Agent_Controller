#pragma once
// hac_timing.h -- timestamps for the software baseline's per-call latency.
//
// gem5 build  (-DHAC_GEM5, link gem5's libm5.a):
//   hac_now_ns() = m5_rpns(), gem5's simulated time in ns. It is a single
//   pseudo-instruction, so it barely perturbs the code being measured.
//   cycles = ns * CPU clock in GHz (e.g. x2 for --cpu-clock=2GHz).
//
// native build (default): std::chrono::steady_clock. Only for checking the
//   flow works on your laptop -- host timings are NOT the baseline numbers.
#include <cstdint>

#ifdef HAC_GEM5
#include <gem5/m5ops.h>
inline uint64_t hac_now_ns() { return m5_rpns(); }
#else
#include <chrono>
inline uint64_t hac_now_ns() {
    return static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count());
}
#endif
