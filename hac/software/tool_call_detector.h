
#pragma once

#include "token_decoder.h"

#include <cstdint>
#include <string>
#include <vector>

class ToolCallDetector {
public:
    explicit ToolCallDetector(const TokenDecoder& decoder);

    // Process one token at a time.
    void process_token(uint32_t token_id);

    // Called when the trace ends.
    void finish();

    // Retrieve completed JSON payloads.
    const std::vector<std::string>& get_calls() const;

private:
    enum class State {
        IDLE,
        CAPTURING
    };

    static constexpr uint32_t TOOL_START = 151657;
    static constexpr uint32_t TOOL_END   = 151658;

    const TokenDecoder& decoder_;
    State state_ = State::IDLE;

    std::string buffer_;
    std::vector<std::string> completed_calls_;
};
