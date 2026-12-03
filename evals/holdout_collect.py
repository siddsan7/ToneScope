"""Collector for the level holdout. Default mode only verifies the frozen packet and spends nothing.

Modes, run in order on one frozen packet (`holdout_freeze.py`):
  --offline-baselines            unchanged and rules arms, no provider
  --prepare-consent              write a consent from the public endpoint list; no model call
  --run-consented-experiment     one setup slot, then the 225 scored model requests

The paid mode needs the explicit flag, a consent within the user-approved limit, a reviewed preflight
record and the Gateway key in a private file. Every request runs through the production collector
(`live-collector.ts`). After each request, every generation is looked up on AI Gateway and must
report `is_byok: true`, meaning it was billed to the team's stored OpenAI key, not Gateway credits.
Any failure halts collection; scheduled slots are never retried or substituted.
The reviewed v1 collector (`live_collect.py`) is reused, not changed.
"""
import argparse
import datetime
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from holdout_freeze import verify_manifest
from holdout_gates import check as gate_check
from holdout_protocol import ROUTE, route_errors, validate
from level_eval import subset_statistics, summarize
from level_tasks import ROOT, canonical_hash, strict_json
from live_collect import (accounting, adapter_identity, evidence_from_result, request_digest, retained_envelope,
                          retained_output_diagnostic, retained_stall_diagnostic, safe_environment, snapshot,
                          validate_envelope)
from live_evidence import execution_stop_reason, grade, inside, read_json, result_binding_errors, write_json
from oracles import sha256
from provenance import source_identity

CONSENT_FIELDS = {'schema_version', 'consent', 'experiment_id', 'budget_id', 'protocol_sha256', 'task_sha256',
                  'schedule_sha256', 'metadata_sha256', 'currency', 'budget_usd', 'verified_model', 'provider_slug',
                  'verified_at', 'input_usd_per_million', 'output_usd_per_million', 'pricing_source', 'max_requests',
                  'max_generations', 'approved_data_classes', 'limits', 'admissions_sha256'}
DATA_CLASSES = ['request_text', 'scalar_measurements', 'authorized_controls', 'identity_metadata']
GENERATION_URL = 'https://ai-gateway.vercel.sh/v1/generation?id='
LEVEL_ARMS = {'unchanged': 'no-assistant', 'rules': 'rules', 'model': 'tool-grounded'}
# Gateway charges this per BYOK request when fallback to Vercel keys is off (AI Gateway pricing, read 2026-12-02).
BYOK_FEE_USD_PER_REQUEST = 0.0002
# Named checks a preflight must record as passed. Fallback-off is what makes an unidentifiable generation safe.
PREFLIGHT_CHECKS = {'independent_review', 'offline_tests', 'gateway_fallback_disabled', 'gateway_credit_balance_positive'}
FAILURE_GRADE = {'task_success': False, 'decision_success': False, 'audio_success': False, 'critical': True}


def worst_case_usd(consent, requests):
    """Token cost at the consented ceilings for every request, plus Gateway's BYOK fee for every generation."""
    per_request = (consent['limits']['input_tokens'] * consent['input_usd_per_million']
                   + consent['limits']['output_tokens'] * consent['output_usd_per_million']) / 1e6
    return per_request * requests + BYOK_FEE_USD_PER_REQUEST * consent['max_generations']


