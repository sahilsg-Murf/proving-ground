"""Reference transcripts for word error rate.

References come from machines, never from a person and never from Claude transcribing
audio: teacher models write candidates, an audio judge scores them, and each row is kept,
fixed, masked or dropped. Synthetic clips rendered from known text add exact answers.
This package wraps the internal pipeline and enforces the rules around it.
"""

from .model import MASK, Reference, RefsMeta, load_refs
from .pipeline import TeacherPlan, plan_teachers

__all__ = ["MASK", "Reference", "RefsMeta", "load_refs", "TeacherPlan", "plan_teachers"]
