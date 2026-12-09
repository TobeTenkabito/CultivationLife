"""Draw one eligible event using the caller's ordered weights and random stream."""


def choose_event(candidates, rng):
    eligible = [(event, weight) for event, weight in candidates if weight > 0]
    if not eligible:
        return None
    roll = rng.random() * sum(weight for _, weight in eligible)
    for event, weight in eligible:
        if roll < weight:
            return event
        roll -= weight
    # Floating-point rounding at the upper edge can exhaust the intervals.
    return eligible[-1][0]