def consent_errors(consent, manifest, protocol, approved_limit_usd, now=None):
    """Every reason this consent cannot authorize the frozen holdout run; empty when it can."""
    if set(consent) != CONSENT_FIELDS:
        return ['strict_consent_schema']
    errors = []
    plan = protocol['schedule']
    if consent['schema_version'] != 1 or consent['consent'] is not True or consent['currency'] != 'USD':
        errors.append('concrete_consent_required')
    if consent['approved_data_classes'] != DATA_CLASSES:
        errors.append('approved_data_classes')
    if consent['limits'] != protocol['limits']:
        errors.append('consent_limit_drift')
    if consent['max_requests'] != plan['maximum_requests'] or consent['max_generations'] != plan['maximum_generations']:
        errors.append('full_frozen_schedule_ceiling_required')
    errors += route_errors(consent['verified_model'], consent['provider_slug'])
    if consent['pricing_source'] != ROUTE['pricing_source']:
        errors.append('authoritative_price_source_required')
    numbers = ('budget_usd', 'input_usd_per_million', 'output_usd_per_million')
    if any(type(consent[k]) not in (int, float) or not math.isfinite(consent[k]) or consent[k] < 0 for k in numbers):
        return errors + ['finite_budget_rates_required']
    if not 0 < consent['budget_usd'] <= approved_limit_usd:
        errors.append('budget_outside_user_approval')
    if worst_case_usd(consent, plan['maximum_requests']) > consent['budget_usd'] + 1e-12:
        errors.append('full_schedule_currency_unfunded')
    try:
        verified = datetime.datetime.fromisoformat(consent['verified_at'].replace('Z', '+00:00'))
        age = ((now or datetime.datetime.now(datetime.timezone.utc)) - verified).total_seconds()
        if not 0 <= age <= 86400:
            errors.append('stale_price_consent')
    except (AttributeError, TypeError, ValueError):
        errors.append('stale_price_consent')
    expected = {'protocol_sha256': manifest['identities']['protocol_sha256'],
                'task_sha256': manifest['holdout']['corpus_sha256'],
                'schedule_sha256': canonical_hash(manifest['schedule']),
                'admissions_sha256': manifest['admissions_sha256']}
    if any(consent[k] != v for k, v in expected.items()):
        errors.append('consent_manifest_binding')
    return errors


def generation_ids(envelope):
    """Gateway ids of the dispatched generations, and how many generations have none.

    The adapter records an id as soon as Gateway answers, before checking the reply. A reply with no
    tool call is rejected by the SDK with an error that carries no id, and a call can fail before any
    answer. Those count as unverified; with fallback to Vercel keys off they cannot bill Gateway credits.
    """
    events = envelope['trace']['events']
    started = sum(e['category'] == 'generation_start' for e in events)
    ids = [e['provider_response_id'] for e in events if e['category'] == 'generation_end' and e.get('provider_response_id')]
    if len(ids) > started:
        raise ValueError('generation_unverifiable')
    return ids, started - len(ids)


def generation_billing(generation_id, key, opener=urllib.request.urlopen, sleep=time.sleep, attempts=15):
    """Gateway's record of one generation. It appears a few seconds after completion, so absence is polled."""
    url = GENERATION_URL + urllib.parse.quote(generation_id, safe='')
    for _ in range(attempts):
        request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + key, 'User-Agent': 'tonescope-holdout-collector'})
        try:
            with opener(request, timeout=20) as response:
                body = json.loads(response.read(1048576).decode('utf-8'))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                sleep(2)
                continue
            raise ValueError('generation_lookup_failed') from None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ValueError):
            raise ValueError('generation_lookup_failed') from None
        data = body.get('data', body) if isinstance(body, dict) else None
        if not isinstance(data, dict) or type(data.get('is_byok')) is not bool:
            raise ValueError('generation_billing_unreadable')
        costs = {k: data.get(k) for k in ('total_cost', 'upstream_inference_cost')}
        return {'generation_id': generation_id, 'is_byok': data['is_byok'],
                **{k: v if type(v) in (int, float) and math.isfinite(v) else None for k, v in costs.items()}}
    raise ValueError('generation_lookup_unavailable')


