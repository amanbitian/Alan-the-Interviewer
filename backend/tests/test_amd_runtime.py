"""AMD integration contract tests. No real GPU, provider or remote mutation."""
import dataclasses
import json
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from buddy import amd_runtime, config
from buddy.services.buddy.brain import brain_llm_client as blc
from buddy.tech.config import TechConfig


def settings(**overrides):
    return config.LlmConfig(**{
        'runtime': 'amd_dual_gpu', 'amd_gateway_url': 'http://gpu:8090',
        'amd_fast_lane': 'small', 'amd_background_lane': 'large',
        'num_ctx_fast': 8192, 'num_ctx': 16384, 'warm_up': False,
        **overrides,
    })


def deployment():
    return {'state': 'ready', 'mode': 'parallel_models', 'servers': [
        {'target': lane, 'lane_keys': [lane], 'alive': True, 'device': f'ROCm{i}',
         'context_window': 32768, 'reasoning_budget': -1, 'reasoning_mode': 'auto', 'model': f'model-{lane}'}
        for i, lane in enumerate(('small', 'large'))
    ]}


@pytest.fixture
def client(monkeypatch):
    cfg = settings()
    props = dataclasses.replace(config.get_properties(), llm=cfg)
    monkeypatch.setattr(blc, 'get_properties', lambda: props)
    c = blc.BrainLlmClient()
    c.llm_call_log = SimpleNamespace(record=lambda data: None)
    yield c
    c._http.close()


def invoke(client, call_type, model='claude-old-prompt-model'):
    return client.call(blc.BrainCallArgs(model=model, system='SYS', user='test', maxTokens=140,
        sessionId='s', callType=call_type, expectJson=True,
        jsonSchema={'type': 'object', 'properties': {'ok': {'type': 'boolean'}}}))


def test_profile_overrides_stale_ollama_and_disables_cloud_fallback():
    cfg = settings(base_url='http://old:11434/v1', default_model='gpt-old', fallback_enabled=True)
    assert cfg.base_url == 'http://gpu:8090/v1/large/scorer'
    assert cfg.fast_base_url == 'http://gpu:8090/v1/small/interviewer'
    assert (cfg.default_model, cfg.fast_model) == ('dgpu:large', 'dgpu:small')
    assert cfg.fallback_enabled is False


@pytest.mark.parametrize('overrides', [
    {'runtime': 'typo'}, {'amd_gateway_url': 'file:///tmp/server'},
    {'amd_gateway_url': 'http://gpu:8090/v1'}, {'amd_gateway_url': 'http://key@gpu:8090'},
    {'amd_fast_lane': '../large'}, {'amd_fast_lane': 'large'},
])
def test_invalid_profile_fails_early(overrides):
    with pytest.raises(ValueError):
        settings(**overrides)


def test_default_runtime_preserves_explicit_model_and_url():
    cfg = settings(runtime='default', base_url='http://old/v1', default_model='old-model')
    assert cfg.base_url == 'http://old/v1' and cfg.default_model == 'old-model'


def test_both_tiers_use_gateway_and_preserve_json_contract(client):
    requests = []
    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok":true}'}}],
                                       'usage': {'prompt_tokens': 10, 'completion_tokens': 4}})
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(respond))
    for kind in ('m4_tech', 'tech_hint', 'm1_tech', 'm5_tech', 'tech_observer'):
        result = invoke(client, kind)
        assert json.loads(result.text) == {'ok': True}
        assert result.usage.inputTokens == 10
    assert len(requests) == 5  # no Ollama probe, no hosted-provider attempts
    for request, lane in zip(requests, ('small', 'small', 'large', 'large', 'large')):
        body = json.loads(request.content)
        assert f'/v1/{lane}/' in str(request.url)
        assert body['model'] == f'dgpu:{lane}'
        assert body['response_format']['type'] == 'json_schema'
        assert body['max_tokens'] == 140 and body['stream'] is False
        assert request.headers['X-DGPU-No-History'] == 'true'
        assert request.headers['X-DGPU-Capture-Content'] == 'false'
    # Thinking is switched off for every call outside BUDDY_LLM_THINK_CALL_TYPES
    # m1_tech can reason; m5_tech uses its output budget for evidence-backed JSON.
    bodies = [json.loads(r.content) for r in requests]
    for body, thinks in zip(bodies, (False, False, True, False, False)):
        if thinks:
            assert 'reasoning_effort' not in body and 'chat_template_kwargs' not in body
        else:
            assert body['reasoning_effort'] == 'none'
            assert body['chat_template_kwargs'] == {'enable_thinking': False}


def test_thinking_opt_out_can_be_switched_off(monkeypatch):
    cfg = settings(amd_suppress_thinking=False)
    props = dataclasses.replace(config.get_properties(), llm=cfg)
    monkeypatch.setattr(blc, 'get_properties', lambda: props)
    c = blc.BrainLlmClient()
    c.llm_call_log = SimpleNamespace(record=lambda data: None)
    seen = []
    c._http.close()
    c._http = httpx.Client(transport=httpx.MockTransport(lambda r: (seen.append(json.loads(r.content)), httpx.Response(
        200, json={'choices': [{'message': {'content': '{}'}}]}))[1]))
    invoke(c, 'm4_domain')
    assert 'reasoning_effort' not in seen[0] and 'chat_template_kwargs' not in seen[0]
    c._http.close()


