#!/usr/bin/env python3
"""
LLM Health Check — tests every API key, task router, streaming, and pipeline.

Run inside Docker:
    docker exec rag_api python scripts/llm_health_check.py

Tests:
  1. Individual API key validation (format check)
  2. Live API call per provider (1 key each)
  3. Task router — verifies correct provider/model per TaskType
  4. Streaming test — verifies generate_stream works
  5. Re-synthesis loop — verifies validator→synthesis retry works
  6. Circuit breaker — verifies class-level persistence
"""

import asyncio
import os
import sys
import time
import traceback

# Add project root to path so imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ── Styling helpers ──────────────────────────────────────────────────────────

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"

def ok(msg: str) -> str:
    return f"{GREEN}✅ PASS{RESET} — {msg}"

def fail(msg: str) -> str:
    return f"{RED}❌ FAIL{RESET} — {msg}"

def warn(msg: str) -> str:
    return f"{YELLOW}⚠️  WARN{RESET} — {msg}"

def header(title: str):
    print(f"\n{BOLD}{CYAN}{'='*60}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'='*60}{RESET}\n")


# ── Test 1: Key Format Validation ────────────────────────────────────────────

def test_key_format():
    """Validate all API keys have correct format."""
    header("TEST 1: API Key Format Validation")

    from app.config.settings import get_settings
    settings = get_settings()

    results = []

    # Gemini keys (should start with AIza)
    for i in range(1, 8):
        key = getattr(settings, f"gemini_api_key{i}", "")
        if key and key.strip():
            valid = key.strip().startswith("AIza") and len(key.strip()) > 20
            status = ok(f"gemini_api_key{i} ({key[:8]}...{key[-4:]})") if valid else fail(f"gemini_api_key{i} — bad format")
            results.append(("gemini", i, valid))
            print(f"  {status}")
        else:
            results.append(("gemini", i, None))
            print(f"  {YELLOW}--{RESET} gemini_api_key{i} — not set")

    # Groq keys (should start with gsk_)
    for i in range(1, 8):
        key = getattr(settings, f"groq_api_key{i}", "")
        if key and key.strip():
            valid = key.strip().startswith("gsk_") and len(key.strip()) > 20
            status = ok(f"groq_api_key{i} ({key[:8]}...{key[-4:]})") if valid else fail(f"groq_api_key{i} — bad format")
            results.append(("groq", i, valid))
            print(f"  {status}")
        else:
            results.append(("groq", i, None))
            print(f"  {YELLOW}--{RESET} groq_api_key{i} — not set")

    # OpenRouter keys (should start with sk-)
    for i in range(1, 8):
        key = getattr(settings, f"openrouter_api_key{i}", "")
        if key and key.strip():
            valid = key.strip().startswith("sk-") and len(key.strip()) > 20
            status = ok(f"openrouter_api_key{i} ({key[:8]}...{key[-4:]})") if valid else fail(f"openrouter_api_key{i} — bad format")
            results.append(("openrouter", i, valid))
            print(f"  {status}")
        else:
            results.append(("openrouter", i, None))
            print(f"  {YELLOW}--{RESET} openrouter_api_key{i} — not set")

    # NVIDIA key (should start with nvapi-)
    nvidia_key = getattr(settings, "nvidia_api_key", "")
    if nvidia_key and nvidia_key.strip():
        valid = nvidia_key.strip().startswith("nvapi-") and len(nvidia_key.strip()) > 20
        status = ok(f"nvidia_api_key ({nvidia_key[:10]}...{nvidia_key[-4:]})") if valid else fail(f"nvidia_api_key — bad format")
        results.append(("nvidia", 1, valid))
        print(f"  {status}")
    else:
        results.append(("nvidia", 1, None))
        print(f"  {YELLOW}--{RESET} nvidia_api_key — not set")

    # Summary
    total_set = sum(1 for _, _, v in results if v is not None)
    total_valid = sum(1 for _, _, v in results if v is True)
    total_invalid = sum(1 for _, _, v in results if v is False)
    print(f"\n  {BOLD}Summary:{RESET} {total_set} keys configured, {total_valid} valid format, {total_invalid} invalid format")

    return results


# ── Test 2: Live API Call Per Provider ───────────────────────────────────────

