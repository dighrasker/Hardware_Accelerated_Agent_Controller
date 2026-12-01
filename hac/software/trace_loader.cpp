#include "trace_loader.h"

#include <fstream>
#include <sstream>
#include <stdexcept>

std::vector<uint32_t> load_trace(const std::string& path) {
    std::ifstream file(path);

    if (!file.is_open()) {
        throw std::runtime_error("Cannot open trace: " + path);
    }

    std::vector<uint32_t> token_ids;
    std::string line;

    while (std::getline(file, line)) {
        if (line.empty()) {
            continue;
        }

        std::istringstream stream(line);
        uint32_t token_id;
        std::string extra;

        if (!(stream >> std::hex >> token_id) || (stream >> extra)) {
            throw std::runtime_error(
                "Invalid token ID in trace: " + line
            );
        }

        token_ids.push_back(token_id);
    }

    if (file.bad()) {
        throw std::runtime_error("Error reading trace: " + path);
    }

    return token_ids;
}