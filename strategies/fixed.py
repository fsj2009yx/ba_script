def fixed_cap(remaining, per_stage):
    return per_stage if remaining is None else min(remaining, per_stage)