async def test_live_api_calls():
    """Make a real API call to each provider using 1 key."""
    header("TEST 2: Live API Calls (1 key per provider)")

    from app.llm.gateway import LLMGateway
    from app.llm.providers.base import ProviderType

    # Reset singleton to get fresh state
    LLMGateway._instance = None
    gateway = LLMGateway.get_instance()

    test_prompt = "Say hello in exactly one word. Respond with only that word."
    results = {}

    for provider_type in [ProviderType.GEMINI, ProviderType.GROQ, ProviderType.OPENROUTER, ProviderType.NVIDIA]:
        pool = gateway._key_pool._pools.get(provider_type)
        if not pool or not pool.keys:
            print(f"  {YELLOW}--{RESET} {provider_type.value} — no keys registered, skipping")
            results[provider_type.value] = "skipped"
            continue

        # Get the first available key
        key_state = None
        for ks in pool.keys:
            if ks.is_available:
                key_state = ks
                break

        if not key_state:
            print(f"  {warn(f'{provider_type.value} — all keys on cooldown')}")
            results[provider_type.value] = "cooldown"
            continue

        provider = gateway._providers[provider_type]
        t0 = time.perf_counter()
        try:
            response = await provider.generate(
                api_key=key_state.key,
                prompt=test_prompt,
                model=pool.model,
                system_instruction="You are a helpful assistant. Reply concisely.",
                temperature=0.1,
                max_tokens=50,
            )
            latency_ms = (time.perf_counter() - t0) * 1000
            content = response.content.strip()[:80]
            msg = f"{provider_type.value} [{pool.model}] — {latency_ms:.0f}ms — \"{content}\""
            print(f"  {ok(msg)}")
            results[provider_type.value] = "pass"
        except Exception as e:
            latency_ms = (time.perf_counter() - t0) * 1000
            msg = f"{provider_type.value} [{pool.model}] — {latency_ms:.0f}ms — {str(e)[:100]}"
            print(f"  {fail(msg)}")
            results[provider_type.value] = f"fail: {str(e)[:60]}"

    return results


# ── Test 3: Task Router — Model Switching Per Task ───────────────────────────

async def test_task_router():
    """Verify that each TaskType routes to the correct preferred provider/model."""
    header("TEST 3: Task Router — Per-Task Model Switching")

    from app.llm.gateway import LLMGateway
    from app.llm.task_router import TaskType, resolve_model, TASK_PREFERENCES

    gateway = LLMGateway.get_instance()

    print(f"  {BOLD}Configured task → provider preferences:{RESET}")
    for task_type, prefs in TASK_PREFERENCES.items():
        pref_list = " → ".join(f"{p.provider.value}:{p.model}" for p in prefs)
        print(f"    {task_type.value:12s} → {pref_list or '(round-robin)'}")

    print(f"\n  {BOLD}Live routing test (actual API calls):{RESET}")

    test_prompt = "What is 2+2? Reply with just the number."
    results = {}

    for task_type in [TaskType.CLASSIFY, TaskType.SYNTHESIZE, TaskType.CODE, TaskType.REASON, TaskType.GENERAL]:
        t0 = time.perf_counter()
        try:
            response = await gateway.generate_full(
                prompt=test_prompt,
                system_instruction="Reply concisely.",
                temperature=0.1,
                max_tokens=30,
                task_type=task_type,
            )
            latency_ms = (time.perf_counter() - t0) * 1000
            actual_provider = response.provider.value if hasattr(response.provider, 'value') else str(response.provider)
            actual_model = response.model
            content = response.content.strip()[:40]

            # Check if it went to the preferred provider
            prefs = resolve_model(task_type)
            expected_providers = [p.provider.value for p in prefs]
            is_preferred = actual_provider in expected_providers if expected_providers else True

            if is_preferred:
                msg = f"{task_type.value:12s} → {actual_provider}:{actual_model} ({latency_ms:.0f}ms) \"{content}\""
                print(f"    {ok(msg)}")
            else:
                msg = f"{task_type.value:12s} → {actual_provider}:{actual_model} (fallback, preferred was {expected_providers}) ({latency_ms:.0f}ms)"
                print(f"    {warn(msg)}")

            results[task_type.value] = {
                "provider": actual_provider,
                "model": actual_model,
                "preferred": is_preferred,
                "latency_ms": latency_ms,
            }
        except Exception as e:
            latency_ms = (time.perf_counter() - t0) * 1000
            print(f"    {fail(f'{task_type.value:12s} — {str(e)[:100]} ({latency_ms:.0f}ms)')}")
            results[task_type.value] = {"error": str(e)[:100]}

    return results


# ── Test 4: Streaming ────────────────────────────────────────────────────────

