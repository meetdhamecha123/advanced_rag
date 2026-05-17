"""
OpenCode Zen - Free LLM Models Testing Script
=============================================
Models tested:
  - MiniMax M2.5 Free
  - DeepSeek V4 Flash Free
  - Nemotron 3 Super Free

Setup:
  1. Go to: https://opencode.ai/workspace/<your-id>/keys
  2. Click "Create API Key" → copy the key
  3. Set it below or use: export OPENCODE_API_KEY="your-key-here"

Install:
  pip install openai
"""

import os
from openai import OpenAI

# ─────────────────────────────────────────────
# CONFIG — paste your key here OR set env var
# ─────────────────────────────────────────────
API_KEY = os.getenv("OPENCODE_API_KEY", "sk-sq1Jx7OfUsRVf2t8onrco2IortBi7zI62jROh5vham8lxKb3qQYK90PjEbZzzHLx")
BASE_URL = "https://opencode.ai/zen/v1"

# Free model IDs on OpenCode Zen
MODELS = {
    "MiniMax M2.5 Free":       "minimax-m2-5-free",
    "DeepSeek V4 Flash Free":  "deepseek-v4-flash-free",
    "Nemotron 3 Super Free":   "nemotron-3-super-free",
}


# ─────────────────────────────────────────────
# CLIENT SETUP
# ─────────────────────────────────────────────
client = OpenAI(
    api_key=API_KEY,
    base_url=BASE_URL,
)


def test_model(display_name: str, model_id: str, prompt: str) -> None:
    """Send a test prompt to a model and print the response."""
    print(f"\n{'='*55}")
    print(f"  Model : {display_name}")
    print(f"  ID    : {model_id}")
    print(f"{'='*55}")

    try:
        response = client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user",   "content": prompt},
            ],
            max_tokens=500,
            temperature=0.3,
        )
        reply = response.choices[0].message.content
        usage = response.usage

        print(f"  Response: {reply}")
        if usage:
            print(f"  Tokens  : {usage.prompt_tokens} in / {usage.completion_tokens} out")

    except Exception as e:
        print(f"  ❌ Error: {e}")


def main():
    print("\n🚀 OpenCode Zen — Free Models Test")
    print(f"   Endpoint: {BASE_URL}")

    if API_KEY == "your-opencode-api-key-here":
        print("\n⚠️  WARNING: Replace API_KEY with your real key from opencode.ai!")
        print("   Or run: export OPENCODE_API_KEY='sk-...your-key...'")
        return

    while True:
        try:
            print(f"\n{'='*55}")
            user_input = input("Enter your prompt (or 'exit'/'quit' to stop): ").strip()
            
            if user_input.lower() in ('exit', 'quit', 'q'):
                print("Exiting...")
                break
                
            if not user_input:
                continue

            for display_name, model_id in MODELS.items():
                test_model(display_name, model_id, user_input)

        except KeyboardInterrupt:
            print("\nExiting...")
            break

    print(f"\n{'='*55}")
    print("  ✅ All tests done!")
    print(f"{'='*55}\n")


if __name__ == "__main__":
    main()