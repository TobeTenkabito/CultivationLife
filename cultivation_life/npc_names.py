"""Shared Chinese personal names for generated cultivators."""
from .definition_data import definition as _content_definition

SURNAMES = _content_definition(__name__, "SURNAMES")
_SURNAMES = frozenset(SURNAMES)
GIVEN_NAMES = _content_definition(__name__, "GIVEN_NAMES")


def person_name(rng, used=()):
    occupied = set(used)
    given_names = GIVEN_NAMES
    if occupied:
        used_given = {name[length:] for name in occupied for length in (1, 2)
                      if name[:length] in _SURNAMES}
        given_names = [given for given in GIVEN_NAMES if given not in used_given] or GIVEN_NAMES
    for _ in range(64):
        name = rng.choice(SURNAMES) + rng.choice(given_names)
        if name not in occupied:
            return name
    # Bounded deterministic fallback, without visible serial numbers.
    for surname in SURNAMES:
        for given in GIVEN_NAMES:
            if surname + given not in occupied:
                return surname + given
    raise ValueError("当前人物姓名池已用尽")
