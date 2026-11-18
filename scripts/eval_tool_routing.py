"""Live routing eval: every configured provider, fallback off and on.

Not part of unittest. Runs the labeled cases from tests/test_tool_routing.py
through the real provider, with fake tool execution, and prints accuracy plus
each failing case. Usage: python scripts/eval_tool_routing.py
"""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis import agent_controller as controller_module
from jarvis.agent import JarvisAgent
from jarvis.agent_controller import AgentController
from jarvis.config import load_config
from jarvis.llm.manager import PROVIDER_REGISTRY
from tests.test_tool_routing import CASES, calls_match


class FakeExecutor:
    def __init__(self):
        self.calls = []

    def __call__(self, name, args):
        self.calls.append((name, dict(args) if isinstance(args, dict) else args))
        return f'{name} ok'


def providers(config):
    """Yield (provider_id, model, base_url) for each configured provider."""
    configured = (config.get('provider') or '').strip().lower()
    models = config.get('provider_models') or {}
    for provider_id in PROVIDER_REGISTRY:
        model = models.get(provider_id) or (
            config.get('model') if provider_id == configured else '')
        agent = JarvisAgent(provider=provider_id, model=model,
                            base_url=config.get('base_url') if provider_id == configured else '')
        if model and agent.configured:
            yield provider_id, model, agent.base_url
        else:
            print(f'skip {provider_id}: no key or model configured')
        agent.close()


def run_case(agent, labeled_case):
    executor = FakeExecutor()
    agent.conversation_history = [dict(m) for m in labeled_case['history']]
    try:
        with mock.patch.object(
                controller_module, 'execute_tool', executor):
            reply = AgentController(agent).run(
                labeled_case['task'], max_iterations=8)
        return executor.calls, reply
    except Exception as exc:
        return executor.calls, f'ERROR: {exc}'


def evaluate(provider_id, model, base_url, fallback):
    agent = JarvisAgent(provider=provider_id, model=model,
                        base_url=base_url, tool_router_fallback=fallback)
    passed = 0
    failures = []
    cases = [c for c in CASES if fallback or not c.get('fallback_only')]
    for labeled_case in cases:
        calls, reply = run_case(agent, labeled_case)
        if calls_match(calls, labeled_case['expect']):
            passed += 1
        else:
            failures.append((labeled_case, calls, reply))
    agent.close()
    total = len(cases)
    print(f'\n{provider_id} | {model} | fallback={"on" if fallback else "off"}')
    print(f'accuracy: {passed}/{total} ({100 * passed / total:.1f}%)')
    for labeled_case, calls, reply in failures:
        print(f"  FAIL {labeled_case['id']} [{labeled_case['lang']}] {labeled_case['task']!r}")
        print(f'       expected: {labeled_case["expect"]}')
        print(f'       actual:   {calls}')
        print(f'       reply:    {reply}')
    return passed, total


def main():
    config = load_config()
    targets = list(providers(config))
    if not targets:
        print('No configured provider with a key and model; live eval skipped.')
        return 0
    total_passed = total_cases = 0
    for provider_id, model, base_url in targets:
        for fallback in (False, True):
            passed, total = evaluate(provider_id, model, base_url, fallback)
            total_passed += passed
            total_cases += total
    print(f'\noverall: {total_passed}/{total_cases}')
    return 0 if total_passed == total_cases else 1


if __name__ == '__main__':
    sys.exit(main())
