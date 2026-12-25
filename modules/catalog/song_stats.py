"""Statistics shared by the generated song image and the player catalog."""

from shared.score_rules import JUDGEMENT_ROWS

THRESHOLDS = (("SSS+", 100.5), ("SSS", 100.0), ("SS+", 99.5), ("SS", 99.0), ("S+", 98.0), ("S", 97.0))


def ratings(constant):
    from modules.record_manager import get_single_ra

    return [
        get_single_ra(constant, score) if isinstance(constant, (int, float)) and constant > 0 else "—"
        for _, score in THRESHOLDS
    ]


def losses(counts):
    from modules.score_calculator import get_note_score

    notes = {key: counts.get(key) or 0 for key in JUDGEMENT_ROWS}
    scores = get_note_score(notes)
    if not scores:
        return None
    normal = [
        (
            key.upper(),
            notes[key],
            [scores[f"{key}_{judgement}"] if notes[key] else None for judgement in ("great", "good", "miss")],
        )
        for key in ("tap", "hold", "slide", "touch")
    ]
    breaks = [
        (label, scores[f"break_{key}"] if notes["break"] else None)
        for label, key in (
            ("P1", "high_perfect"),
            ("P2", "low_perfect"),
            ("G1", "high_great"),
            ("G2", "middle_great"),
            ("G3", "low_great"),
            ("GOOD", "good"),
            ("MISS", "miss"),
        )
    ]
    tap_loss = scores["tap_great"]
    tolerance = (
        [(target, int(allowed / tap_loss)) for target, allowed in (("100.5000%", 0.5), ("100.0000%", 1.0))]
        if tap_loss > 0 and notes["tap"]
        else []
    )
    return dict(normal=normal, breaks=breaks, break_count=notes["break"], tolerance=tolerance)
