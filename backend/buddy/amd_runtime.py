"""Read-only readiness checks for the Dual GPU Studio gateway.

Buddy borrows operator-loaded models. It does not deploy, evict or unload them.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

import httpx

from buddy.config import LlmConfig, get_properties


def validate_deployment(cfg: LlmConfig, status: dict[str, Any]) -> dict[str, Any]:
    if status.get('state') != 'ready' or status.get('transitioning'):
        raise ValueError('Dual GPU Studio is not ready; load a Two models deployment first.')
    if status.get('mode') != 'parallel_models':
        raise ValueError('AMD profile requires Two models (parallel_models), one model per GPU; a split model is not isolated.')
    servers = status.get('servers') or []
    result = {}
    devices = set()
    for tier, lane, context in (
        ('live', cfg.amd_fast_lane, cfg.num_ctx_fast),
        ('background', cfg.amd_background_lane, cfg.num_ctx),
    ):
        matches = [s for s in servers if s.get('target') == lane]
        if len(matches) != 1:
            raise ValueError(f'{tier} lane {lane!r} is not loaded. Check lane keys in /api/bootstrap.')
        server = matches[0]
        if not server.get('alive') or server.get('lane_keys') != [lane]:
            raise ValueError(f'{tier} lane {lane!r} must be alive and dedicated to one GPU.')
        device = server.get('device')
        if not device or device in devices:
            raise ValueError('Two distinct GPU devices are required; inspect the GPU service lane mapping.')
        devices.add(device)
        if int(server.get('context_window') or 0) < context:
            raise ValueError(f'{tier} lane {lane!r} needs context_window >= {context}; reload it with that budget.')
        model = server.get('model')
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f'{tier} lane {lane!r} does not report a loaded model.')
        # Coding requests require budget -1 and a server with reasoning enabled.
        if str(server.get('reasoning_budget')) != '-1' or server.get('reasoning_mode') == 'off':
            raise ValueError(f'Reload lane {lane!r} in Coding-agent mode (reasoning auto, budget -1) for the gateway.')
        result[tier] = {
            'lane': lane, 'model': model, 'device': device,
            'contextWindow': server.get('context_window'),
        }
    return result


def probe_amd(cfg: LlmConfig, timeout: float = 3.0) -> dict[str, Any]:
    out: dict[str, Any] = {
        'runtime': cfg.runtime, 'baseUrl': cfg.base_url, 'fastBaseUrl': cfg.fast_base_url,
        'reachable': False, 'ready': False, 'models': [],
        'defaultModel': cfg.default_model, 'fastModel': cfg.fast_model,
        'defaultModelAvailable': False, 'fastModelAvailable': False, 'lanes': {}, 'error': None,
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(cfg.amd_gateway_url + '/api/status')
            response.raise_for_status()
            out['reachable'] = True
            out['lanes'] = validate_deployment(cfg, response.json())
            # Probe both actual gateway routes; a dashboard-only older version is not sufficient.
            for url, lane in ((cfg.fast_base_url, cfg.amd_fast_lane), (cfg.base_url, cfg.amd_background_lane)):
                response = client.get(url + '/models', headers={'Authorization': f'Bearer {cfg.api_key}'})
                response.raise_for_status()
                models = response.json().get('data')
                if not isinstance(models, list):
                    raise ValueError('GPU gateway /models response is not OpenAI-compatible.')
                if not any(isinstance(model, dict) and model.get('id') in (lane, f'dgpu:{lane}') for model in models):
                    raise ValueError(f'GPU gateway /models did not list the loaded lane {lane!r}.')
            out.update(ready=True, models=[cfg.fast_model, cfg.default_model],
                       defaultModelAvailable=True, fastModelAvailable=True)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as err:
        out['error'] = str(err)
    return out


def require_amd_ready(cfg: LlmConfig) -> None:
    if cfg.runtime != 'amd_dual_gpu':
        return
    result = probe_amd(cfg)
    if not result['ready']:
        raise RuntimeError('AMD dual-GPU preflight failed: ' + str(result['error']))


def check_amd_at_startup(cfg: LlmConfig) -> dict:
    """Local fix: by default Buddy starts even when the GPU gateway is down, so the
    admin console and the CPU-only Resume Scorer stay usable; model-dependent
    work fails with "interviewer unavailable" until the gateway is back, and the
    Health page shows it. BUDDY_REQUIRE_LLM_AT_STARTUP=true keeps the old strict
    behaviour (refuse to start)."""
    import logging
    import os

    if cfg.runtime != 'amd_dual_gpu':
        return {'ready': True, 'skipped': True}
    strict = os.environ.get('BUDDY_REQUIRE_LLM_AT_STARTUP', '').strip().lower() in ('1', 'true', 'yes', 'on')
    if strict:
        require_amd_ready(cfg)
        return {'ready': True}
    result = probe_amd(cfg)
    if not result['ready']:
        logging.getLogger('buddy.main').error(
            '[startup] AMD dual-GPU gateway not ready; starting without models (interviews and model checks are '
            'unavailable until it is up): %s', result.get('error'))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description='Check Buddy AMD configuration and both preloaded GPU lanes (read-only).')
    parser.add_argument('--config-only', action='store_true', help='Show resolved routing without network access')
    args = parser.parse_args()
    cfg = get_properties().llm
    if cfg.runtime != 'amd_dual_gpu':
        parser.error('Set BUDDY_LLM_RUNTIME=amd_dual_gpu or use ./run.sh --check-amd')
    if args.config_only:
        print(json.dumps({'runtime': cfg.runtime, 'liveUrl': cfg.fast_base_url, 'liveModel': cfg.fast_model,
                          'liveMinContext': cfg.num_ctx_fast, 'backgroundUrl': cfg.base_url,
                          'backgroundModel': cfg.default_model, 'backgroundMinContext': cfg.num_ctx}, indent=2))
        return 0
    result = probe_amd(cfg)
    print(json.dumps(result, indent=2))
    return 0 if result['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
