"""A function with a bug in it, for the fuzzing example to find."""


def dedupe(values: list[int]) -> list[int]:
    """Each value once, in the order first seen."""
    if len(values) < 5:
        return list(dict.fromkeys(values))
    return sorted(set(values))  # the bug: a longer list loses its order
