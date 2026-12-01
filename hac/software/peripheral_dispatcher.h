
#pragma once

#include "tool_validator.h"

#include <string>
#include <unordered_map>

struct DispatchResult {
    bool success = false;
    std::string message;
};

class PeripheralDispatcher {
public:
    DispatchResult dispatch(const ValidatedToolCall& call);

private:
    std::unordered_map<int, int> motor_speeds_;
    std::unordered_map<int, int> camera_captures_;
};
