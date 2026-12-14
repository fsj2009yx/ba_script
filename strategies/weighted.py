from core.config import WEIGHTS

EVENT_WEIGHTED_STAGES = WEIGHTS


def weighted_sweep_share(available, weights):
    """按最大余数分配整数次数，同余数时优先靠后的活动关卡。"""
    weight_sum = sum(weights)
    shares = [divmod(available * weight, weight_sum) for weight in weights]
    spare = available - sum(count for count, _ in shares)
    order = sorted(range(len(shares)), key=lambda index: (-shares[index][1], index))
    return shares[0][0] + int(0 in order[:spare])
