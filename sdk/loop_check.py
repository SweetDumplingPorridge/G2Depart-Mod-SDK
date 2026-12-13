import math


def _clean_vector(sample, index):
    '''Validate one 3-vector and return its robust unit direction.'''
    if not isinstance(sample, (list, tuple)):
        raise ValueError(f'sample {index} must be a 3-vector')
    if len(sample) != 3:
        raise ValueError(f'sample {index} must contain exactly three components')
    values = []
    for component in sample:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise ValueError(f'sample {index} contains a non-numeric component')
        try:
            value = float(component)
        except (OverflowError, ValueError):
            raise ValueError(f'sample {index} contains an invalid component') from None
        if not math.isfinite(value):
            raise ValueError(f'sample {index} contains a non-finite component')
        values.append(value)
    scale = max(map(abs, values))
    if scale == 0.0:
        raise ValueError(f'sample {index} has zero direction')
    scaled = tuple(v / scale for v in values)
    norm = math.hypot(*scaled)
    return tuple(v / norm for v in scaled)


def _angle_degrees(a, b):
    '''Return the unsigned 3D angle between two unit vectors, in degrees.'''
    dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    cross_x = a[1] * b[2] - a[2] * b[1]
    cross_y = a[2] * b[0] - a[0] * b[2]
    cross_z = a[0] * b[1] - a[1] * b[0]
    cross = math.hypot(cross_x, cross_y, cross_z)
    return math.degrees(math.atan2(cross, dot))


def check_loop(samples, *, max_gap_degrees=10.0):
    '''Check a sequence of per-frame 3D directions for loop closure.

    Endpoint gap controls status: MATCH when the first and last directions
    differ by at most max_gap_degrees. maxStepDegrees and maxExcursionDegrees
    are reported for diagnostics only.
    '''
    if isinstance(max_gap_degrees, bool) or not isinstance(max_gap_degrees, (int, float)):
        raise ValueError('max_gap_degrees must be a real number')
    try:
        threshold = float(max_gap_degrees)
    except (OverflowError, ValueError):
        raise ValueError('max_gap_degrees must be a real number') from None
    if not math.isfinite(threshold) or threshold < 0.0 or threshold > 180.0:
        raise ValueError('max_gap_degrees must be within 0..180')

    if not isinstance(samples, (list, tuple)):
        raise ValueError('samples must be a list or tuple of 3-vectors')
    if len(samples) < 2:
        raise ValueError('samples must contain at least two 3-vectors')

    directions = [_clean_vector(sample, index) for index, sample in enumerate(samples)]
    first = directions[0]
    gap = _angle_degrees(first, directions[-1])

    max_step = 0.0
    for current, following in zip(directions, directions[1:]):
        step = _angle_degrees(current, following)
        if step > max_step:
            max_step = step

    max_excursion = 0.0
    for direction in directions:
        excursion = _angle_degrees(first, direction)
        if excursion > max_excursion:
            max_excursion = excursion

    return {
        'status': 'MATCH' if gap <= threshold else 'MISMATCH',
        'gapDegrees': gap,
        'maxStepDegrees': max_step,
        'maxExcursionDegrees': max_excursion,
        'samples': len(directions),
    }
