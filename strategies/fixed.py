EVENT_SWEEPS_PER_STAGE = 4


def fixed_cap(remaining):
    return EVENT_SWEEPS_PER_STAGE if remaining is None else min(remaining, EVENT_SWEEPS_PER_STAGE)
