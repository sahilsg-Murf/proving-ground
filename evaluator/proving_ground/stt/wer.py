"""Word error rate with an alignment.

Standard Levenshtein over words: substitutions, deletions and insertions all cost 1.
A masked reference word (``<unk>``) matches any one hypothesis word or nothing, at no
cost, and is not counted in the reference length. Without masks the result equals
jiwer's WER (tested).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..refs.model import MASK

OK, SUB, DEL, INS = "ok", "sub", "del", "ins"


@dataclass
class Alignment:
    ops: list[tuple[str, str | None, str | None]] = field(default_factory=list)

    @property
    def subs(self) -> int:
        return sum(1 for o in self.ops if o[0] == SUB)

    @property
    def dels(self) -> int:
        return sum(1 for o in self.ops if o[0] == DEL)

    @property
    def ins(self) -> int:
        return sum(1 for o in self.ops if o[0] == INS)

    @property
    def errors(self) -> int:
        return self.subs + self.dels + self.ins

    @property
    def ref_words(self) -> int:
        return sum(1 for o in self.ops if o[1] is not None and o[1] != MASK)

    @property
    def wer(self) -> float:
        n = self.ref_words
        return self.errors / n if n else (0.0 if not self.errors else 1.0)


def align(ref: list[str], hyp: list[str]) -> Alignment:
    n, m = len(ref), len(hyp)
    # cost[i][j]: edits to turn ref[:i] into hyp[:j]
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for j in range(1, m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        masked = ref[i - 1] == MASK
        cost[i][0] = cost[i - 1][0] + (0 if masked else 1)
        for j in range(1, m + 1):
            same = masked or ref[i - 1] == hyp[j - 1]
            cost[i][j] = min(cost[i - 1][j - 1] + (0 if same else 1),
                             cost[i - 1][j] + (0 if masked else 1),
                             cost[i][j - 1] + 1)
    ops = []
    i, j = n, m
    while i or j:
        if i and j:
            masked = ref[i - 1] == MASK
            same = masked or ref[i - 1] == hyp[j - 1]
            if cost[i][j] == cost[i - 1][j - 1] + (0 if same else 1):
                ops.append((OK if same else SUB, ref[i - 1], hyp[j - 1]))
                i, j = i - 1, j - 1
                continue
        if i and cost[i][j] == cost[i - 1][j] + (0 if ref[i - 1] == MASK else 1):
            ops.append((OK if ref[i - 1] == MASK else DEL, ref[i - 1], None))
            i -= 1
            continue
        ops.append((INS, None, hyp[j - 1]))
        j -= 1
    ops.reverse()
    return Alignment(ops)


def corpus_wer(alignments: list[Alignment]) -> float | None:
    words = sum(a.ref_words for a in alignments)
    if not words:
        return None
    return sum(a.errors for a in alignments) / words

