
import torch
from transformers import AutoTokenizer, AutoModelForCausalLM

MODEL = "Qwen/Qwen3-0.6B"

device = "mps" if torch.backends.mps.is_available() else "cpu"
print("Using device:", device)

tokenizer = AutoTokenizer.from_pretrained(MODEL)

model = AutoModelForCausalLM.from_pretrained(
    MODEL,
    torch_dtype=torch.float32,
).to(device)

model.eval()

tools = [
    {
        "type": "function",
        "function": {
            "name": "read_temperature",
            "description": "Read temperature from a sensor.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sensor_id": {
                        "type": "integer",
                        "description": "Sensor identifier"
                    }
                },
                "required": ["sensor_id"]
            }
        }
    }
]

messages = [
    {
        "role": "user",
        "content": "Read the temperature from sensor 0."
    }
]

prompt = tokenizer.apply_chat_template(
    messages,
    tools=tools,
    tokenize=False,
    add_generation_prompt=True,
    enable_thinking=False,
)

inputs = tokenizer(prompt, return_tensors="pt").to(device)

with torch.no_grad():
    outputs = model.generate(
        **inputs,
        max_new_tokens=128,
        do_sample=False,
        pad_token_id=tokenizer.eos_token_id,
    )

generated_ids = outputs[0][inputs["input_ids"].shape[1]:]

print("\n=== GENERATED OUTPUT ===")
print(tokenizer.decode(generated_ids, skip_special_tokens=False))

print("\n=== TOKEN IDs ===")
print(generated_ids.tolist())

