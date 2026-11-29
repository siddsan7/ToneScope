"""Frozen harshness edit and descriptive measurements for the study."""

import math
from statistics import median

HARSHNESS_CONDITION = "post-drive-tone-cut-v1"
START_SETTINGS = {"drive": True, "driveDb": 18, "oversampling": 4, "toneHz": 9000}
EDIT_SETTINGS = {**START_SETTINGS, "toneHz": 4500}
HARSHNESS_WINDOWS = (("early", 0), ("late", 8))


def power_db_ratio(energy, reference):
    if energy <= 0 or reference <= 0:
        raise ValueError("expected positive diagnostic energy")
    return 10 * math.log10(energy / reference)


def band_power(channels, rate):
    """Sample Hann-windowed 2–5 kHz spectral power at 100 Hz spacing."""
    size, step = rate // 20, rate // 4
    window = [0.5 - 0.5 * math.cos(2 * math.pi * i / size) for i in range(size)]
    coefficients = [2 * math.cos(2 * math.pi * hz / rate) for hz in range(2000, 5001, 100)]
    power = 0.0
    for channel in channels:
        for offset in range(0, len(channel) - size + 1, step):
            samples = [value * weight for value, weight in zip(channel[offset:offset + size], window)]
            for coefficient in coefficients:
                first = second = 0.0
                for value in samples:
                    first, second = value + coefficient * first - second, first
                power += first * first + second * second - coefficient * first * second
    return power


def attack_indices(channels, rate):
    """Rank rises in source energy and keep at most eight well-spaced positions."""
    step = rate // 200
    energy = [sum(x * x for c in channels for x in c[i:i + step])
              for i in range(0, len(channels[0]) - step + 1, step)]
    floor = max(energy) * 0.001
    candidates = []
    for i in range(4, len(energy) - 12):
        prior = sum(energy[i - 4:i]) / 4
        early = sum(energy[i:i + 3]) / 3
        if early >= floor and early > prior:
            candidates.append((early / max(prior, floor), i))
    selected = []
    for _, i in sorted(candidates, reverse=True):
        if all(abs(i - other) >= 20 for other in selected):
            selected.append(i)
            if len(selected) == 8:
                break
    if not selected:
        raise ValueError("no detectable energy rises for attack diagnostics")
    return [i * step for i in sorted(selected)]


def diagnostics(source, start, edit, rate):
    step = rate // 200
    attacks = []
    for i in attack_indices(source, rate):
        start_early, edit_early = [sum(x * x for c in arm for x in c[i:i + 3 * step])
                                   for arm in (start, edit)]
        start_after, edit_after = [sum(x * x for c in arm for x in c[i + 3 * step:i + 12 * step])
                                   for arm in (start, edit)]
        early_db = power_db_ratio(edit_early, start_early)
        attacks.append({"offset_samples": i, "first_15ms_edit_minus_start_db": early_db,
                        "attack_to_sustain_edit_minus_start_db": early_db - power_db_ratio(edit_after, start_after)})
    return {
        "sampled_2_to_5khz_edit_minus_start_db": power_db_ratio(band_power(edit, rate), band_power(start, rate)),
        "median_first_15ms_edit_minus_start_db": median(a["first_15ms_edit_minus_start_db"] for a in attacks),
        "median_attack_to_sustain_edit_minus_start_db": median(a["attack_to_sustain_edit_minus_start_db"] for a in attacks),
        "attack_windows": attacks,
    }
