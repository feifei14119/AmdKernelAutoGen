"""Stationarity checks for measured windows; indices are detected, never assumed."""
import statistics


def tail(values, minimum=4, tolerance=0):
    values = list(values)
    if len(values) < minimum or any(v is None for v in values):
        return {'stable': False, 'reason': 'insufficient observations', 'samples': len(values)}
    start = len(values) - minimum
    if max(values[start:]) - min(values[start:]) > tolerance:
        return {'stable': False, 'reason': 'tail has not converged', 'samples': len(values)}
    while start > 0 and max(values[start-1:]) - min(values[start-1:]) <= tolerance:
        start -= 1
    suffix = values[start:]
    return {'stable': True, 'start': start, 'samples': len(suffix),
            'value': statistics.median(suffix), 'min': min(suffix), 'max': max(suffix)}


def window(record):
    if record.get('error') or record.get('quality', {}).get('valid') is False:
        return {'stable': False, 'reason': 'invalid capture'}
    return tail(record.get('w_gaps', []))


def agree(estimates, minimum=2, tolerance=0):
    if len(estimates) < minimum or not all(e.get('stable') for e in estimates):
        return {'identified': False, 'reason': 'missing or unstable repetitions', 'estimates': estimates}
    values = [e['value'] for e in estimates]
    if max(values) - min(values) > tolerance:
        return {'identified': False, 'reason': 'length/repetition estimates disagree', 'estimates': estimates}
    return {'identified': True, 'value': statistics.median(values), 'min': min(values), 'max': max(values),
            'repetitions': len(values), 'estimates': estimates}