def byok_billing(envelope, key, lookup=generation_billing):
    """Look up every identified generation; any Gateway-credit billing halts.

    A completed answer (ready, noop or abstain) must identify every generation. Unidentified generations
    are accepted only on a failed, timed-out or canceled request, which the v1 rules score and continue.
    """
    ids, unverified = generation_ids(envelope)
    if unverified and envelope['status'] in ('ready', 'noop', 'abstain'):
        raise ValueError('generation_unverifiable')
    billing = [lookup(i, key) for i in ids]
    if any(not b['is_byok'] for b in billing):
        raise ValueError('gateway_credit_fallback_detected')
    return {'generations': billing, 'unverified_generations': unverified}


def check_preflight(root, manifest, path):
    gate = read_json(path)
    if (gate.get('stage') != 'holdout-preflight' or gate.get('status') != 'passed'
            or gate.get('manifest_sha256') != manifest['manifest_sha256'] or not gate.get('independent_review_sha256')):
        raise ValueError('reviewed_holdout_preflight_required')
    checks = gate.get('checks') or []
    if any(c.get('status') != 'passed' for c in checks) or not PREFLIGHT_CHECKS <= {c.get('name') for c in checks}:
        raise ValueError('holdout_preflight_checks_incomplete')
    if gate.get('baseline_seal_sha256') != baseline_seal(read_json(root / 'records.json')):
        raise ValueError('sealed_baselines_changed_or_missing')
    for artifact in gate.get('artifacts', []):
        if sha256(inside(root, artifact['path'])) != artifact['sha256']:
            raise ValueError('preflight_evidence_tamper')


def baseline_seal(records):
    """Digest of the paired unchanged and rules outcomes; bound into the preflight before any paid call."""
    rows = [r for r in records if r['arm'] != 'model']
    if not rows or any(r['status'] != 'completed' for r in rows):
        return None
    return canonical_hash([{k: r.get(k) for k in ('attempt_id', 'status', 'response_status', 'grade')}
                           | {'candidate_sha256': (r.get('evidence') or {}).get('candidate_sha256')} for r in rows])


def check_identities(manifest, args):
    identities = manifest['identities']
    if (sha256(args.cli) != identities['binary_sha256'] or source_identity(ROOT) != identities['source_snapshot_sha256']
            or adapter_identity(args.runtime) != identities['adapter_prompt_sha256']
            or sha256(args.runtime / 'package-lock.json') != identities['lockfile_sha256']):
        raise ValueError('current_code_runtime_or_binary_drift')
    if identities['compiled'].get('source_identity_sha256') != identities['source_snapshot_sha256']:
        raise ValueError('compiled_source_identity_stale_rebuild_and_refreeze')


def read_key(path):
    key = Path(path).read_text(encoding='utf-8').strip()
    if not key or any(c.isspace() for c in key) or len(key) > 4096:
        raise ValueError('gateway_key_file_unreadable')
    return key


def node_json(args, script_args, env, stdin=None, timeout=75):
    node = shutil.which(args.node)
    if not node:
        raise ValueError('node_required')
    return subprocess.run([node, '--experimental-strip-types', *map(str, script_args)], input=stdin, text=True,
                          capture_output=True, timeout=timeout, env=env)


