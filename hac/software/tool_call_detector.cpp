
#include "tool_call_detector.h"

#include <utility>

ToolCallDetector::ToolCallDetector(const TokenDecoder& decoder)
    : decoder_(decoder) {}

std::optional<std::string>
ToolCallDetector::process_token(uint32_t token_id) {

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
}
