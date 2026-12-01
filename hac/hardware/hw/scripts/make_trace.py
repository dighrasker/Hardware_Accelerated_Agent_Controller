#!/usr/bin/env python3
"""
make_trace.py -- turn model-output text into a .mem / .json trace pair, using
Qwen3's real tokenizer (same format as the traces from the LLM runs).

Special tokens written as text (<tool_call>, </tool_call>, <|im_end|>, <think>)
are encoded as their single special IDs, exactly like real model output.

  python3 scripts/make_trace.py --tokenizer tokenizer.json -o traces/motor_negative \\
      '<tool_call>\\n{"name": "set_motor_speed", "arguments": {"motor_id": 2, "speed": -75}}\\n</tool_call><|im_end|>'

Use \\n in the text for a newline.
"""
import argparse
import json
import sys

try:
    from tokenizers import Tokenizer
except ImportError:
    sys.exit("ERROR: pip install tokenizers")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text")
    ap.add_argument("-o", "--out", required=True, help="output path without extension")
    ap.add_argument("--tokenizer", required=True)
    a = ap.parse_args()

    text = a.text.replace("\\n", "\n")
    tk = Tokenizer.from_file(a.tokenizer)
    ids = tk.encode(text, add_special_tokens=False).ids
    with open(a.out + ".mem", "w") as f:
        f.write("".join(f"{i:05X}\n" for i in ids))
    with open(a.out + ".json", "w") as f:
        json.dump({
            "name": a.out.split("/")[-1], "source": "synthetic (make_trace.py)",
            "generated_text": text, "token_count": len(ids), "token_ids": ids,
            "tokens": [{"index": n, "id": i, "hex": f"{i:05X}",
                        "decoded": tk.decode([i], skip_special_tokens=False)}
                       for n, i in enumerate(ids)],
        }, f, indent=2)
    print(f"{a.out}.mem: {len(ids)} tokens")


if __name__ == "__main__":
    main()
