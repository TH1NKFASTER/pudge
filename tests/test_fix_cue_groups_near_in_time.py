"""Groups of cues are compared with those near them only; the pairing is the one of the whole table."""

from __future__ import annotations

import random

from pudge.syncing import _cue_group_span, _group_cost, _match_cue_groups


def _whole_table(candidate: list, reference: list) -> list[tuple]:
    best: dict[tuple[int, int], tuple[float, tuple]] = {(0, 0): (0.0, ())}
    for i in range(len(candidate) + 1):
        for j in range(len(reference) + 1):
            if (i, j) not in best:
                continue
            base, matches = best[(i, j)]
            options = [((i + 1, j), base + 0.95, matches), ((i, j + 1), base + 0.70, matches)]
            for a in range(1, min(3, len(candidate) - i) + 1):
                span = _cue_group_span(candidate, i, a)
                if span[1] - span[0] > 18.0:
                    break
                for b in range(1, min(3, len(reference) - j) + 1):
                    cost = _group_cost(span, _cue_group_span(reference, j, b), a + b)
                    if cost is not None:
                        options.append(((i + a, j + b), base + cost, (*matches, (i, j, a, b, cost))))
            for place, value, path in options:
                if place[0] <= len(candidate) and place[1] <= len(reference):
                    if place not in best or value < best[place][0]:
                        best[place] = (value, path)
    return list(best[(len(candidate), len(reference))][1])


def _tracks(seed: int) -> tuple[list, list]:
    rng, now, reference, candidate = random.Random(seed), 0.0, [], []
    for _ in range(rng.randint(10, 45)):
        now += rng.choice((0.1, 0.4, 1.0, 3.0, 12.0, 90.0))
        length = rng.uniform(0.4, 6.0)
        reference.append((now, now + length, "x"))
        slip = rng.uniform(-1.2, 1.2) if rng.random() < 0.3 else rng.uniform(-0.3, 0.3)
        kind = rng.random()
        if kind < 0.2 and length > 1.5:  # one line said in two cues
            middle = now + length / 2
            candidate += [(now + slip, middle + slip, "a"), (middle + slip + 0.05, now + length + slip, "b")]
        elif kind < 0.9:
            candidate.append((max(0.0, now + slip), now + length + slip, "a"))
        now += length * rng.choice((1.0, 0.5))
    return sorted(candidate), sorted(reference)


def test_the_pairing_is_that_of_the_whole_table() -> None:
    paired = 0
    for seed in range(60):
        candidate, reference = _tracks(seed)
        matches = _match_cue_groups(candidate, reference)
        assert matches == _whole_table(candidate, reference), seed
        paired += len(matches)
    assert paired > 600


def test_a_film_of_two_thousand_lines() -> None:
    reference = [(index * 3.0, index * 3.0 + 2.0, "x") for index in range(2000)]
    matches = _match_cue_groups([(start + 0.2, end + 0.2, "y") for start, end, _text in reference], reference)
    assert sum(size for _i, _j, size, _other, _cost in matches) == 2000
    assert all(first == other and size == others for first, other, size, others, _cost in matches)
    assert _match_cue_groups([], []) == [] == _match_cue_groups([(0.0, 1.0, "y")], [(100.0, 101.0, "x")])
