"""Registered tool for Phase 4 / Task 5: Bounded Cross-Application Workflow Execution."""

import json

from jarvis.tools.registry import get_policy_engine, register
from jarvis.workflow import CrossAppWorkflow, MAX_WORKFLOW_STEPS, WorkflowStep


def _schema(name, description, parameters):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': parameters,
        },
    }


@register(_schema(
    'run_cross_app_workflow',
    (
        "Use when running a bounded multi-step workflow across browser, desktop apps, and files. "
        "Don't use when only a single-step action is needed. "
        'EN: "research asyncio, draft in Notepad, and save report" ID: "jalankan alur kerja lintas aplikasi"'
    ),
    {
        'type': 'object',
        'properties': {
            'objective': {'type': 'string', 'description': 'User workflow objective.'},
            'steps': {
                'type': 'array',
                'description': f'Ordered tool steps (max {MAX_WORKFLOW_STEPS}).',
                'items': {
                    'type': 'object',
                    'properties': {
                        'name': {'type': 'string'},
                        'tool': {'type': 'string'},
                        'args': {'type': 'object'},
                        'verify_contains': {'type': 'string'},
                    },
                    'required': ['name', 'tool'],
                },
            },
            'cleanup_browser': {'type': 'boolean', 'description': 'Close started browser session on finish (default true).'},
        },
        'required': ['objective', 'steps'],
    },
))
def run_cross_app_workflow(objective, steps, cleanup_browser=True):
    if not isinstance(steps, list) or not steps:
        return 'FAILED: steps must be a non-empty list of workflow steps.'
    if len(steps) > MAX_WORKFLOW_STEPS:
        return f'FAILED: Workflow exceeds maximum of {MAX_WORKFLOW_STEPS} steps.'

    parsed_steps = []
    for item in steps:
        if not isinstance(item, dict) or not item.get('tool'):
            return 'FAILED: Each workflow step must be an object with "name" and "tool".'
        if item.get('tool') == 'run_cross_app_workflow':
            return 'FAILED: Nested run_cross_app_workflow calls are not allowed.'
        parsed_steps.append(WorkflowStep(
            name=str(item.get('name') or item['tool']),
            tool=str(item['tool']),
            args=item.get('args') if isinstance(item.get('args'), dict) else {},
            verify_contains=str(item.get('verify_contains') or ''),
        ))

    ctx = getattr(get_policy_engine(), '_ctx', None)
    conv_id = getattr(ctx, 'conversation_id', None) or 'default'
    cancel_ev = getattr(ctx, 'cancel_event', None)

    wf = CrossAppWorkflow(
        objective=objective,
        steps=parsed_steps,
        conversation_id=conv_id,
        cancel_event=cancel_ev,
        cleanup_browser=bool(cleanup_browser),
    )
    res = wf.run()
    payload = json.dumps(res, ensure_ascii=False)
    if res.get('status') != 'completed' or not res.get('verified'):
        return f"FAILED: Cross-app workflow {res.get('status')}: {payload}"
    return payload
