#pragma once

#include "token_decoder.h"

#include <cstdint>
#include <optional>
#include <string>

class ToolCallDetector {
public:
    explicit ToolCallDetector(const TokenDecoder& decoder);

    std::optional<std::string> process_token(uint32_t token_id);

    void finish();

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

    // Track whether we're inside a <think> block.
    bool inside_think_ = false;
};