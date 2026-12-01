#pragma once

#include <cstdint>
#include <string>
#include <vector>

// Load hexadecimal token IDs from a .mem file.
std::vector<uint32_t> load_trace(const std::string& path);