"""The step-1 rubric (v1) as data, so scoring and calibration share one definition."""

V1 = {
    "hook": 2.0,
    "open_loops": 1.5,
    "structure": 1.5,
    "emotion": 1.0,
    "pacing": 1.0,
    "tamil": 1.0,
    "shareability": 1.0,
    "packaging": 0.5,
    "ending": 0.5,
}
PASS = 9.0
HOOK_MIN = 1.5


def total(scores, weights=V1):
    """Sum of the criteria that were scored, and the max possible for those criteria."""
    got = sum(scores[k] for k in weights if scores.get(k) not in (None, ""))
    possible = sum(w for k, w in weights.items() if scores.get(k) not in (None, ""))
    return got, possible


def gates(scores, weights=V1):
    """Hard rules from the playbook: any criterion under half marks, or hook under 1.5."""
    fails = [k for k, w in weights.items()
             if scores.get(k) not in (None, "") and float(scores[k]) < w / 2]
    if scores.get("hook") not in (None, "") and float(scores["hook"]) < HOOK_MIN:
        fails.append("hook<1.5")
    return fails


# Audio rubric from the playbook (added 2026-12-11 at Ani's request): scores the recording, not the script.
AUDIO_V1 = {
    "hook_delivery": 2.0,
    "clarity_pronunciation": 1.5,
    "pacing_pauses": 1.5,
    "emotional_performance": 1.5,
    "natural_spoken_tamil": 1.0,
    "music": 1.0,
    "sfx": 0.5,
    "technical_mix": 0.5,   # target about -14 LUFS
    "audio_ending": 0.5,
}
AUDIO_HOOK_MIN = 1.5
# Extra audio hard rules, checked by the scorer: any mispronounced name, or voice drowned out by music.


# Script rubric v1.1 (playbook section 5A, 2026-12-11): "Tamil writing" became
# "Spoken-Tamil flow (read-aloud test)" at 1.5; density (was pacing) dropped to 0.5.
V1_1 = {
    "hook": 2.0,
    "open_loops": 1.5,
    "structure": 1.5,
    "flow": 1.5,
    "emotion": 1.0,
    "density": 0.5,
    "shareability": 1.0,
    "packaging": 0.5,
    "ending": 0.5,
}
FLOW_MIN = 1.0  # hard rule: flow under 1.0 fails
