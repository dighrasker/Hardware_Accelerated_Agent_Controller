
#include "trace_loader.h"
#include "token_decoder.h"
#include "tool_call_detector.h"
#include "tool_validator.h"
#include "peripheral_dispatcher.h"

#include <exception>
#include <iostream>

int main(int argc, char* argv[]) {

    if (argc != 3) {
        std::cerr << "Usage: " << argv[0]
                  << " <trace.mem> <decoder_vocab.bin>\n";
        return 1;
    }

    try {
        // Initialization (excluded from future timing).
        const auto token_ids = load_trace(argv[1]);
        const TokenDecoder decoder(argv[2]);

        ToolCallDetector detector(decoder);
        PeripheralDispatcher dispatcher;

        size_t detected_calls = 0;
        size_t accepted_calls = 0;
        size_t rejected_calls = 0;

        // Process the token stream sequentially.
        for (uint32_t token_id : token_ids) {

            auto payload = detector.process_token(token_id);

            if (!payload.has_value()) {
                continue;
            }

            // A complete tool call has just arrived.
            ++detected_calls;

            ValidationResult result =
                validate_tool_call(*payload);

            std::cout << "\nCall " << detected_calls << ": ";

            if (!result.valid) {
                ++rejected_calls;

                std::cout << "REJECTED\n";
                std::cout << "Reason: "
                          << result.error << '\n';

                continue;
            }

            ++accepted_calls;

            std::cout << "ACCEPTED\n";
            std::cout << "Tool: "
                      << result.call.name << '\n';

            for (const auto& [key, value] :
                 result.call.arguments) {
                std::cout << "  "
                          << key << " = "
                          << value << '\n';
            }

            // Dispatch immediately after validation.
            DispatchResult dispatch_result =
                dispatcher.dispatch(result.call);

            std::cout << "Dispatch: "
                      << (dispatch_result.success
                          ? "SUCCESS" : "FAILED")
                      << '\n';

            std::cout << "Result: "
                      << dispatch_result.message << '\n';
        }

        detector.finish();

        std::cout << "\n===== Summary =====\n";
        std::cout << "Detected: " << detected_calls << '\n';
        std::cout << "Accepted: " << accepted_calls << '\n';
        std::cout << "Rejected: " << rejected_calls << '\n';
    }
    catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }

    return 0;
}
