"""The audio LLM judge for TTS errors (T1, T2, T4, M5).

One fixed prompt and one output schema. Every response is validated; an invalid one is
retried, then counted as invalid and left out of the error counts. The judge runs as an
external command (``--judge-cmd`` or ``PG_JUDGE_CMD``) that reads one JSON job on stdin
and writes one JSON response on stdout. Claude is never the judge: the judge must be an
audio-capable model outside the vendors under test.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

PROMPT_VERSION = "tts-judge@1"
PROMPT = """You are checking one text-to-speech clip for errors. You are given the audio and
the exact text the speech engine was sent. Listen to the whole clip.

Answer only with JSON matching the schema. Set "error" to true if any of these happened:
- mispronunciation: a word, name, brand or acronym said wrongly;
- number_reading: an amount, date, phone number or ordinal read wrongly (for example
  ₹1,25,000 must be read as one lakh twenty-five thousand);
- skipped_or_added: a word left out, repeated or added;
- wrong_language_or_script: a word spoken in the wrong language or accent for the text;
- glitch: noise, a cut, distortion or silence in the middle.
If there is an error, give the single most important type, the words affected (as they
appear in the text) and a short note. Do not judge naturalness, voice or speed."""

ERROR_TYPES = ("mispronunciation", "number_reading", "skipped_or_added",
               "wrong_language_or_script", "glitch")
SCHEMA = {
    "type": "object",
    "required": ["error", "type", "words", "note"],
    "additionalProperties": False,
    "properties": {
        "error": {"type": "boolean"},
        "type": {"enum": [*ERROR_TYPES, None]},
        "words": {"type": "array", "items": {"type": "string"}},
        "note": {"type": "string", "maxLength": 300},
    },
}
TYPE_LABELS = {"mispronunciation": "Mispronunciation", "number_reading": "Number reading",
               "skipped_or_added": "Skipped words", "wrong_language_or_script":
               "Wrong language or script", "glitch": "Audio glitch"}


class JudgeError(Exception):
    pass


def validate(resp) -> dict:
    """Check a judge response against SCHEMA; raise JudgeError with the reason."""
    if not isinstance(resp, dict):
        raise JudgeError("response is not a JSON object")
    missing = [k for k in SCHEMA["required"] if k not in resp]
    if missing:
        raise JudgeError(f"missing {', '.join(missing)}")
    extra = set(resp) - set(SCHEMA["properties"])
    if extra:
        raise JudgeError(f"unexpected {', '.join(sorted(extra))}")
    if not isinstance(resp["error"], bool):
        raise JudgeError("error must be true or false")
    if resp["type"] not in (*ERROR_TYPES, None):
        raise JudgeError(f"unknown type {resp['type']!r}")
    if resp["error"] and resp["type"] is None:
        raise JudgeError("an error needs a type")
    if not resp["error"] and resp["type"] is not None:
        raise JudgeError("type given without an error")
    if not isinstance(resp["words"], list) or not all(isinstance(w, str) for w in resp["words"]):
        raise JudgeError("words must be a list of strings")
    if not isinstance(resp["note"], str) or len(resp["note"]) > 300:
        raise JudgeError("note must be a string of at most 300 characters")
    return resp


def vendor_of(model_id: str) -> str:
    return model_id.split(":", 1)[0].strip().lower()


class CommandJudge:
    def __init__(self, model: str, cmd: str | None = None, timeout: int = 120):
        self.model = model
        self.cmd = cmd or os.environ.get("PG_JUDGE_CMD")
        if not self.cmd:
            raise JudgeError("no judge: pass --judge-cmd or set PG_JUDGE_CMD")
        self.timeout = timeout

    def ask(self, audio: Path, text: str, key: str) -> object:
        job = {"model": self.model, "prompt": PROMPT, "prompt_version": PROMPT_VERSION,
               "schema": SCHEMA, "text": text, "audio": str(audio)}
        proc = subprocess.run(shlex.split(self.cmd), input=json.dumps(job, ensure_ascii=False),
                              text=True, capture_output=True, timeout=self.timeout, check=False)
        if proc.returncode != 0:
            raise JudgeError(f"judge command failed ({proc.returncode})")
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return proc.stdout


class ReplayJudge:
    """Scripted responses keyed by '<vendor>|<item id>' (or a clip name); a list cycles
    through repeats. Anything not listed is judged clean."""

    def __init__(self, path: Path, model: str = "replay:judge"):
        self.model = model
        self.responses: dict[str, list] = {}
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                r = row["responses"] if "responses" in row else [row["response"]]
                self.responses[row["key"]] = r
        self.calls: dict[str, int] = {}

    def ask(self, audio: Path, text: str, key: str) -> object:
        options = self.responses.get(key)
        if not options:
            return {"error": False, "type": None, "words": [], "note": ""}
        n = self.calls.get(key, 0)
        self.calls[key] = n + 1
        return options[n % len(options)]


@dataclass
class Verdict:
    error: bool | None  # None: no valid response
    type: str | None
    words: list[str]
    note: str
    agree: bool  # all repeats gave the same error flag
    invalid: int  # responses that failed validation


def judge_clip(judge, audio: Path, text: str, key: str, repeats: int = 1,
               retries: int = 2) -> Verdict:
    answers, invalid = [], 0
    for _ in range(repeats):
        for _attempt in range(retries + 1):
            try:
                answers.append(validate(judge.ask(audio, text, key)))
                break
            except JudgeError:
                invalid += 1
    if not answers:
        return Verdict(None, None, [], "", False, invalid)
    flags = [a["error"] for a in answers]
    error = sum(flags) * 2 > len(flags)  # majority; a tie counts as no error
    first = next((a for a in answers if a["error"] == error), answers[0])
    return Verdict(error, first["type"], first["words"], first["note"],
                   len(set(flags)) == 1 and len(answers) == repeats, invalid)


def calibrate(judge, gold: list[dict], root: Path) -> dict:
    """Precision and recall of the judge on a labelled gold set (rows: clip, text, error)."""
    tp = fp = fn = tn = invalid = 0
    for row in gold:
        v = judge_clip(judge, Path(root) / row["clip"], row["text"], row["clip"])
        if v.error is None:
            invalid += 1
            continue
        if v.error and row["error"]:
            tp += 1
        elif v.error:
            fp += 1
        elif row["error"]:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {"judge": judge.model, "prompt_version": PROMPT_VERSION, "clips": len(gold),
            "tp": tp, "fp": fp, "fn": fn, "tn": tn, "invalid": invalid,
            "precision": precision, "recall": recall}


GATE = {"precision": 0.80, "recall": 0.60}


def calibration_ok(cal: dict | None, judge_model: str) -> tuple[bool, str]:
    if not cal:
        return False, "the judge has no calibration on the gold set"
    if cal.get("judge") != judge_model or cal.get("prompt_version") != PROMPT_VERSION:
        return False, "the calibration was for another judge model or prompt"
    p, r = cal.get("precision"), cal.get("recall")
    if p is None or r is None or p < GATE["precision"] or r < GATE["recall"]:
        return False, (f"the judge is below the gate (precision ≥ {GATE['precision']:.0%}, "
                       f"recall ≥ {GATE['recall']:.0%})")
    return True, ""