def prepare_consent(root, manifest, protocol, args):
    """Write a consent for the frozen packet from the public endpoint list. Makes no model call."""
    if not args.model or args.budget_usd is None or not args.consent:
        raise ValueError('model_budget_and_consent_path_required')
    if route_errors(args.model, ROUTE['provider_slug']):
        raise ValueError('model_outside_openai_route')
    child = node_json(args, [ROOT / 'evals/holdout_endpoint.ts', args.model, ROUTE['provider_slug']], safe_environment(), timeout=30)
    if child.returncode or len(child.stdout) > 65536:
        raise ValueError('endpoint_metadata_unavailable')
    endpoint = strict_json(child.stdout)
    stamp = endpoint['verified_at'][:19].replace('-', '').replace(':', '').replace('T', '_')
    consent = {'schema_version': 1, 'consent': True, 'experiment_id': 'holdout_v1_' + stamp, 'budget_id': 'holdout_v1_budget_' + stamp,
               'protocol_sha256': manifest['identities']['protocol_sha256'], 'task_sha256': manifest['holdout']['corpus_sha256'],
               'schedule_sha256': canonical_hash(manifest['schedule']), 'admissions_sha256': manifest['admissions_sha256'],
               'metadata_sha256': endpoint['metadata_sha256'], 'currency': 'USD', 'budget_usd': args.budget_usd,
               'verified_model': endpoint['verified_model'], 'provider_slug': endpoint['provider_slug'],
               'verified_at': endpoint['verified_at'], 'input_usd_per_million': endpoint['input_usd_per_million'],
               'output_usd_per_million': endpoint['output_usd_per_million'], 'pricing_source': ROUTE['pricing_source'],
               'limits': protocol['limits'], 'max_requests': protocol['schedule']['maximum_requests'],
               'max_generations': protocol['schedule']['maximum_generations'], 'approved_data_classes': DATA_CLASSES}
    errors = consent_errors(consent, manifest, protocol, args.approved_limit_usd)
    if errors:
        raise ValueError('consent_invalid: ' + ','.join(errors))
    write_json(args.consent, consent)
    return {'status': 'consent_written', 'model': consent['verified_model'], 'budget_usd': consent['budget_usd'],
            'worst_case_usd': worst_case_usd(consent, protocol['schedule']['maximum_requests']), 'actual_model_calls': 0}


def consented(root, manifest, protocol, args):
    if not args.run_consented_experiment or not args.consent or not args.preflight or not args.gateway_key_file:
        raise ValueError('explicit_opt_in_consent_preflight_and_key_file_required')
    consent = read_json(args.consent)
    errors = consent_errors(consent, manifest, protocol, args.approved_limit_usd)
    if errors:
        raise ValueError('consent_invalid: ' + ','.join(errors))
    check_preflight(root, manifest, args.preflight)
    check_identities(manifest, args)
    child = node_json(args, [args.runtime / 'agent/lib/live-collector.ts', '--preflight', '--consent-file', args.consent.resolve()],
                      safe_environment(), timeout=15)
    if child.returncode or len(child.stdout) > 65536:
        raise ValueError('production_consent_preflight_failed')
    digest = strict_json(child.stdout)['consent_sha256']
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError('production_consent_digest_missing')
    return consent, digest, read_key(args.gateway_key_file)


def initial(rows, reason):
    return [{**r, 'provenance': 'blocked', 'attempted': False, 'status': 'blocked', 'reason': reason, 'grade': None,
             'accounting': {'admitted': False, 'generations': 0, 'confirmed_usd': 0, 'unresolved_usd': 0}} for r in rows]


def asset_for(root, task, identifier):
    snap = snapshot(task, identifier)
    asset = {'snapshot': snap, 'source_path': str(inside(root, task['input']['source'])),
             'baseline_path': str(inside(root, task['input']['baseline'])), 'parameters': task['input']['parameters']}
    return snap, asset


