
#pragma once

#include <string>
#include <unordered_map>

struct ValidatedToolCall {
    std::string name;
    std::unordered_map<std::string, int> arguments;
};

struct ValidationResult {
    bool valid = false;

    ValidatedToolCall call;

    std::string error;
};

ValidationResult validate_tool_call(const std::string& payload);
