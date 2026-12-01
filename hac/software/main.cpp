
#include "trace_loader.h"
#include "token_decoder.h"
#include "tool_call_detector.h"
#include "tool_validator.h"
#include "peripheral_dispatcher.h"

#include <cstdint>
#include <exception>
#include <iostream>
#include <string>

struct BenchmarkResults {
    uint64_t tokens = 0;
    uint64_t detected = 0;
    uint64_t accepted = 0;
    uint64_t rejected = 0;
    uint64_t dispatched = 0;
    uint64_t checksum = 0;
};

int main(int argc, char* argv[]) {
    if (argc < 3 || argc > 4) {
        std::cerr << "Usage: " << argv[0]
                  << " <trace.mem> <decoder_vocab.bin>"
                  << " [--benchmark]\n";
        return 1;
    }

    const bool benchmark = (argc == 4);

    if (benchmark && std::string(argv[3]) != "--benchmark") {
        std::cerr << "Unknown option: " << argv[3] << '\n';
        return 1;
    }

    try {
        // Initialization: outside the future measured region.
        const auto token_ids = load_trace(argv[1]);
        const TokenDecoder decoder(argv[2]);

        ToolCallDetector detector(decoder);
        PeripheralDispatcher dispatcher;
        BenchmarkResults results;

        // ===== BEGIN CONTROLLER REGION =====

        for (uint32_t token_id : token_ids) {
            ++results.tokens;

            auto payload = detector.process_token(token_id);

            if (!payload.has_value()) {
                continue;
            }

            ++results.detected;

            ValidationResult validation =
                validate_tool_call(*payload);

            if (!validation.valid) {
                ++results.rejected;

                if (!benchmark) {
                    std::cout << "REJECTED: "
                              << validation.error << '\n';
                }

                continue;
            }

            ++results.accepted;

            DispatchResult dispatch_result =
                dispatcher.dispatch(validation.call);

            if (dispatch_result.success) {
                ++results.dispatched;
            }

            // Retain an observable result of dispatch.
            results.checksum += dispatch_result.message.size();

            if (!benchmark) {
                std::cout << "ACCEPTED: "
                          << validation.call.name << '\n';
                std::cout << "Dispatch: "
                          << dispatch_result.message << '\n';
            }
        }

        detector.finish();

        // ===== END CONTROLLER REGION =====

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