def test_background_is_not_blocked_by_live_lane(client):
    entered = threading.Event()
    release = threading.Event()
    def respond(request):
        if '/small/' in str(request.url):
            entered.set()
            assert release.wait(3)
        return httpx.Response(200, json={'choices': [{'message': {'content': '{}'}}]})
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(respond))
    with ThreadPoolExecutor(max_workers=2) as pool:
        live = pool.submit(invoke, client, 'm4_tech')
        try:
            assert entered.wait(2)
            assert pool.submit(invoke, client, 'm5_tech').result(timeout=2).text == '{}'
        finally:
            release.set()
        live.result(timeout=2)


def test_background_reports_pass_waiting_optional_observations(client, monkeypatch):
    import time

    order = []
    entered = threading.Event()
    release = threading.Event()
    original = client._call_acquired
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(
        200, json={"choices": [{"message": {"content": "{}"}}]},
    )))

    def trace(args, *rest, **kwargs):
        order.append(args.callType)
        if args.callType == "m1_domain":
            entered.set()
            assert release.wait(3)
        return original(args, *rest, **kwargs)

    monkeypatch.setattr(client, "_call_acquired", trace)
    with ThreadPoolExecutor(max_workers=3) as pool:
        plan = pool.submit(invoke, client, "m1_domain")
        assert entered.wait(2)
        observer = pool.submit(invoke, client, "tech_observer")
        report = pool.submit(invoke, client, "m5_tech")
        try:
            deadline = time.monotonic() + 2
            while len(client._amd_background_waiters) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(client._amd_background_waiters) == 2
        finally:
            release.set()
        for future in (plan, observer, report):
            assert future.result(timeout=2).text == "{}"
    assert order == ["m1_domain", "m5_tech", "tech_observer"]


def test_failed_background_circuit_does_not_block_live(client, monkeypatch):
    # Open just the background lane without spending retry backoffs.
    client._breakers['local:background'].opened_at = __import__('time').time() * 1000
    assert client.is_circuit_open('local')
    assert not client.is_circuit_open('local:live')
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        200, json={'choices': [{'message': {'content': '{}'}}]})))
    assert invoke(client, 'm4_tech').text == '{}'
    with pytest.raises(blc.BrainUnavailableError):
        invoke(client, 'm5_tech')


def test_preflight_validates_both_devices_and_context():
    assert set(amd_runtime.validate_deployment(settings(), deployment())) == {'live', 'background'}


@pytest.mark.parametrize('problem', [
    'not_ready', 'split', 'same_device', 'missing_lane', 'context', 'capped',
    'missing_budget', 'reasoning_off', 'no_model', 'dead',
])
def test_preflight_rejects_non_isolated_or_unready_deployment(problem):
    status = deployment()
    if problem == 'not_ready': status['state'] = 'switching'
    if problem == 'split': status['mode'] = 'single_large_model'
    if problem == 'same_device': status['servers'][1]['device'] = 'ROCm0'
    if problem == 'missing_lane': status['servers'].pop()
    if problem == 'context': status['servers'][0]['context_window'] = 4096
    if problem == 'capped': status['servers'][0]['reasoning_budget'] = 1024
    if problem == 'missing_budget': status['servers'][0].pop('reasoning_budget')
    if problem == 'reasoning_off': status['servers'][0]['reasoning_mode'] = 'off'
    if problem == 'no_model': status['servers'][0]['model'] = ''
    if problem == 'dead': status['servers'][0]['alive'] = False
    with pytest.raises(ValueError):
        amd_runtime.validate_deployment(settings(), status)


@pytest.mark.parametrize('models', [[], [{'id': 'small'}, {'id': 'large'}]])
def test_health_checks_actual_gateway_paths_read_only(monkeypatch, models):
    requests = []
    def respond(request):
        requests.append(request)
        return httpx.Response(200, json=deployment() if request.url.path == '/api/status' else {'data': models})
    real_client = httpx.Client
    monkeypatch.setattr(amd_runtime.httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(respond)))
    result = amd_runtime.probe_amd(settings())
    if not models:
        assert not result['ready'] and "did not list the loaded lane 'small'" in result['error']
        return
    assert result['ready'] and result['defaultModelAvailable'] and result['fastModelAvailable']
    assert [r.url.path for r in requests] == ['/api/status', '/v1/small/interviewer/models', '/v1/large/scorer/models']
    assert all(r.method == 'GET' for r in requests)


def test_unreachable_gateway_is_not_ready(monkeypatch):
    def fail(request):
        raise httpx.ConnectError('offline')
    real_client = httpx.Client
    monkeypatch.setattr(amd_runtime.httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(fail)))
    assert amd_runtime.probe_amd(settings())['ready'] is False
    with pytest.raises(RuntimeError, match='offline'):
        amd_runtime.require_amd_ready(settings())


def test_amd_uses_docker_without_changing_default_runtime(monkeypatch):
    monkeypatch.setenv('BUDDY_TECH_SANDBOX', 'local')
    monkeypatch.delenv('BUDDY_AMD_SANDBOX', raising=False)
    monkeypatch.setenv('BUDDY_LLM_RUNTIME', 'amd_dual_gpu')
    assert TechConfig().sandbox == 'docker'
    monkeypatch.setenv('BUDDY_LLM_RUNTIME', 'default')
    assert TechConfig().sandbox == 'local'


def test_launcher_help_and_unknown_option():
    bash = shutil.which('bash')
    if not bash:
        pytest.skip('Bash is required for run.sh')
    root = Path(__file__).resolve().parents[2]
    help_result = subprocess.run([bash, 'run.sh', '--help'], cwd=root, capture_output=True, text=True)
    assert help_result.returncode == 0 and '--amd-dual-gpu' in help_result.stdout
    invalid = subprocess.run([bash, 'run.sh', '--typo'], cwd=root, capture_output=True, text=True)
    assert invalid.returncode == 2
