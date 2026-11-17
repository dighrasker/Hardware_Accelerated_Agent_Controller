
import json
import random
from pathlib import Path

import torch
from transformers import AutoTokenizer, AutoModelForCausalLM

# --------------------------------------------------
# Configuration
# --------------------------------------------------

MODEL_NAME = "Qwen/Qwen3-0.6B"
OUTPUT_DIR = Path("traces")
OUTPUT_DIR.mkdir(exist_ok=True)

SEED = 573

random.seed(SEED)
torch.manual_seed(SEED)

device = "mps" if torch.backends.mps.is_available() else "cpu"

print(f"Using device: {device}")

# --------------------------------------------------
# Load tokenizer and model
# --------------------------------------------------

tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)

model = AutoModelForCausalLM.from_pretrained(
    MODEL_NAME,
    dtype=torch.float16 if device == "mps" else torch.float32,
).to(device)

model.eval()

# --------------------------------------------------
# Define peripheral tool schemas
# --------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_temperature",
            "description": "Read temperature from an I2C sensor.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sensor_id": {"type": "integer"}
                },
                "required": ["sensor_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "capture_image",
            "description": "Capture an image using the camera.",
            "parameters": {
                "type": "object",
                "properties": {
                    "camera_id": {"type": "integer"}
                },
                "required": ["camera_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_motor_speed",
            "description": "Set the PWM motor speed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "motor_id": {"type": "integer"},
                    "speed": {"type": "integer"}
                },
                "required": ["motor_id", "speed"]
            }
        }
    }
]

VALID_TOOLS = {
    "read_temperature": {"sensor_id"},
    "capture_image": {"camera_id"},
    "set_motor_speed": {"motor_id", "speed"}
}

# --------------------------------------------------
# Test prompts
# --------------------------------------------------

PROMPTS = {
    "single_temperature": "Read temperature from sensor 0.",
    "single_camera": "Capture an image using camera 0.",
    "single_motor": "Set motor 0 speed to 50 percent.",
    "temperature_alt": "Read temperature from sensor 3.",
    "motor_alt": "Set motor 1 speed to 90 percent.",
    "multiple_calls": (
        "Read temperature from sensor 0 and "
        "capture an image using camera 0."
    ),
    "no_tool_call": (
        "Explain what an I2C bus is in one sentence. "
        "Do not use any tools."
    )
}

# --------------------------------------------------
# Helper: extract valid tool calls
# --------------------------------------------------

def extract_tool_calls(text):
    calls = []
    start_tag = "<tool_call>"
    end_tag = "</tool_call>"

    position = 0

    while True:
        start = text.find(start_tag, position)
        if start == -1:
            break

        end = text.find(end_tag, start)
        if end == -1:
            break

        payload = text[start + len(start_tag):end].strip()

        try:
            obj = json.loads(payload)

            name = obj.get("name")
	    arguments = obj.get("arguments")

	    if (
	        name in VALID_TOOLS
	        and isinstance(arguments, dict)
	        and set(arguments.keys()) == VALID_TOOLS[name]
	        and all(type(value) is int for value in arguments.values())
	    ):
    	    	calls.append(obj)

        except json.JSONDecodeError:
            pass

        position = end + len(end_tag)

    return calls


# --------------------------------------------------
# Helper: save JSON and MEM files
# --------------------------------------------------

def save_trace(name, prompt, token_ids, source):
    text = tokenizer.decode(
        token_ids,
        skip_special_tokens=False
    )

    token_details = []

    for index, token_id in enumerate(token_ids):
        token_details.append({
            "index": index,
            "id": token_id,
            "hex": f"{token_id:05X}",
            "token": tokenizer.convert_ids_to_tokens(token_id),
            "decoded": tokenizer.decode(
                [token_id],
                skip_special_tokens=False
            )
        })

    expected_calls = extract_tool_calls(text)

    trace = {
        "name": name,
        "source": source,
        "model": MODEL_NAME,
        "prompt": prompt,
        "generated_text": text,
        "token_count": len(token_ids),
        "token_ids": token_ids,
        "tokens": token_details,
        "expected_tool_calls": expected_calls
    }

    json_path = OUTPUT_DIR / f"{name}.json"
    mem_path = OUTPUT_DIR / f"{name}.mem"

    with open(json_path, "w") as f:
        json.dump(trace, f, indent=2)

    with open(mem_path, "w") as f:
        for token_id in token_ids:
            f.write(f"{token_id:05X}\n")

    print(
        f"Saved {name}: "
        f"{len(token_ids)} tokens, "
        f"{len(expected_calls)} tool calls"
    )

    return text


# --------------------------------------------------
# Generate real LLM traces
# --------------------------------------------------

generated_texts = {}

for name, prompt in PROMPTS.items():

    print(f"\nGenerating: {name}")

    messages = [
        {"role": "user", "content": prompt}
    ]

    formatted_prompt = tokenizer.apply_chat_template(
        messages,
        tools=TOOLS,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False
    )

    inputs = tokenizer(
        formatted_prompt,
        return_tensors="pt"
    ).to(device)

    with torch.no_grad():
        outputs = model.generate(
            **inputs,
            max_new_tokens=256,
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id
        )

    input_length = inputs["input_ids"].shape[1]

    generated_ids = outputs[0][input_length:].tolist()

    generated_texts[name] = save_trace(
        name,
        prompt,
        generated_ids,
        source="qwen"
    )

# --------------------------------------------------
# Generate malformed traces
# --------------------------------------------------

print("\nGenerating malformed traces...")

base = generated_texts["single_temperature"]

MALFORMED = {
    "malformed_missing_close": base.replace(
        "</tool_call>", ""
    ),
    "malformed_invalid_json": base.replace(
        '"sensor_id": 0',
        '"sensor_id":'
    ),
    "malformed_unknown_tool": base.replace(
        '"read_temperature"',
        '"unknown_tool"'
    )
}

for name, text in MALFORMED.items():

    ids = tokenizer.encode(
        text,
        add_special_tokens=False
    )

    save_trace(
        name,
        "Mutation of single_temperature",
        ids,
        source="mutation"
    )

print("\nAll traces generated successfully!")

