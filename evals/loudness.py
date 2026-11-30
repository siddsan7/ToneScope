"""ITU-R BS.1770-4 gated integrated loudness (LUFS) for listening-study matching.

K-weighting is designed from the standard's analog parameters so it applies at
any sample rate; at 48 kHz it reproduces the coefficients printed in the
standard. Channels get unit weight (mono, left, right). Blocks are 400 ms with
75% overlap; the absolute gate is -70 LUFS and the relative gate is -10 LU.
"""

import math

_SHELF_HZ, _SHELF_DB, _SHELF_Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
_HIGHPASS_HZ, _HIGHPASS_Q = 38.13547087602444, 0.5003270373238773


def k_weighting(rate):
    """Return ((b, a) shelf, (b, a) high-pass) biquad coefficients for `rate`."""
    k = math.tan(math.pi * _SHELF_HZ / rate)
    vh = 10 ** (_SHELF_DB / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / _SHELF_Q + k * k
    shelf = ([(vh + vb * k / _SHELF_Q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / _SHELF_Q + k * k) / a0],
             [1.0, 2 * (k * k - 1) / a0, (1 - k / _SHELF_Q + k * k) / a0])
    k = math.tan(math.pi * _HIGHPASS_HZ / rate)
    a0 = 1 + k / _HIGHPASS_Q + k * k
    highpass = ([1.0, -2.0, 1.0], [1.0, 2 * (k * k - 1) / a0, (1 - k / _HIGHPASS_Q + k * k) / a0])
    return shelf, highpass


def _biquad(samples, b, a):
    b0, b1, b2 = b
    _, a1, a2 = a
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


def integrated_loudness(channels, rate):
    """Gated integrated loudness in LUFS, or None when every block is gated out."""
    if not channels or len({len(c) for c in channels}) != 1:
        raise ValueError("invalid channel shape")
    size, step = round(0.4 * rate), round(0.1 * rate)
    if len(channels[0]) < size:
        raise ValueError("loudness needs at least one 400 ms block")
    (shelf_b, shelf_a), (high_b, high_a) = k_weighting(rate)
    blocks = None
    for channel in channels:
        weighted = _biquad(_biquad(channel, shelf_b, shelf_a), high_b, high_a)
        prefix = [0.0]
        for value in weighted:
            prefix.append(prefix[-1] + value * value)
        powers = [(prefix[start + size] - prefix[start]) / size
                  for start in range(0, len(weighted) - size + 1, step)]
        blocks = powers if blocks is None else [p + q for p, q in zip(blocks, powers)]

    def loudness(power):
        return -0.691 + 10 * math.log10(power) if power > 0 else -math.inf

    gated = [p for p in blocks if loudness(p) > -70]
    if not gated:
        return None
    relative = loudness(sum(gated) / len(gated)) - 10
    gated = [p for p in gated if loudness(p) > relative]
    return loudness(sum(gated) / len(gated))