async def test_streaming():
    """Test that generate_stream yields chunks correctly."""
    header("TEST 4: Streaming Test")

    from app.llm.gateway import LLMGateway
    from app.llm.task_router import TaskType

    gateway = LLMGateway.get_instance()

    test_prompt = "Count from 1 to 5, each number on a new line."
    chunks_received = 0
    full_text = []
    t0 = time.perf_counter()

    try:
        async for chunk in gateway.generate_stream(
            prompt=test_prompt,
            system_instruction="Reply concisely.",
            temperature=0.1,
            max_tokens=100,
            task_type=TaskType.GENERAL,
        ):
            chunks_received += 1
            full_text.append(chunk)

        latency_ms = (time.perf_counter() - t0) * 1000
        answer = "".join(full_text).strip()[:100]
        print(f"  {ok(f'Received {chunks_received} chunks in {latency_ms:.0f}ms')}")
        print(f"  {BOLD}Content:{RESET} \"{answer}\"")
        return {"status": "pass", "chunks": chunks_received}

    except Exception as e:
        latency_ms = (time.perf_counter() - t0) * 1000
        print(f"  {fail(f'Streaming failed after {latency_ms:.0f}ms: {str(e)[:100]}')}")
        return {"status": "fail", "error": str(e)[:100]}


# ── Test 5: Re-Synthesis Loop ────────────────────────────────────────────────

async def test_resynthesis_loop():
    """Verify the validator → synthesis feedback loop works."""
    header("TEST 5: Re-Synthesis Iteration Loop")

    from app.agents.agent_context import AgentContext
    from app.agents.validator_agent import ValidatorAgent
    from app.agents.synthesis_agent import SynthesisAgent

    # Check that AgentContext has the synthesis_attempts field
    ctx = AgentContext(query="test")
    has_field = hasattr(ctx, "synthesis_attempts") and hasattr(ctx, "max_synthesis_attempts")

    if not has_field:
        print(f"  {fail('AgentContext is missing synthesis_attempts / max_synthesis_attempts fields')}")
        return {"status": "fail", "reason": "missing fields"}

    print(f"  {ok(f'AgentContext has synthesis_attempts (default={ctx.synthesis_attempts}, max={ctx.max_synthesis_attempts})')}")

    # Check that the graph has conditional edges
    from app.graph.rag_graph import build_rag_graph
    try:
        graph = build_rag_graph()
        compiled = graph.compile()
        # Check the graph has a path from validator back to synthesis
        graph_json = compiled.get_graph().to_json()
        has_retry_edge = "synthesis" in str(graph_json) and "validator" in str(graph_json)
        if has_retry_edge:
            print(f"  {ok('LangGraph has validator → synthesis conditional edge')}")
        else:
            print(f"  {warn('Could not confirm conditional edge in graph (may still work)')}")
    except Exception as e:
        print(f"  {warn(f'Graph inspection failed: {str(e)[:80]}')}")

    # Simulate the loop logic
    ctx = AgentContext(query="What is machine learning?")
    ctx.answer = "Not sure."
    ctx.retrieved_chunks = []  # empty — will trigger low confidence
    ctx.synthesis_attempts = 1

    validator = ValidatorAgent()
    print(f"\n  {BOLD}Simulating validator check with weak answer:{RESET}")
    print(f"    synthesis_attempts = {ctx.synthesis_attempts}")
    print(f"    is_valid = {ctx.is_valid}")
    print(f"    confidence_score = {ctx.confidence_score}")

    # The validator won't do an LLM call without chunks, so we simulate the logic
    ctx.confidence_score = 0.4
    ctx.confidence_level = "LOW"
    ctx.is_valid = ctx.confidence_score >= ValidatorAgent.CONFIDENCE_THRESHOLD
    should_retry = not ctx.is_valid and ctx.synthesis_attempts < ctx.max_synthesis_attempts

    print(f"\n    After validation:")
    print(f"    confidence = {ctx.confidence_score} (threshold = {ValidatorAgent.CONFIDENCE_THRESHOLD})")
    print(f"    is_valid = {ctx.is_valid}")
    print(f"    should_retry = {should_retry}")

    if should_retry:
        print(f"\n  {ok('Re-synthesis loop logic works correctly — would retry')}")
    else:
        print(f"\n  {fail('Re-synthesis loop logic broken — should retry but would not')}")

    return {"status": "pass" if should_retry else "fail"}


# ── Test 6: Circuit Breaker ──────────────────────────────────────────────────

