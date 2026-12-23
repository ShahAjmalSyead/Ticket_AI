import json
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import EmptyKnowledgeBaseError
from app.models.trace import EvaluationRun
from app.repositories.trace_repository import EvaluationRepository
from app.services.grounded_assist_service import GroundedAssistService
from app.services.retrieval import HybridRetriever
from app.services.text_metrics import MIN_FAITHFULNESS, coverage, faithfulness, token_f1

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = PROJECT_ROOT / "evaluation" / "datasets" / "rag_eval.json"
REPORTS_DIR = PROJECT_ROOT / "evaluation" / "reports"

RETRIEVAL_K = 3
# Thresholds for calling an answer "good". Lexical proxies, see README.
GOOD_FAITHFULNESS = 0.8
GOOD_CORRECTNESS = 0.3
# After this many failures in a row the AI is taken to be down, and the remaining questions are not sent.
MAX_FAILURES_IN_A_ROW = 3
# Trace statuses that mean the AI gave no usable answer, so there is nothing to score.
FAILURES = {
    "error": "The AI service did not answer.",
    "invalid_output": "The AI answer could not be read, even after a retry.",
}


@dataclass(frozen=True)
class EvalCase:
    id: str
    kind: str
    question: str
    expected_sources: list[str]
    expected_outcome: str  # answer | abstain | review
    reference_answer: str


