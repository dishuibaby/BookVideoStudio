import math


def valid_timeline_speed(value):
    return (type(value) in (int, float) and 0.5 <= value <= 2
            and math.isclose(value * 20, round(value * 20), rel_tol=0, abs_tol=1e-6))


def timed_shots(project):
    return [(shot, round(project.timeline_speed * shot.timeline_speed, 4)) for shot in project.shots]


def timeline_position(shots_with_rates, source_position):
    """Map a position in the original edit to the adjusted timeline."""
    position = 0
    for shot, rate in shots_with_rates:
        source_duration = min(source_position, shot.duration_us)
        position += round(source_duration / rate)
        source_position -= source_duration
        if source_position <= 0:
            break
    return position
