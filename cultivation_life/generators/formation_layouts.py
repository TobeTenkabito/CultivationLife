"""Candidate nine-palace arrangements before appraisal by the formation system."""
import random


def layouts_for(definitions, serialized):
    rng = random.Random("merchant-formation:" + serialized)
    layouts = [[row, row] + [None] * 7 for row in definitions]
    # Diverse real nine-palace layouts. Each accepted contract records a
    # concrete layout, not six independently invented combat multipliers.
    for count in (3, 5, 7, 9):
        for _ in range(16):
            nodes = [rng.choice(definitions) for _ in range(count)] + [None] * (9 - count)
            rng.shuffle(nodes)
            layouts.append(nodes)
    return layouts
