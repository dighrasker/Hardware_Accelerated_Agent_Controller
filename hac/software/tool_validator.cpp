
#include "tool_validator.h"

#include <nlohmann/json.hpp>

#include <climits>
#include <initializer_list>
#include <string>

using json = nlohmann::json;

namespace {

ValidationResult reject(const std::string& reason) {
    ValidationResult result;
    result.valid = false;
    result.error = reason;
    return result;
}

bool validate_arguments(
    const json& args,
    std::initializer_list<std::string> required,
    ValidatedToolCall& call,
    std::string& error
) {
    if (!args.is_object()) {
        error = "arguments must be a JSON object";
        return false;
    }

    // Reject extra or missing arguments.
    if (args.size() != required.size()) {
        error = "Incorrect number of arguments";
        return false;
    }

    for (const auto& key : required) {
        if (!args.contains(key)) {
            error = "Missing argument: " + key;
            return false;
        }

        const auto& value = args.at(key);

        // Reject floats, strings, booleans, etc.
        if (!value.is_number_integer()) {
            error = "Argument must be an integer: " + key;
            return false;
        }

        // Our dispatcher uses signed 32-bit integers.
        int64_t number;

        try {
            number = value.get<int64_t>();
        }
        catch (const json::exception&) {
            error = "Integer out of supported range: " + key;
            return false;
        }

        if (number < INT_MIN || number > INT_MAX) {
            error = "Integer out of supported range: " + key;
            return false;
        }

        call.arguments[key] = static_cast<int>(number);
    }

    return true;
}

} // namespace

ValidationResult validate_tool_call(const std::string& payload) {

    // Step 1: Parse JSON.
    json parsed = json::parse(payload, nullptr, false);

    if (parsed.is_discarded()) {
        return reject("Invalid JSON syntax");
    }

    // Step 2: Validate top-level structure.
    if (!parsed.is_object()) {
        return reject("Tool call must be a JSON object");
    }

    if (!parsed.contains("name") ||
        !parsed["name"].is_string()) {
        return reject("Missing or invalid tool name");
    }

    if (!parsed.contains("arguments")) {
        return reject("Missing arguments object");
    }

    if (parsed.size() != 2) {
        return reject("Unexpected top-level fields");
    }

    // Step 3: Identify the tool.
    ValidatedToolCall call;
    call.name = parsed["name"].get<std::string>();

    std::string error;
    bool valid_args = false;

    if (call.name == "read_temperature") {
        valid_args = validate_arguments(
            parsed["arguments"],
            {"sensor_id"},
            call,
            error
        );
    }
    else if (call.name == "capture_image") {
        valid_args = validate_arguments(
            parsed["arguments"],
            {"camera_id"},
            call,
            error
        );
    }
    else if (call.name == "set_motor_speed") {
        valid_args = validate_arguments(
            parsed["arguments"],
            {"motor_id", "speed"},
            call,
            error
        );
    }
    else {
        return reject("Unknown tool: " + call.name);
    }

    if (!valid_args) {
        return reject(error);
    }

    // Step 4: Accept the validated call.
    ValidationResult result;
    result.valid = true;
    result.call = std::move(call);

    return result;
}