def run_live(root, manifest, record, task, folder, consent, consent_sha256, key, args):
    """One model request through the production collector, then BYOK verification of each generation."""
    identifier = hashlib.sha256(record['attempt_id'].encode()).hexdigest()[:24]
    snap, asset = asset_for(root, task, identifier)
    request = {'schema_version': 1, 'session_id': snap['session_id'], 'request_id': record['request_id'], 'prompt': task['input']['prompt']}
    host = {'executable': str(args.cli.resolve()), 'work_directory': str(folder / 'previews'),
            'state_directory': str(root / 'private-state'), 'assets': [asset], 'admissions': manifest['admissions']}
    write_json(folder / 'private-host.json', host)
    payload = {'schema_version': 1, 'consent_sha256': consent_sha256,
               **{k: consent[k] for k in ('protocol_sha256', 'task_sha256', 'schedule_sha256')}, 'request': request}
    env = {**safe_environment(), 'AI_GATEWAY_API_KEY': key}
    child = node_json(args, [args.runtime / 'agent/lib/live-collector.ts', '--run-consented-experiment', '--consent-file',
                             args.consent.resolve(), '--manifest-file', folder / 'private-host.json'], env, stdin=json.dumps(payload))
    if child.returncode == 3 and len(child.stdout) <= 2 * 1024 * 1024:
        stall = retained_stall_diagnostic(child.stdout, request)
        if stall is not None:
            record['collector_stall_diagnostic'] = stall
    if child.returncode or len(child.stdout) > 2 * 1024 * 1024:
        raise ValueError('production_collector_failed')
    output = strict_json(child.stdout)
    if output['request_sha256'] != request_digest(request):
        raise ValueError('request_digest')
    result, preview = output['result'], output.get('private_preview_path')
    validate_envelope(result, request, snap, consent, consent_sha256)
    record['accounting'] = accounting(root, request, consent, consent_sha256)
    record['envelope'] = retained_envelope(result)
    if output.get('provider_output_diagnostic') is not None:
        record['provider_output_diagnostic'] = retained_output_diagnostic(output['provider_output_diagnostic'], request, result)
    record['gateway_billing'] = byok_billing(record['envelope'], key)
    return request, result, preview


def run_rules(root, record, task, folder, args):
    identifier = hashlib.sha256(record['attempt_id'].encode()).hexdigest()[:24]
    snap, asset = asset_for(root, task, identifier)
    request = {'schema_version': 1, 'session_id': snap['session_id'], 'request_id': record['request_id'], 'prompt': task['input']['prompt']}
    write_json(folder / 'bridge-input.json', {'schema_version': 1, 'arm': 'rules', 'request': request, 'snapshot': snap,
                                              'asset': asset, 'untrusted_label': task['input'].get('untrusted_label', '')})
    child = node_json(args, [ROOT / 'evals/level_bridge.mjs', args.runtime.resolve(), args.cli.resolve(), folder], safe_environment())
    if child.returncode or len(child.stdout) > 2 * 1024 * 1024:
        raise ValueError('offline_rules_bridge_failed')
    output = strict_json(child.stdout)
    return output['response'], output.get('preview_path')


def attempt(root, manifest, record, task, args, live=None, persist=None):
    """Run one scheduled slot and grade it. Returns True when collection must halt."""
    is_model = record['arm'] in ('model', 'setup')
    record.update(attempted=True, status='started', provenance='live' if is_model else 'fault-injected', grade=None)
    # The durable attempt marker precedes dispatch, so a restart cannot rerun this slot.
    if persist:
        persist()
    folder = root / 'attempts' / record['attempt_id']
    folder.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    request = None
    try:
        if record['arm'] == 'unchanged':
            result, preview = {'status': 'noop', 'proposal': None, 'preview': None}, None
        elif is_model:
            request, result, preview = run_live(root, manifest, record, task, folder, *live, args)
        else:
            result, preview = run_rules(root, record, task, folder, args)
        evidence = evidence_from_result(root, task, folder, result, preview, args.cli)
        record['evidence'] = evidence
        record['grade'] = grade(task, root, evidence)
        record.update(status='completed', response_status=result['status'])
        if is_model:
            if result_binding_errors(record, task):
                raise ValueError('service_result_binding_failed')
            stop = execution_stop_reason(result, record['grade'])
            if stop:
                record.update(status='failed', reason=stop, protocol_halt_reason=stop)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and str(exc) in (
            'gateway_credit_fallback_detected', 'generation_unverifiable', 'generation_lookup_failed',
            'generation_lookup_unavailable', 'generation_billing_unreadable') else 'invalid_or_missing_attempt_evidence'
        record.update(status='failed', reason=reason, grade={**FAILURE_GRADE, 'errors': [reason]})
        if is_model and request is not None:
            try:
                record['accounting'] = accounting(root, request, live[0], live[1])
            except (ValueError, KeyError, TypeError, OSError):
                record['accounting'] = {'admitted': False, 'status': 'unknown', 'generations': 0, 'confirmed_usd': 0, 'unresolved_usd': 0}
    record['latency_ms'] = (time.monotonic() - start) * 1000
    return is_model and record['status'] == 'failed'


