
#include "trace_loader.h"
#include "token_decoder.h"
#include "tool_call_detector.h"
#include "tool_validator.h"

#include <exception>
#include <iostream>

int main(int argc, char* argv[]) {

    if (argc != 3) {
        std::cerr << "Usage: " << argv[0]
                  << " <trace.mem> <decoder_vocab.bin>\n";
        return 1;
    }

    try {
        // Initialization
        const auto token_ids = load_trace(argv[1]);
        const TokenDecoder decoder(argv[2]);

        ToolCallDetector detector(decoder);

        // Streaming token processing
        for (uint32_t token_id : token_ids) {
            detector.process_token(token_id);
        }

        detector.finish();

        const auto& calls = detector.get_calls();

        std::cout << "Detected " << calls.size()
                  << " complete tool call(s)\n";

        // Validate extracted payloads.
        for (size_t i = 0; i < calls.size(); ++i) {

            ValidationResult result =
                validate_tool_call(calls[i]);

            std::cout << "\nCall " << i + 1 << ": ";

            if (result.valid) {
                std::cout << "ACCEPTED\n";
                std::cout << "Tool: "
                          << result.call.name << '\n';

                for (const auto& [key, value] :
                     result.call.arguments) {
                    std::cout << "  "
                              << key << " = "
                              << value << '\n';
                }
            }
            else {
                std::cout << "REJECTED\n";
                std::cout << "Reason: "
                          << result.error << '\n';
            }
        }
    }
    catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }

    return 0;
}
