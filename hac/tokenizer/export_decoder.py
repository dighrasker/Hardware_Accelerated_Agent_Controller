
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "tokenizer.json"
OUTPUT = ROOT / "decoder_vocab.bin"


def byte_to_unicode():
    """Reconstruct the GPT-2/Qwen ByteLevel byte mapping."""
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs.copy()

    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1

    return dict(zip(cs, bs))


with INPUT.open("r", encoding="utf-8") as f:
    tokenizer = json.load(f)

# Reverse mapping: ByteLevel Unicode character -> original byte
reverse_map = byte_to_unicode()

# Build ID -> raw bytes
vocab = {}

for token, token_id in tokenizer["model"]["vocab"].items():
    vocab[token_id] = bytes(reverse_map[ord(ch)] for ch in token)

# Special tokens represent literal text, not ByteLevel-encoded bytes.
for entry in tokenizer["added_tokens"]:
    token_id = entry["id"]
    vocab[token_id] = entry["content"].encode("utf-8")

max_id = max(vocab)

# Binary format:
# uint32 entry_count
# Repeated: uint32 byte_length, followed by raw bytes
with OUTPUT.open("wb") as f:
    f.write(struct.pack("<I", max_id + 1))

    for token_id in range(max_id + 1):
        if token_id not in vocab:
            f.write(struct.pack("<I", 0xFFFFFFFF))
            continue

        data = vocab[token_id]
        f.write(struct.pack("<I", len(data)))
        f.write(data)

print(f"Exported {len(vocab)} token entries")
print(f"Maximum token ID: {max_id}")
print(f"Saved to: {OUTPUT}")
