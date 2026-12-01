
#include "token_decoder.h"

#include <fstream>
#include <stdexcept>

namespace {

uint32_t read_u32(std::ifstream& file) {
    unsigned char bytes[4];

    if (!file.read(reinterpret_cast<char*>(bytes), 4)) {
        throw std::runtime_error("Invalid decoder vocabulary file");
    }

    return uint32_t(bytes[0])
         | (uint32_t(bytes[1]) << 8)
         | (uint32_t(bytes[2]) << 16)
         | (uint32_t(bytes[3]) << 24);
}

} // namespace

TokenDecoder::TokenDecoder(const std::string& vocab_path) {
    std::ifstream file(vocab_path, std::ios::binary);

    if (!file) {
        throw std::runtime_error("Cannot open vocabulary: " + vocab_path);
    }

    const uint32_t count = read_u32(file);

    // Sanity check against a corrupted vocabulary header.
    if (count == 0 || count > 1000000) {
        throw std::runtime_error("Invalid vocabulary size");
    }

    vocabulary_.resize(count);
    valid_.resize(count, false);

    for (uint32_t id = 0; id < count; ++id) {
        const uint32_t length = read_u32(file);

        // Missing vocabulary entry.
        if (length == 0xFFFFFFFF) {
            continue;
        }

        if (length > 1000000) {
            throw std::runtime_error("Invalid token length");
        }

        std::string token(length, '\0');

        if (!file.read(token.data(), length)) {
            throw std::runtime_error("Truncated vocabulary file");
        }

        vocabulary_[id] = std::move(token);
        valid_[id] = true;
    }
}

void TokenDecoder::append_token(
    uint32_t token_id,
    std::string& output
) const {
    if (token_id >= vocabulary_.size() || !valid_[token_id]) {
        throw std::runtime_error(
            "Unknown token ID: " + std::to_string(token_id)
        );
    }

    output += vocabulary_[token_id];
}

std::string TokenDecoder::decode(
    const std::vector<uint32_t>& token_ids
) const {
    std::string output;

    for (uint32_t token_id : token_ids) {
        append_token(token_id, output);
    }

    return output;
}
