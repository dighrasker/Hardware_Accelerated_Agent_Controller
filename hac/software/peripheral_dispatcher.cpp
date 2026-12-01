
#include "peripheral_dispatcher.h"

#include <string>

DispatchResult PeripheralDispatcher::dispatch(
    const ValidatedToolCall& call
) {
    if (call.name == "read_temperature") {
        const int sensor_id = call.arguments.at("sensor_id");

        // Deterministic simulated reading in millidegrees Celsius.
        const int temperature_mC = 25000 + sensor_id * 100;

        return {
            true,
            "Temperature sensor " + std::to_string(sensor_id) +
            ": " + std::to_string(temperature_mC) + " mC"
        };
    }

    if (call.name == "capture_image") {
        const int camera_id = call.arguments.at("camera_id");

        const int count = ++camera_captures_[camera_id];

        return {
            true,
            "Camera " + std::to_string(camera_id) +
            ": capture triggered (count=" +
            std::to_string(count) + ")"
        };
    }

    if (call.name == "set_motor_speed") {
        const int motor_id = call.arguments.at("motor_id");
        const int speed = call.arguments.at("speed");

        motor_speeds_[motor_id] = speed;

        return {
            true,
            "Motor " + std::to_string(motor_id) +
            ": speed set to " + std::to_string(speed)
        };
    }

    return {false, "Unsupported tool"};
}
