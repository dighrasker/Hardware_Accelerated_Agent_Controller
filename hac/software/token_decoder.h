
#pragma once

#include <cstdint>
#include <string>
#include <vector>

class TokenDecoder {
public:
    explicit TokenDecoder(const std::string& vocab_path);

    // Decode a complete sequence of token IDs.
    std::string decode(const std::vector<uint32_t>& token_ids) const;

    // Append the bytes represented by one token.
    void append_token(uint32_t token_id, std::string& output) const;

private:
    std::vector<std::string> vocabulary_;
    std::vector<bool> valid_;
};
