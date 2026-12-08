#ifdef GEM5_BENCHMARK
#include <gem5/m5ops.h>
#endif

#include "trace_loader.h"
#include "token_decoder.h"
#include "tool_call_detector.h"
#include "tool_validator.h"
#include "peripheral_dispatcher.h"
#include "hac_timing.h"

#include <cstdint>
#include <cstdio>
#include <exception>
#include <iostream>
#include <string>
#include <vector>

// Usage:
//   controller_test <trace.mem> <decoder_vocab.bin> [--benchmark] [--csv out.csv]
//
// --csv appends one row per tool call with timestamps taken at the SAME
// events the RTL testbench uses:
//   t_start  just before processing the <tool_call> token   (HW: call_start)
//   t_close  just before processing the </tool_call> token  (HW: call_close)
//   t_req    just before dispatcher.dispatch() is called    (HW: periph req)
//   t_done   right after dispatch() returns
// plus one "TRACE" row with the time to process the whole token stream
// (throughput). Times are ns (gem5 simulated ns when built with -DHAC_GEM5).

struct BenchmarkResults {
    uint64_t tokens = 0;
    uint64_t detected = 0;
    uint64_t accepted = 0;
    uint64_t rejected = 0;
    uint64_t dispatched = 0;
    uint64_t checksum = 0;
};

struct CallRecord {
    uint64_t start_tok = 0;        // index of the <tool_call> token in the trace
    uint64_t t_start = 0, t_close = 0, t_req = 0, t_done = 0;
    std::string outcome = "X aborted";   // "D op id val" or "X <reason>"
};

static constexpr uint32_t TOK_TOOL_START = 151657;
static constexpr uint32_t TOK_TOOL_END   = 151658;

static std::string outcome_of(const ValidatedToolCall& c) {
    if (c.name == "read_temperature")
        return "D 1 " + std::to_string(c.arguments.at("sensor_id")) + " 0";
    if (c.name == "capture_image")
        return "D 2 " + std::to_string(c.arguments.at("camera_id")) + " 0";
    return "D 3 " + std::to_string(c.arguments.at("motor_id")) + " " +
           std::to_string(c.arguments.at("speed"));
}

static std::string csv_safe(std::string s) {
    for (char& ch : s) if (ch == ',' || ch == '\n') ch = ';';
    return s;
}

int main(int argc, char* argv[]) {
    if (argc < 3) {
        std::cerr << "Usage: " << argv[0]
                  << " <trace.mem> <decoder_vocab.bin> [--benchmark] [--csv out.csv]\n";
        return 1;
    }
    bool benchmark = false;
    std::string csv_path;
    for (int i = 3; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--benchmark") benchmark = true;
        else if (a == "--csv" && i + 1 < argc) csv_path = argv[++i];
        else { std::cerr << "Unknown option: " << a << '\n'; return 1; }
    }

    try {
        // Initialization: outside the measured region.
        const auto token_ids = load_trace(argv[1]);
        const TokenDecoder decoder(argv[2]);

        ToolCallDetector detector(decoder);
        PeripheralDispatcher dispatcher;
        BenchmarkResults results;

        std::vector<CallRecord> calls;
        calls.reserve(1024);
        bool open = false;               // a call is being captured

        // ===== BEGIN CONTROLLER REGION =====
        #ifdef GEM5_BENCHMARK
            m5_reset_stats(0, 0);
        #endif
        for (uint32_t token_id : token_ids) {
            ++results.tokens;

            if (token_id == TOK_TOOL_START) {
                const uint64_t t = hac_now_ns();
                // an open call is discarded by the detector (stays "X aborted")
                calls.push_back(CallRecord{});
                calls.back().start_tok = ti;
                calls.back().t_start = t;
                open = true;
            } else if (token_id == TOK_TOOL_END && open) {
                calls.back().t_close = hac_now_ns();
            }

            auto payload = detector.process_token(token_id);

            if (!payload.has_value()) {
                continue;
            }
            open = false;
            ++results.detected;

            ValidationResult validation = validate_tool_call(*payload);

            if (!validation.valid) {
                ++results.rejected;
                calls.back().outcome = "X " + csv_safe(validation.error);
                if (!benchmark) std::cout << "REJECTED: " << validation.error << '\n';
                continue;
            }

            ++results.accepted;
            calls.back().outcome = outcome_of(validation.call);

            calls.back().t_req = hac_now_ns();
            DispatchResult dispatch_result = dispatcher.dispatch(validation.call);
            calls.back().t_done = hac_now_ns();

            if (dispatch_result.success) {
                ++results.dispatched;
            }

            // Retain an observable result of dispatch.
            results.checksum += dispatch_result.message.size();

            if (!benchmark) {
                std::cout << "ACCEPTED: " << validation.call.name << '\n';
                std::cout << "Dispatch: " << dispatch_result.message << '\n';
            }
        }

        detector.finish();

        #ifdef GEM5_BENCHMARK
            m5_dump_stats(0, 0);
        #endif

        // ===== END CONTROLLER REGION =====

        if (!csv_path.empty()) {
            FILE* f = std::fopen(csv_path.c_str(), "a");
            if (!f) throw std::runtime_error("cannot open " + csv_path);
            std::fprintf(f, "TRACE,%s,%llu,%llu\n", argv[1],
                         (unsigned long long)token_ids.size(),
                         (unsigned long long)(t_last - t_first));
            for (size_t i = 0; i < calls.size(); ++i) {
                const CallRecord& c = calls[i];
                std::fprintf(f, "CALL,%s,%zu,%llu,%s,%llu,%llu,%llu,%llu\n", argv[1], i,
                             (unsigned long long)c.start_tok, c.outcome.c_str(),
                             (unsigned long long)c.t_start, (unsigned long long)c.t_close,
                             (unsigned long long)c.t_req, (unsigned long long)c.t_done);
            }
            std::fclose(f);
        }

        std::cout << "Tokens: " << results.tokens << '\n';
        std::cout << "Detected: " << results.detected << '\n';
        std::cout << "Accepted: " << results.accepted << '\n';
        std::cout << "Rejected: " << results.rejected << '\n';
        std::cout << "Dispatched: " << results.dispatched << '\n';
        std::cout << "Checksum: " << results.checksum << '\n';
    }
    catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }

    return 0;
}
