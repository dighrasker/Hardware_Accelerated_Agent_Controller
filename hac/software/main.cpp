
#ifdef GEM5_BENCHMARK
#include <gem5/m5ops.h>
#endif

#include "trace_loader.h"
#include "token_decoder.h"
#include "tool_call_detector.h"
#include "tool_validator.h"
#include "peripheral_dispatcher.h"
#include "hac_timing.h"

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

// Usage:
//   controller_test <trace.mem> <decoder_vocab.bin> [--benchmark] [--csv out.csv]
//
// --csv appends one row per tool call with timestamps taken at the
// same events the RTL testbench uses:
//
//   t_start : Before processing the <tool_call> token
//   t_close : Before processing the </tool_call> token
//   t_req   : Immediately before dispatcher.dispatch()
//   t_done  : Immediately after dispatcher.dispatch()
//
// A TRACE row records the total token-processing duration.
//
// Timing units are determined by hac_timing.h.
// GEM5_BENCHMARK enables gem5 statistics reset/dump operations.

struct BenchmarkResults {
    uint64_t tokens = 0;
    uint64_t detected = 0;
    uint64_t accepted = 0;
    uint64_t rejected = 0;
    uint64_t dispatched = 0;
    uint64_t checksum = 0;
};

struct CallRecord {
    uint64_t start_tok = 0;

    uint64_t t_start = 0;
    uint64_t t_close = 0;
    uint64_t t_req = 0;
    uint64_t t_done = 0;

    std::string outcome = "X aborted";
};

static constexpr uint32_t TOK_TOOL_START = 151657;
static constexpr uint32_t TOK_TOOL_END   = 151658;

static std::string outcome_of(const ValidatedToolCall& c) {

    if (c.name == "read_temperature") {
        return "D 1 " +
               std::to_string(c.arguments.at("sensor_id")) +
               " 0";
    }

    if (c.name == "capture_image") {
        return "D 2 " +
               std::to_string(c.arguments.at("camera_id")) +
               " 0";
    }

    return "D 3 " +
           std::to_string(c.arguments.at("motor_id")) +
           " " +
           std::to_string(c.arguments.at("speed"));
}

static std::string csv_safe(std::string s) {
    for (char& ch : s) {
        if (ch == ',' || ch == '\n') {
            ch = ';';
        }
    }
    return s;
}