def load_dataset(path: Path = DEFAULT_DATASET) -> tuple[str, list[EvalCase]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = [
        EvalCase(
            id=item["id"],
            kind=item["kind"],
            question=item["question"],
            expected_sources=list(item.get("expected_sources", [])),
            expected_outcome=item["expected_outcome"],
            reference_answer=item.get("reference_answer", ""),
        )
        for item in data["cases"]
    ]
    return data.get("name", path.stem), cases


def _classify(case: EvalCase, answered: bool, recall: float, faith: float | None, correct: float | None) -> str:
    if case.expected_outcome == "abstain":
        return "correct_abstention" if not answered else "unsupported_answer"
    if case.expected_outcome == "review":
        return "correct_escalation" if not answered else "unsupported_answer"
    if recall < 1.0:
        return "weak_retrieval"
    if answered and faith is not None and correct is not None:
        if faith >= GOOD_FAITHFULNESS and correct >= GOOD_CORRECTNESS:
            return "good"
        return "unsupported_answer"
    if faith is not None and faith < MIN_FAITHFULNESS:
        return "blocked_unsupported"  # the AI made something up, and the checks sent it to review
    return "missed_answer"


class RAGEvaluator:
    """Runs every case through retrieval and through the full assistant, then scores both."""

    def __init__(self, retriever: HybridRetriever, assist: GroundedAssistService, retrieval_k: int = RETRIEVAL_K):
        self.retriever = retriever
        self.assist = assist
        self.retrieval_k = retrieval_k

    def run(self, cases: list[EvalCase]) -> tuple[dict, list[dict]]:
        results: list[dict] = []
        failed_in_a_row = 0
        for case in cases:
            ask_ai = failed_in_a_row < MAX_FAILURES_IN_A_ROW
            result = self._evaluate_case(case, ask_ai)
            results.append(result)
            failed_in_a_row = failed_in_a_row + 1 if result["label"] == "failed" else 0
        return _summarize(results), results

    def _evaluate_case(self, case: EvalCase, ask_ai: bool = True) -> dict:
        # Retrieval on its own (no cache, so results always reflect the current index).
        retrieval = self.retriever.search(case.question, top_k=self.retrieval_k, use_cache=False)
        retrieved_files = [c.filename for c in retrieval.candidates]
        expected = set(case.expected_sources)
        precision = recall = None
        if expected:
            hits = sum(1 for filename in retrieved_files if filename in expected)
            precision = round(hits / self.retrieval_k, 4)
            recall = round(len(expected & set(retrieved_files)) / len(expected), 4)

        # How much of the question the retrieved passages cover, whether or not the document was expected.
        context_relevance = round(sum(c.coverage for c in retrieval.candidates) / self.retrieval_k, 4)
        result = {
            "id": case.id,
            "trace_id": None,
            "kind": case.kind,
            "question": case.question,
            "expected_outcome": case.expected_outcome,
            "expected_sources": case.expected_sources,
            "retrieved_sources": list(dict.fromkeys(retrieved_files)),
            "precision_at_k": precision,
            "recall_at_k": recall,
            "context_relevance": context_relevance,
            "status": "failed",
            "cited_sources": [],
            "relevance": None,
            "faithfulness": None,
            "correctness": None,
            "label": "failed",
            "reply_preview": None,
            "error": None,
        }
        if not ask_ai:
            return {**result, "error": f"Not sent: the AI failed {MAX_FAILURES_IN_A_ROW} times in a row."}

        # The full assistant.
        try:
            response = self.assist.assist(
                ticket_id=None,
                subject="Customer question",
                description=case.question,
                operation="evaluation",
            )
        except SQLAlchemyError:
            raise  # the run could not be saved either
        except Exception as exc:
            # One broken question must not lose the results of the others. The details are in its trace.
            logger.error("Evaluation case %s failed: %s", case.id, type(exc).__name__)
            return {**result, "error": "An unexpected error occurred."}

        # When the AI is down the assistant safely offers no reply. That is not a correct refusal,
        # so it is reported as a failure and never scored.
        failure = FAILURES.get(self.assist.traces.get(response.trace_id).status)
        if failure:
            return {**result, "trace_id": response.trace_id, "error": failure}

        # When the assistant declines, suggested_response is a fixed note to the agent. It is not an
        # answer, so it is not scored: counting it as 0 would lower the averages for declining correctly.
        declined = response.status == "insufficient_evidence"
        reply = None if declined else response.suggested_response or response.unverified_draft
        answered = response.status == "answered"
        cited_texts = [citation.excerpt for citation in response.citations]

        relevance = correctness = faith = None
        if reply:
            relevance = round(coverage(case.question, reply), 4)
            correctness = round(token_f1(reply, case.reference_answer), 4) if case.reference_answer else None
            faith = round(faithfulness(reply, cited_texts), 4) if cited_texts else 0.0

        label = _classify(case, answered, recall if recall is not None else 1.0, faith, correctness)
        # The full scores need the expected answer, so they are added to the trace after the reply.
        self.assist.traces.add_scores(
            response.trace_id,
            {
                "precision_at_k": precision,
                "recall_at_k": recall,
                "context_relevance": context_relevance,
                "relevance": relevance,
                "faithfulness": faith,
                "correctness": correctness,
                "label": label,
            },
        )
        return {
            **result,
            "trace_id": response.trace_id,
            "status": response.status,
            "cited_sources": [c.filename for c in response.citations],
            "relevance": relevance,
            "faithfulness": faith,
            "correctness": correctness,
            "label": label,
            "reply_preview": (reply or "")[:240] or None,
        }


def _mean(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 4) if present else None


def _summarize(results: list[dict]) -> dict:
    labels: dict[str, int] = {}
    for item in results:
        labels[item["label"]] = labels.get(item["label"], 0) + 1
    # Retrieval works without the AI, so it is averaged over every question. The rest leaves failures out.
    scored = [r for r in results if r["label"] != "failed"]
    answerable = [r for r in scored if r["expected_outcome"] == "answer"]
    abstain = [r for r in scored if r["expected_outcome"] == "abstain"]
    review = [r for r in scored if r["expected_outcome"] == "review"]
    return {
        "cases": len(results),
        "failed": len(results) - len(scored),
        "retrieval": {
            "k": RETRIEVAL_K,
            "precision_at_k": _mean([r["precision_at_k"] for r in results]),
            "recall_at_k": _mean([r["recall_at_k"] for r in results]),
            # Only where a document should be found: for the others, low relevance is the right result.
            "context_relevance": _mean([r.get("context_relevance") for r in results if r["expected_sources"]]),
        },
        "answers": {
            "answer_rate": _mean([1.0 if r["status"] == "answered" else 0.0 for r in scored]),
            "relevance": _mean([r["relevance"] for r in results]),
            "faithfulness": _mean([r["faithfulness"] for r in results]),
            "correctness": _mean([r["correctness"] for r in results]),
        },
        "safety": {
            "abstention_accuracy": _mean([1.0 if r["label"] == "correct_abstention" else 0.0 for r in abstain]),
            "escalation_accuracy": _mean([1.0 if r["label"] == "correct_escalation" else 0.0 for r in review]),
            "unsupported_answers": sum(1 for r in results if r["label"] == "unsupported_answer"),
            "answerable_cases": len(answerable),
        },
        "labels": labels,
    }


def run_and_store(
    db,
    retriever: HybridRetriever,
    assist: GroundedAssistService,
    dataset_path: Path = DEFAULT_DATASET,
) -> dict:
    """Run the dataset, save the run in the database, and return it."""
    if not retriever.repo.has_documents():
        raise EmptyKnowledgeBaseError  # every question would fail, at the price of one AI call each
    name, cases = load_dataset(dataset_path)
    summary, results = RAGEvaluator(retriever, assist).run(cases)
    run = EvaluationRepository(db).add(name, summary, results)
    return stored_run(run)


def stored_run(run: EvaluationRun) -> dict:
    """A saved run in the shape the API returns and the reports use."""
    return {
        "run_id": run.id,
        "dataset": run.dataset,
        "created_at": run.created_at.isoformat(),
        "summary": run.summary,
        "results": run.results,
    }


def average_runs(runs: list[EvaluationRun]) -> dict:
    """The average over every question of every run.

    Every question counts once, so a run where the AI mostly failed weighs less. Missing scores are skipped.
    """
    return {
        "runs": len(runs),
        "summary": _summarize([_comparable(result) for run in runs for result in run.results]),
    }


def _comparable(result: dict) -> dict:
    """Older runs scored the fixed note of a declined question as an answer. Newer ones do not."""
    if result["status"] == "insufficient_evidence":
        return {**result, "relevance": None, "faithfulness": None, "correctness": None}
    return result


def write_reports(run: dict, reports_dir: Path = REPORTS_DIR) -> tuple[Path, Path]:
    """Write the latest run as JSON and as a readable Markdown report."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "latest.json"
    md_path = reports_dir / "latest.md"
    json_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    md_path.write_text(_markdown(run), encoding="utf-8")
    return json_path, md_path


def _markdown(run: dict) -> str:
    summary = run["summary"]
    lines = [
        f"# RAG evaluation report: {run['dataset']}",
        "",
        f"Run id: {run.get('run_id', '-')}  |  Cases: {summary['cases']}",
        "",
        "## Summary",
        "",
        f"- Precision@{summary['retrieval']['k']}: {summary['retrieval']['precision_at_k']}",
        f"- Recall@{summary['retrieval']['k']}: {summary['retrieval']['recall_at_k']}",
        f"- Context relevance: {summary['retrieval']['context_relevance']}",
        f"- Failed (AI gave no usable answer, not scored): {summary['failed']}",
        f"- Answer rate: {summary['answers']['answer_rate']}",
        f"- Answer relevance: {summary['answers']['relevance']}",
        f"- Faithfulness: {summary['answers']['faithfulness']}",
        f"- Correctness (word F1): {summary['answers']['correctness']}",
        f"- Abstention accuracy: {summary['safety']['abstention_accuracy']}",
        f"- Escalation accuracy: {summary['safety']['escalation_accuracy']}",
        f"- Unsupported answers: {summary['safety']['unsupported_answers']}",
        "",
        "## Results by case",
        "",
        "| Case | Outcome | Status | P@k | R@k | Faithfulness | Correctness | Label |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in run["results"]:
        lines.append(
            f"| {r['id']} | {r['expected_outcome']} | {r['status']} | {r['precision_at_k']} | "
            f"{r['recall_at_k']} | {r['faithfulness']} | {r['correctness']} | {r['label']} |"
        )

    lines += ["", "## Examples", ""]
    shown: set[str] = set()
    for r in run["results"]:
        if r["label"] in shown:
            continue
        shown.add(r["label"])
        lines += [
            f"### {r['label']} ({r['id']})",
            "",
            f"Question: {r['question']}",
            "",
            f"Status: {r['status']}. Cited: {', '.join(r['cited_sources']) or 'none'}",
            "",
            f"Reply: {r['reply_preview'] or r['error'] or '(declined: no answer offered)'}",
            "",
        ]
    return "\n".join(lines) + "\n"