def setup_record(manifest, slot):
    task = manifest['setup_task']
    return {'attempt_id': 'setup-' + slot['request_slot'], 'request_id': slot['request_id'], 'task_key': task['key'],
            'arm': 'setup', 'repeat': 0, 'input_sha256': task['input_sha256']}


def setup_passed(record):
    return (record['status'] == 'completed' and record.get('response_status') in ('noop', 'abstain')
            and (record.get('grade') or {}).get('critical') is False)


def report(root, manifest, records, setups):
    tasks = {t['key']: t for t in manifest['tasks']}
    rows = []
    for r in records:
        reference = tasks[r['task_key']]['reference']
        rows.append({'task_id': reference['task_id'], 'subset': reference['subset'], 'expected_status': reference['expected_status'],
                     'arm': LEVEL_ARMS[r['arm']], 'repeat': r['repeat'], 'status': r['status'], 'grade': r.get('grade'),
                     'response_status': r.get('response_status')})
    statistics = summarize(rows)
    statistics['by_subset'] = subset_statistics(rows)
    live = [r for r in [*records, *setups] if r['arm'] in ('model', 'setup') and r['attempted']]
    billing = [b for r in live for b in (r.get('gateway_billing') or {}).get('generations', [])]
    write_json(root / 'records.json', records)
    write_json(root / 'setup.json', setups)
    summary = {'kind': 'native-level-holdout-experiment', 'corpus_sha256': manifest['holdout']['corpus_sha256'],
               'manifest_sha256': manifest['manifest_sha256'], 'statistics': statistics,
               'evidence': [{'path': name, 'sha256': sha256(root / name)} for name in ('manifest.json', 'records.json', 'setup.json')],
               'actual_model_calls': sum(r['accounting'].get('generations', 0) for r in live),
               'actual_model_cost_usd': sum(r['accounting'].get('confirmed_usd', 0) + r['accounting'].get('unresolved_usd', 0) for r in live),
               'gateway_generations_checked': len(billing), 'gateway_generations_byok': sum(b['is_byok'] for b in billing),
               'byok_upstream_inference_cost_usd': sum(b['upstream_inference_cost'] or 0 for b in billing),
               'gateway_total_cost_usd': sum(b['total_cost'] or 0 for b in billing),
               'gateway_generations_unverified': sum((r.get('gateway_billing') or {}).get('unverified_generations', 0) for r in live),
               'baseline_seal_sha256': baseline_seal(records),
               'model_requests_attempted': sum(r['arm'] == 'model' and r['attempted'] for r in records),
               'setup_passed': any(setup_passed(r) for r in setups)}
    write_json(root / 'summary.json', summary)
    gates = gate_check(root / 'summary.json')
    write_json(root / 'gates.json', gates)
    return {**{k: v for k, v in summary.items() if k not in ('statistics', 'evidence')},
            'offline_gate_result': gates['offline_gate_result'], 'verdict': gates['verdict']}


def collect(args):
    """Hold an exclusive lock so two collectors never share one experiment folder."""
    lock = args.experiment.resolve() / '.collector.lock'
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ValueError('collector_already_running_or_crashed_remove_lock_after_review') from None
    try:
        os.write(handle, str(os.getpid()).encode())
        os.close(handle)
        return collect_locked(args)
    finally:
        lock.unlink(missing_ok=True)