int main(int argc, char* argv[]) {

    if (argc < 3) {
        std::cerr
            << "Usage: " << argv[0]
            << " <trace.mem> <decoder_vocab.bin>"
            << " [--benchmark] [--csv out.csv]\n";

        return 1;
    }

    bool benchmark = false;
    std::string csv_path;

    for (int i = 3; i < argc; ++i) {

        std::string a = argv[i];

        if (a == "--benchmark") {
            benchmark = true;
        }
        else if (a == "--csv" && i + 1 < argc) {
            csv_path = argv[++i];
        }
        else {
            std::cerr << "Unknown option: " << a << '\n';
            return 1;
        }
    }

    try {

        // =====================================================
        // INITIALIZATION (NOT MEASURED)
        // =====================================================

        const auto token_ids = load_trace(argv[1]);
        const TokenDecoder decoder(argv[2]);

        ToolCallDetector detector(decoder);
        PeripheralDispatcher dispatcher;

        BenchmarkResults results;

        std::vector<CallRecord> calls;
        calls.reserve(1024);

        bool open = false;

        // =====================================================
        // BEGIN CONTROLLER REGION
        // =====================================================

#ifdef GEM5_BENCHMARK
        m5_reset_stats(0, 0);
#endif

        // Start timestamp for entire token-processing region.
        const uint64_t t_first = hac_now_ns();

        // Indexed loop provides token index "ti".
        for (size_t ti = 0; ti < token_ids.size(); ++ti) {

            const uint32_t token_id = token_ids[ti];

            ++results.tokens;

            // -------------------------------------------------
            // TOOL CALL START
            // -------------------------------------------------

            if (token_id == TOK_TOOL_START) {

                const uint64_t t = hac_now_ns();

                // A previously open call is considered aborted.
                // Its record retains the default outcome.

                calls.push_back(CallRecord{});

                calls.back().start_tok = ti;
                calls.back().t_start = t;

                open = true;
            }

            // -------------------------------------------------
            // TOOL CALL END
            // -------------------------------------------------

            else if (token_id == TOK_TOOL_END && open) {

                calls.back().t_close = hac_now_ns();
            }

            // -------------------------------------------------
            // TOKEN DECODING AND TOOL CALL DETECTION
            // -------------------------------------------------

            auto payload = detector.process_token(token_id);

            if (!payload.has_value()) {
                continue;
            }

            open = false;

            ++results.detected;

            // -------------------------------------------------
            // TOOL CALL VALIDATION
            // -------------------------------------------------

            ValidationResult validation =
                validate_tool_call(*payload);

            if (!validation.valid) {

                ++results.rejected;

                calls.back().outcome =
                    "X " + csv_safe(validation.error);

                if (!benchmark) {
                    std::cout
                        << "REJECTED: "
                        << validation.error
                        << '\n';
                }

                continue;
            }

            ++results.accepted;

            calls.back().outcome =
                outcome_of(validation.call);

            // -------------------------------------------------
            // PERIPHERAL DISPATCH
            // -------------------------------------------------

            calls.back().t_req = hac_now_ns();

            DispatchResult dispatch_result =
                dispatcher.dispatch(validation.call);

            calls.back().t_done = hac_now_ns();

            if (dispatch_result.success) {
                ++results.dispatched;
            }

            // Preserve observable dispatch result.
            results.checksum +=
                dispatch_result.message.size();

            if (!benchmark) {

                std::cout
                    << "ACCEPTED: "
                    << validation.call.name
                    << '\n';

                std::cout
                    << "Dispatch: "
                    << dispatch_result.message
                    << '\n';
            }
        }

        // Finish processing incomplete tool calls.
        detector.finish();

        // End timestamp for entire controller region.
        const uint64_t t_last = hac_now_ns();

#ifdef GEM5_BENCHMARK
        m5_dump_stats(0, 0);
#endif

        // =====================================================
        // END CONTROLLER REGION
        // =====================================================

        // =====================================================
        // CSV OUTPUT (NOT MEASURED)
        // =====================================================

        if (!csv_path.empty()) {

            FILE* f = std::fopen(csv_path.c_str(), "a");

            if (!f) {
                throw std::runtime_error(
                    "cannot open " + csv_path
                );
            }

            // Total trace-processing duration.
            std::fprintf(
                f,
                "TRACE,%s,%llu,%llu\n",
                argv[1],
                (unsigned long long)token_ids.size(),
                (unsigned long long)(t_last - t_first)
            );

            // Per-call timestamps.
            for (size_t i = 0; i < calls.size(); ++i) {

                const CallRecord& c = calls[i];

                std::fprintf(
                    f,
                    "CALL,%s,%zu,%llu,%s,%llu,%llu,%llu,%llu\n",
                    argv[1],
                    i,
                    (unsigned long long)c.start_tok,
                    c.outcome.c_str(),
                    (unsigned long long)c.t_start,
                    (unsigned long long)c.t_close,
                    (unsigned long long)c.t_req,
                    (unsigned long long)c.t_done
                );
            }

            std::fclose(f);
        }

        // =====================================================
        // FINAL RESULTS (NOT MEASURED)
        // =====================================================

        std::cout
            << "Tokens: "
            << results.tokens
            << '\n';

        std::cout
            << "Detected: "
            << results.detected
            << '\n';

        std::cout
            << "Accepted: "
            << results.accepted
            << '\n';

        std::cout
            << "Rejected: "
            << results.rejected
            << '\n';

        std::cout
            << "Dispatched: "
            << results.dispatched
            << '\n';

        std::cout
            << "Checksum: "
            << results.checksum
            << '\n';
    }

    catch (const std::exception& e) {

        std::cerr
            << "Error: "
            << e.what()
            << '\n';

        return 1;
    }

    return 0;
}