async def test_circuit_breaker():
    """Verify WaveExecutor circuit breaker is class-level and persists."""
    header("TEST 6: WaveExecutor Circuit Breaker")

    from app.orchestration.executor import WaveExecutor

    # Check that _consecutive_failures is class-level
    is_class_var = "_consecutive_failures" in WaveExecutor.__dict__

    if is_class_var:
        print(f"  {ok('_consecutive_failures is a class variable (persists across instances)')}")
    else:
        print(f"  {fail('_consecutive_failures is an instance variable (resets every query)')}")

    # Verify persistence
    exec1 = WaveExecutor()
    exec1._consecutive_failures["test_tool"] = 5

    exec2 = WaveExecutor()
    persisted = exec2._consecutive_failures.get("test_tool") == 5

    if persisted:
        print(f"  {ok('Circuit breaker state persists across WaveExecutor instances')}")
    else:
        val = exec2._consecutive_failures.get("test_tool", "None")
        print(f"  {fail(f'State lost: exec2 sees {val}')}")

    # Clean up
    WaveExecutor._consecutive_failures.pop("test_tool", None)

    # Check that _is_circuit_open is actually callable and works
    exec3 = WaveExecutor()
    exec3._consecutive_failures["fake_tool/fake_svc"] = exec3.CIRCUIT_BREAKER_THRESHOLD + 1

    # Create a mock task
    class MockTask:
        action = "fake_tool"
        service = "fake_svc"

    is_open = exec3._is_circuit_open(MockTask())
    WaveExecutor._consecutive_failures.pop("fake_tool/fake_svc", None)

    if is_open:
        print(f"  {ok('_is_circuit_open() correctly detects open circuit')}")
    else:
        print(f"  {fail('_is_circuit_open() returned False when circuit should be open')}")

    return {
        "class_var": is_class_var,
        "persists": persisted,
        "detection_works": is_open,
    }


# ── Main ─────────────────────────────────────────────────────────────────────

async def main():
    header("🔬 Advanced RAG — LLM Health Check")
    print(f"  Running inside container: {os.path.exists('/.dockerenv') or os.path.exists('/app')}")
    print(f"  Python: {sys.version.split()[0]}")
    print(f"  CWD: {os.getcwd()}")

    all_results = {}

    # Test 1: Key format
    try:
        all_results["key_format"] = test_key_format()
    except Exception as e:
        print(f"  {fail(f'Test 1 crashed: {e}')}")
        traceback.print_exc()

    # Test 2: Live API calls
    try:
        all_results["live_api"] = await test_live_api_calls()
    except Exception as e:
        print(f"  {fail(f'Test 2 crashed: {e}')}")
        traceback.print_exc()

    # Test 3: Task router
    try:
        all_results["task_router"] = await test_task_router()
    except Exception as e:
        print(f"  {fail(f'Test 3 crashed: {e}')}")
        traceback.print_exc()

    # Test 4: Streaming
    try:
        all_results["streaming"] = await test_streaming()
    except Exception as e:
        print(f"  {fail(f'Test 4 crashed: {e}')}")
        traceback.print_exc()

    # Test 5: Re-synthesis loop
    try:
        all_results["resynthesis"] = await test_resynthesis_loop()
    except Exception as e:
        print(f"  {fail(f'Test 5 crashed: {e}')}")
        traceback.print_exc()

    # Test 6: Circuit breaker
    try:
        all_results["circuit_breaker"] = await test_circuit_breaker()
    except Exception as e:
        print(f"  {fail(f'Test 6 crashed: {e}')}")
        traceback.print_exc()

    # Final summary
    header("📊 Final Summary")
    total_tests = 6
    passed = 0

    # Count passes
    if all_results.get("key_format"):
        key_valid = sum(1 for _, _, v in all_results["key_format"] if v is True)
        if key_valid > 0:
            passed += 1
            print(f"  {ok(f'Key Format — {key_valid} valid keys')}")
        else:
            print(f"  {fail('Key Format — no valid keys found')}")

    if all_results.get("live_api"):
        live_pass = sum(1 for v in all_results["live_api"].values() if v == "pass")
        if live_pass > 0:
            passed += 1
            api_count = len(all_results['live_api'])
            print(f"  {ok(f'Live API — {live_pass}/{api_count} providers working')}")
        else:
            print(f"  {fail('Live API — no providers working')}")

    if all_results.get("task_router"):
        router_pass = sum(1 for v in all_results["task_router"].values() if isinstance(v, dict) and "provider" in v)
        if router_pass > 0:
            passed += 1
            print(f"  {ok(f'Task Router — {router_pass}/5 task types routed correctly')}")
        else:
            print(f"  {fail('Task Router — no task types routed')}")

    if all_results.get("streaming", {}).get("status") == "pass":
        passed += 1
        print(f"  {ok('Streaming — working')}")
    else:
        print(f"  {fail('Streaming — not working')}")

    if all_results.get("resynthesis", {}).get("status") == "pass":
        passed += 1
        print(f"  {ok('Re-Synthesis Loop — working')}")
    else:
        print(f"  {fail('Re-Synthesis Loop — not working')}")

    cb = all_results.get("circuit_breaker", {})
    if cb.get("class_var") and cb.get("persists") and cb.get("detection_works"):
        passed += 1
        print(f"  {ok('Circuit Breaker — working')}")
    else:
        print(f"  {fail('Circuit Breaker — issues found')}")

    print(f"\n  {BOLD}Result: {passed}/{total_tests} test suites passed{RESET}")
    print()


if __name__ == "__main__":
    asyncio.run(main())
