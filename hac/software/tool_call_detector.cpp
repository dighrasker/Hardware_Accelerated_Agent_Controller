
#include "tool_call_detector.h"

#include <utility>

// Verify these IDs against your tokenizer.json.
static constexpr uint32_t THINK_START = 151667;
static constexpr uint32_t THINK_END   = 151668;

ToolCallDetector::ToolCallDetector(const TokenDecoder& decoder)
    : decoder_(decoder) {}

std::optional<std::string>
ToolCallDetector::process_token(uint32_t token_id) {

    // Enter a thinking block.
    if (token_id == THINK_START) {
        inside_think_ = true;

        // Discard any partially captured tool call.
        buffer_.clear();
        state_ = State::IDLE;

        return std::nullopt;
    }

    // Exit a thinking block.
    if (token_id == THINK_END) {
        inside_think_ = false;
        return std::nullopt;
    }

    // Ignore all tokens while inside a thinking block.
    if (inside_think_) {
        return std::nullopt;
    }

    // Existing tool-call detection.
    switch (state_) {

        case State::IDLE:
            if (token_id == TOOL_START) {
                buffer_.clear();
                state_ = State::CAPTURING;
            }
            break;

        case State::CAPTURING:
            if (token_id == TOOL_END) {
                state_ = State::IDLE;

                std::string completed = std::move(buffer_);
                buffer_.clear();

                return completed;
            }

            if (token_id == TOOL_START) {
                // Recover from an incomplete previous call.
                buffer_.clear();
            }
            else {
                decoder_.append_token(token_id, buffer_);
            }
            break;
    }

    return std::nullopt;
}

void ToolCallDetector::finish() {
    buffer_.clear();
    state_ = State::IDLE;
    inside_think_ = false;
}