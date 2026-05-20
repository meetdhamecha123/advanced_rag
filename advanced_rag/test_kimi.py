import requests

# NVIDIA API Endpoint
INVOKE_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

# Your NVIDIA API Key
API_KEY = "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"

# Enable / Disable Streaming
STREAM = True

# User Prompt
USER_PROMPT = input("Enter your prompt for Kimi: ")

# Request Headers
headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
    "Accept": "text/event-stream" if STREAM else "application/json",
}

# Request Payload
payload = { 
    "model": "moonshotai/kimi-k2.6",
    "messages": [
        {
            "role": "user",
            "content": USER_PROMPT
        }
    ],
    "max_tokens": 4096,
    "temperature": 0.7,
    "top_p": 1.0,
    "stream": STREAM,
    "chat_template_kwargs": {
        "thinking": False
    }
}

# Send Request
response = requests.post(
    INVOKE_URL,
    headers=headers,
    json=payload,
    stream=STREAM,
    timeout=300
)

# Raise exception if request fails
response.raise_for_status()

# =========================
# STREAMING RESPONSE
# =========================
if STREAM:
    print("\nAI Response:\n")

    full_response = ""

    for line in response.iter_lines():

        if not line:
            continue

        decoded_line = line.decode("utf-8")

        # Skip SSE prefix
        if decoded_line.startswith("data: "):
            decoded_line = decoded_line[len("data: "):]

        # Stream end
        if decoded_line.strip() == "[DONE]":
            break

        try:
            import json

            data = json.loads(decoded_line)

            delta = (
                data.get("choices", [{}])[0]
                .get("delta", {})
                .get("content", "")
            )

            if delta:
                print(delta, end="", flush=True)
                full_response += delta

        except Exception:
            pass

    print("\n")

# =========================
# NON-STREAMING RESPONSE
# =========================
else:
    data = response.json()

    answer = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )

    print("\nAI Response:\n")
    print(answer)