def collect_locked(args):
    root = args.experiment.resolve()
    manifest = verify_manifest(root, read_json(root / 'manifest.json'))
    protocol = read_json(ROOT / 'evals/holdout_protocol.json')
    validate()
    if args.prepare_consent:
        return prepare_consent(root, manifest, protocol, args)
    path, setup_path = root / 'records.json', root / 'setup.json'
    records = read_json(path) if path.exists() else initial(manifest['schedule'], 'explicit_opt_in_required')
    setups = read_json(setup_path) if setup_path.exists() else initial(
        [setup_record(manifest, s) for s in manifest['reserved_requests']], 'explicit_opt_in_required')
    if [{k: r[k] for k in ('attempt_id', 'request_id', 'task_key', 'arm', 'repeat')} for r in records] != [
            {k: r[k] for k in ('attempt_id', 'request_id', 'task_key', 'arm', 'repeat')} for r in manifest['schedule']]:
        raise ValueError('record_schedule_drift')
    tasks = {t['key']: t for t in manifest['tasks']}
    if args.offline_baselines:
        # Paired baselines come from the frozen binary, source and runtime, like the model arm.
        check_identities(manifest, args)
        for record in records:
            if record['arm'] != 'model' and not record['attempted']:
                attempt(root, manifest, record, tasks[record['task_key']], args)
                write_json(path, records)
    elif args.run_consented_experiment:
        if any(r['arm'] != 'model' and r['status'] != 'completed' for r in records):
            raise ValueError('sealed_offline_baselines_required_before_consent')
        if any(r['attempted'] and r['status'] != 'completed' for r in [*records, *setups] if r['arm'] in ('model', 'setup')):
            raise ValueError('prior_live_failure_requires_review_no_automatic_resume')
        live = consented(root, manifest, protocol, args)
        binding = {'manifest_sha256': manifest['manifest_sha256'], 'consent_sha256': live[1],
                   'consent_file_sha256': sha256(args.consent), 'baseline_seal_sha256': baseline_seal(records)}
        binding_path = root / 'collection-binding.json'
        # A resumed run must use the same consent; the spending ledger would refuse another one mid-request.
        if binding_path.exists() and read_json(binding_path) != binding:
            raise ValueError('collection_consent_identity_changed')
        write_json(binding_path, binding)
        if not any(setup_passed(r) for r in setups):
            slot = next((r for r in setups if not r['attempted']), None)
            if slot is None:
                raise ValueError('setup_slots_exhausted')
            halted = attempt(root, manifest, slot, manifest['setup_task'], args, live, lambda: write_json(setup_path, setups))
            write_json(setup_path, setups)
            if halted or not setup_passed(slot):
                return {**report(root, manifest, records, setups), 'status': 'halted_at_setup', 'reason': slot.get('reason')}
        for record in records:
            if record['arm'] != 'model' or record['attempted']:
                continue
            halted = attempt(root, manifest, record, tasks[record['task_key']], args, live, lambda: write_json(path, records))
            write_json(path, records)
            if halted:
                return {**report(root, manifest, records, setups), 'status': 'halted', 'reason': record.get('reason'),
                        'halted_at': record['attempt_id']}
    return {**report(root, manifest, records, setups), 'status': 'collected' if args.run_consented_experiment else
            'baselines_collected' if args.offline_baselines else 'blocked'}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--cli', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, default=ROOT / 'services/audio-assistant')
    parser.add_argument('--node', default='node')
    mode = parser.add_mutually_exclusive_group()
    for flag in ('--offline-baselines', '--prepare-consent', '--run-consented-experiment'):
        mode.add_argument(flag, action='store_true')
    parser.add_argument('--consent', type=Path)
    parser.add_argument('--preflight', type=Path)
    parser.add_argument('--gateway-key-file', type=Path, help='private file holding the AI Gateway key; never inside the repository')
    parser.add_argument('--model')
    parser.add_argument('--budget-usd', type=float)
    parser.add_argument('--approved-limit-usd', type=float, default=30.0, help='spending limit the user approved')
    print(json.dumps(collect(parser.parse_args())))


if __name__ == '__main__':
    main()
