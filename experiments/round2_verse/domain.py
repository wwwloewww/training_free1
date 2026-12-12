"""Minimal non-programming domain interface; no sealed data is read here."""
from dataclasses import dataclass
from typing import Protocol, Sequence, Mapping

@dataclass(frozen=True)
class TaskView:
    opaque_id: str
    problem: str
    output_contract: str

@dataclass(frozen=True)
class Aggregate:
    n: int
    accuracy: float
    valid_output_rate: float
    mean_calls: float

class ExecutorCapability(Protocol):
    def chat(self, messages: Sequence[Mapping[str, str]]) -> str: ...

class DomainAdapter(Protocol):
    """Trusted implementation in grader process. No raw instance crosses to g.

    public_task exposes problem and output contract, never labels, proofs' reference
    scores, evaluator code, split membership or excluded-task lists.
    grade_private is accessible only to the trusted evaluator.
    optimizer_feedback returns train-only sampled failures and validation aggregates.
    """
    domain_name: str
    frozen_manifest_sha256: str
    evaluator_tree_sha256: str
    def public_task(self, opaque_id: str) -> TaskView: ...
    def execute(self, task: TaskView, executor: ExecutorCapability) -> str: ...
    def grade_private(self, opaque_id: str, answer: str) -> float: ...
    def optimizer_feedback(self, train_failures: Sequence[str], val: Aggregate) -> Mapping: ...
