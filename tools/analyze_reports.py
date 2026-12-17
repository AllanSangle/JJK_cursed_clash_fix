"""Compare local diagnostic report folders/ZIPs without assuming synchronized clocks."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import zipfile

LIMIT = 32 * 1024 * 1024
STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\s+(.*)')


def load_report(path):
    path = Path(path)
    names = ['JJKNetLab-events.log', 'metadata.json', 'trial.json', 'system-samples.jsonl']
    data = {}
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            for name in names:
                entries = [i for i in archive.infolist() if Path(i.filename).name == name]
                if len(entries) > 1:
                    raise ValueError('ZIP contains multiple reports; provide one ZIP per player/run.')
                if entries:
                    if entries[0].file_size > LIMIT:
                        raise ValueError('Report member exceeds the analysis size limit.')
                    data[name] = archive.read(entries[0]).decode('utf-8-sig', errors='replace')
    elif path.is_file():
        if path.stat().st_size > LIMIT:
            raise ValueError('Log exceeds the analysis size limit.')
        data['JJKNetLab-events.log'] = path.read_text(encoding='utf-8-sig', errors='replace')
    else:
        for name in names:
            candidate = path / name
            if candidate.exists():
                if candidate.stat().st_size > LIMIT:
                    raise ValueError('Report member exceeds the analysis size limit.')
                data[name] = candidate.read_text(encoding='utf-8-sig', errors='replace')
    if 'JJKNetLab-events.log' not in data:
        raise ValueError(f'No event log in {path.name}')
    records = []
    for line in data['JJKNetLab-events.log'].splitlines():
        match = STAMP.search(line)
        if match:
            fields = dict(item.split('=', 1) for item in match[2].split() if '=' in item)
            fields['utc'] = match[1]
            records.append(fields)
    return {'label': path.name, 'records': records,
            'metadata': json.loads(data.get('metadata.json', '{}')),
            'trial': json.loads(data.get('trial.json', '{}')),
            'system': [json.loads(line) for line in data.get('system-samples.jsonl', '').splitlines() if line.strip()]}


def seconds(stamp):
    return datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()


def numeric(value):
    try:
        result = float(value)
        return result if abs(result) < 1e15 else None
    except (ValueError, TypeError):
        return None


def summarize(report):
    records, trial = report['records'], report['trial']
    ends = [r for r in records if r.get('beacon_state') == '1' or
            r.get('diag') in {'connection_removed', 'beacon_endplay', 'return_to_menu'} or
            'receive_counter_age' in r]
    # Legacy removal lines have a standalone "removed" token, plus receive_counter_age.
    anchor = seconds(trial['markerUtc']) if trial.get('markerUtc') else (seconds(ends[-1]['utc']) if ends else None)
    window = [r for r in records if anchor is None or -30 <= seconds(r['utc']) - anchor <= 15]
    findings = []
    reasons = [r for r in window if r.get('event') == 'network_error']
    if reasons:
        findings.append('Observed network failure callback: ' + ', '.join(sorted({r.get('type', 'unknown') for r in reasons})) + '. This is a reported failure category, not its underlying cause.')
    else:
        findings.append('No exact network failure code was captured in the incident window.')
    returns = [r.get('category','unknown') for r in window if r.get('diag') == 'return_to_menu']
    if returns:
        findings.append('Return-to-menu callback categories: ' + ', '.join(sorted(set(returns))) + ' (raw text redacted).')
    stalls = [r for r in window if r.get('diag') == 'receive_stall' or 'receive_counter_unchanged_seconds' in r]
    if stalls:
        findings.append('Receive-counter inactivity warnings occurred near the incident; check the connection IDs and configured timeout. This is not proof of packet loss.')
    closes = [r for r in window if r.get('beacon_state') == '1' or r.get('diag') == 'connection_removed']
    recent = [r for r in window if ('receive_counter_age_at_state_change' in r and numeric(r.get('receive_counter_age_at_state_change')) is not None and numeric(r['receive_counter_age_at_state_change']) <= 2) or
              (r.get('diag') == 'connection_removed' and numeric(r.get('receive_age_s')) is not None and numeric(r['receive_age_s']) <= 2)]
    if closes and recent:
        findings.append('Recent receive-counter activity was observed near closure. A close/control packet can update this counter; it does not prove healthy gameplay traffic.')
    input_stalls = [r for r in window if r.get('diag') == 'input' and (numeric(r.get('frame_age_s')) or 0) >= 6 and (numeric(r.get('calls')) or 0) > 0]
    if input_stalls:
        findings.append('At least one input stream kept invoking RPCs without advancing its sampled frame number for >=6 seconds. Retransmission, pauses and phase transitions must be ruled out before calling this a desync.')
    fps = [numeric(r.get('engine_fps')) for r in window if r.get('diag') == 'performance']
    fps = [v for v in fps if v is not None]
    if fps:
        findings.append(f'Engine frame-rate samples near the incident: minimum {min(fps):.1f}, mean {sum(fps)/len(fps):.1f} FPS. These are >=5-second averages using a 1-second-resolution wall clock, not GPU frame times or proof of FPS causation.')
    gaps = [r for r in window if r.get('diag') == 'sampling_gap']
    if gaps:
        findings.append('Diagnostic sampling gaps were recorded; distinguish game-thread stalls, loading and diagnostic overhead.')
    system = [r for r in report['system'] if anchor is None or -30 <= seconds(r['utc'])-anchor <= 15]
    cpu = [numeric(r.get('cpu_percent')) for r in system]
    cpu = [v for v in cpu if v is not None]
    if cpu:
        findings.append(f'Peak sampled game CPU use: {max(cpu):.1f}% of all logical processors; one saturated core can be hidden by this average.')
    if any(r.get('responding') is False for r in system):
        findings.append('Windows reported the game window unresponsive in at least one sample; this does not distinguish loading from a hang.')
    totals = [r['interface_totals'] for r in system if r.get('interface_totals')]
    if len(totals) > 1:
        increases = {key: totals[-1].get(key,0)-value for key,value in totals[0].items()
                     if isinstance(value,(int,float)) and isinstance(totals[-1].get(key),(int,float)) and totals[-1][key]>value}
        if increases:
            findings.append('Aggregate interface error/discard counters increased: ' + ', '.join(f'{k}+{v:g}' for k,v in increases.items()) + '. These cover all adapter traffic, not specifically the game.')
    missing = sorted({r['feature'] for r in records if r.get('diag') == 'unavailable' and 'feature' in r})
    diag = any(r.get('diag') == 'start' for r in records)
    if not diag:
        findings.append('This is a legacy/non-diagnostic capture: input progress, performance and all-connection coverage are missing.')
    if trial.get('monitorOnly'):
        findings.append('Monitor-only capture: requested condition was NOT installed by the capture script; do not treat it as a controlled A/B run.')
    configured = report['metadata'].get('syncExperimentConfigured')
    if trial.get('condition') and configured is not None and not trial.get('monitorOnly'):
        if (trial['condition'] == 'flag') != configured:
            findings.append('INVALID TRIAL: requested condition differs from the collected mod configuration.')
    counts = Counter(r.get('event') for r in records if r.get('event'))
    return {'anchor': datetime.fromtimestamp(anchor, timezone.utc).isoformat() if anchor else None,
            'findings': findings, 'unavailable': missing, 'counts': counts,
            'exact_cause': 'UNDETERMINED'}


def compare(reports):
    lines = ['# JJKNetLab diagnostic comparison', '',
             '**Exact underlying cause: undetermined unless additional evidence establishes it.**', '',
             'UTC clocks are not assumed synchronized. Sequence numbers order only one PC; object IDs are local. '
             'Do not identify the first failing PC from small timestamp differences. Correlate matching frame numbers, '
             'sync events and broad timing windows. A recorded error category is not necessarily its underlying cause.', '']
    runs = {r['trial'].get('run') for r in reports if r['trial'].get('run')}
    if len(runs) > 1:
        lines += ['**Different run IDs supplied: analyze each controlled trial separately.**', '']
    labels = [r['trial'].get('player') for r in reports if r['trial'].get('player')]
    if len(labels) != len(set(labels)):
        lines += ['**Duplicate player labels supplied; do not count these as independent participants without checking.**', '']
    if len(reports) < 4:
        lines += [f'Only {len(reports)} report(s) supplied; a four-player comparison is incomplete.', '']
    fingerprints = {}
    for report in reports:
        for row in report['metadata'].get('hashes', []):
            fingerprints.setdefault(row['file'], set()).add(row['sha256'])
    differing = [name for name, values in fingerprints.items() if len(values) > 1]
    if differing:
        lines += ['Different binary/script hashes: ' + ', '.join(differing) + '. Check versions before drawing A/B conclusions.', '']
    for index, report in enumerate(reports, 1):
        summary = summarize(report)
        trial = report['trial']
        label = re.sub(r'[^A-Za-z0-9_.-]', '_', trial.get('player') or f'report{index}')
        lines += [f'## {label}', '',
                  f"Condition: {trial.get('condition','unknown')}; role: {trial.get('role','unknown')}; "
                  f"incident window anchor UTC: {summary['anchor'] or 'not found'}.", '']
        lines += ['- ' + text for text in summary['findings']]
        if summary['unavailable']:
            lines.append('- Unavailable diagnostic features: ' + ', '.join(summary['unavailable']))
        lines += ['', 'Event counts: ' + ', '.join(f'{k}={v}' for k,v in sorted(summary['counts'].items())), '']
    lines += ['## Next decision', '',
              'If an explicit failure callback or return reason appears, investigate that path. '
              'If input frames stop progressing while receive counters continue changing, investigate simulation/input handling. '
              'If an individual connection stops receiving long before teardown, investigate that link and its peer. '
              'If all reports still show teardown without a reason, native session-close tracing is required; '
              'this reflected diagnostic build cannot promise access to every native failure path.', '',
              'Use at least two baseline runs before a flag-on comparison. Keep host, map, characters, network setup and '
              'FPS settings constant. A single success/failure or a correlation does not establish causation.', '']
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, default=Path('comparison.md'))
    args = parser.parse_args()
    result = compare([load_report(path) for path in args.reports])
    args.output.write_text(result, encoding='utf-8')
    print(f'Comparison saved: {args.output}')
