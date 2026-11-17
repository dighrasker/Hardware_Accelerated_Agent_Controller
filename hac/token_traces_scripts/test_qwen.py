
from transformers import AutoTokenizer

MODEL = "Qwen/Qwen3-0.6B"

tokenizer = AutoTokenizer.from_pretrained(MODEL)

print("Tokenizer loaded successfully!")
print("Vocabulary size:", len(tokenizer))

text = "Hello, world!"
ids = tokenizer.encode(text, add_special_tokens=False)

print("Token IDs:", ids)
print("Tokens:", tokenizer.convert_ids_to_tokens(ids))
print("Decoded:", tokenizer.decode(ids))

