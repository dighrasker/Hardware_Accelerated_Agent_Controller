
#include "tool_call_detector.h"

ToolCallDetector::ToolCallDetector(const TokenDecoder& decoder)
    : decoder_(decoder) {}

void ToolCallDetector::process_token(uint32_t token_id) {

    switch (state_) {

        case State::IDLE:

            if (token_id == TOOL_START) {
                buffer_.clear();
                state_ = State::CAPTURING;
            }

            break;

        case State::CAPTURING:

            if (token_id == TOOL_END) {
                completed_calls_.push_back(buffer_);
                buffer_.clear();
                state_ = State::IDLE;
            }
            else if (token_id == TOOL_START) {
                // A new start before the previous call ended.
                // Discard the incomplete call and restart.
                buffer_.clear();
            }
            else {
                decoder_.append_token(token_id, buffer_);
            }

            break;
    }
}

void ToolCallDetector::finish() {
    // Discard any incomplete call at end of trace.
    buffer_.clear();
    state_ = State::IDLE;
}

const std::vector<std::string>&
ToolCallDetector::get_calls() const {
    return completed_calls_;
}
