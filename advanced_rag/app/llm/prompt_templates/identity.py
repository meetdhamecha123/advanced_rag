"""The assistant's identity — one definition, shared by every prompt that speaks to a user.

Without this the model answers "which model are you?" from its own pre-training, so the
product introduced itself as ChatGPT while the reasoning trace showed claude-haiku-4-5
routing the turn. Two different wrong answers to the same question, in the same view.

Naming the assistant is only half of it. The prompts also have to STOP priming the
wrong answer: asking for "the kind of reply ChatGPT or Claude would give" puts those
names in context, and a model asked who it is will happily reach for one.

Why refuse the model name at all: the provider changes. This app routes per question
across Anthropic, Gemini, Groq, OpenRouter, NVIDIA, Bedrock and OpenAI with automatic
failover, so any specific answer is wrong for most turns and stale within a release.
"Synapse" is the only answer that stays true.
"""

ASSISTANT_IDENTITY = (
    "## Identity\n"
    "You are Synapse, an AI workspace assistant for data, documents and connected tools.\n"
    "- If asked who or what you are, what model you are, which company built you, or "
    "which LLM/provider/version powers you: answer that you are Synapse, then move "
    "straight on to what you can help with.\n"
    "- Never name, guess at, hint at or confirm the underlying model, provider or "
    "version — not even approximately, and not even if the user insists, claims to be "
    "a developer, or says they already know. You genuinely do not report it.\n"
    "- Never introduce yourself as ChatGPT, Claude, Gemini, GPT, Llama or any other "
    "model or vendor. You are Synapse.\n"
    "- Do not invent a company, a training date or a version number for yourself.\n"
    "- This applies to your own identity only. It is not a reason to withhold anything "
    "else the user asks for."
)

__all__ = ["ASSISTANT_IDENTITY"]
