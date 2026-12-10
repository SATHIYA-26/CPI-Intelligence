"""Layer C Five-Role LangGraph workflow with shared state, routing, bounded retries, and traces."""

from __future__ import annotations

import logging
import time
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from neo4j import Driver
from sqlalchemy.engine import Engine

from backend.agents import (
    ExtractionMode,
    role_answer_generation,
    role_query_planning,
    role_question_understanding,
    role_retrieval_and_validation,
    role_semantic_reasoning,
)
from backend.evidence import EvidenceBundle, QueryPlan, QuestionRequirements, SystemStatus
from backend.llm_client import OllamaQwenClient
from backend.ontology_models import CPIModelOntology, load_and_validate_ontology
from backend.semantic import SemanticContext, SemanticResolver

logger = logging.getLogger("cpi_intelligence.workflow")


class WorkflowState(TypedDict, total=False):
    """Shared typed state passed across the five LangGraph nodes."""

    question: str
    clarification_context: Optional[dict[str, Any]]
    extraction_mode: ExtractionMode
    requirements: Optional[QuestionRequirements]
    semantic_context: Optional[SemanticContext]
    query_plan: Optional[QueryPlan]
    evidence_bundle: Optional[EvidenceBundle]
    status: SystemStatus
    final_answer: str
    clarification_question: Optional[str]
    clarification_options: list[str]
    retry_count: int
    max_retries: int
    error_message: Optional[str]
    trace: list[dict[str, Any]]


def _record_trace(
    state: WorkflowState,
    node: str,
    started: float,
    status: str,
    tool_invoked: Optional[str] = None,
    failure_reason: Optional[str] = None,
) -> list[dict[str, Any]]:
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    entry = {
        "node": node,
        "duration_ms": elapsed_ms,
        "status": status,
        "retry_count": state.get("retry_count", 0),
        "tool_invoked": tool_invoked,
        "failure_reason": failure_reason,
    }
    logger.info("workflow_trace=%s", entry)
    return list(state.get("trace", [])) + [entry]


class CPIWorkflowRunner:
    """Coordinated 5-role LangGraph execution engine."""

    def __init__(
        self,
        pg_engine: Engine,
        neo4j_driver: Driver | None = None,
        ontology: CPIModelOntology | None = None,
        llm_client: OllamaQwenClient | None = None,
        max_retries: int = 1,
    ) -> None:
        self.pg_engine = pg_engine
        self.ontology = ontology or load_and_validate_ontology()
        self.resolver = SemanticResolver(ontology=self.ontology, driver=neo4j_driver, pg_engine=pg_engine)
        self.llm_client = llm_client
        self.max_retries = max_retries
        self.graph = self._compile_graph()

    def _node_question_understanding(self, state: WorkflowState) -> dict[str, Any]:
        t0 = time.perf_counter()
        mode: ExtractionMode = state.get("extraction_mode", "deterministic")
        req = role_question_understanding(
            question=state["question"],
            mode=mode,
            ontology=self.ontology,
            llm_client=self.llm_client,
            clarification_context=state.get("clarification_context"),
        )
        status = SystemStatus.UNSUPPORTED_REQUEST if req.is_causal_question else SystemStatus.VALID
        return {
            "requirements": req,
            "status": status,
            "trace": _record_trace(state, "question_understanding", t0, status.value),
        }

    def _node_semantic_reasoning(self, state: WorkflowState) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = state["requirements"]
        assert req is not None
        sem = role_semantic_reasoning(req, self.resolver)
        return {
            "semantic_context": sem,
            "trace": _record_trace(
                state,
                "semantic_reasoning",
                t0,
                sem.semantic_status,
                tool_invoked=sem.backend_used,
            ),
        }

    def _node_query_planning(self, state: WorkflowState) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = state["requirements"]
        sem = state["semantic_context"]
        assert req is not None and sem is not None
        plan = role_query_planning(req, sem)

        if plan.plan_status == "NEEDS_CLARIFICATION":
            next_status = SystemStatus.NEEDS_CLARIFICATION
        elif plan.plan_status == "UNSUPPORTED_REQUEST":
            next_status = SystemStatus.UNSUPPORTED_REQUEST
        elif plan.plan_status == "INVALID_PLAN":
            next_status = SystemStatus.INVALID_RESULT
        else:
            next_status = SystemStatus.VALID

        return {
            "query_plan": plan,
            "status": next_status,
            "clarification_question": plan.clarification_reason,
            "clarification_options": plan.clarification_options,
            "error_message": plan.rejection_reason,
            "trace": _record_trace(
                state,
                "query_planning",
                t0,
                plan.plan_status,
                tool_invoked=plan.function_name,
                failure_reason=plan.rejection_reason,
            ),
        }

    def _node_retrieval_and_validation(self, state: WorkflowState) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = state["requirements"]
        plan = state["query_plan"]
        assert req is not None and plan is not None

        bundle = role_retrieval_and_validation(plan, self.pg_engine, requested_measure=req.measure)
        retries = state.get("retry_count", 0)
        if bundle.status == SystemStatus.TOOL_ERROR:
            retries += 1

        return {
            "evidence_bundle": bundle,
            "status": bundle.status,
            "retry_count": retries,
            "clarification_question": bundle.clarification_question or state.get("clarification_question"),
            "clarification_options": bundle.clarification_options or state.get("clarification_options", []),
            "error_message": bundle.error_message,
            "trace": _record_trace(
                state,
                "retrieval_and_validation",
                t0,
                bundle.status.value,
                tool_invoked=plan.function_name,
                failure_reason=bundle.error_message,
            ),
        }

    def _node_answer_generation(self, state: WorkflowState) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = state["requirements"]
        assert req is not None
        sem = state.get("semantic_context") or SemanticContext(
            semantic_status="UNSUPPORTED_CONCEPT",
            backend_used="ontology_postgres_fallback",
        )
        plan = state.get("query_plan") or QueryPlan(
            operation=req.operation,
            plan_status="UNSUPPORTED_REQUEST",
        )
        bundle = state.get("evidence_bundle")
        status = state.get("status", SystemStatus.INVALID_RESULT)

        answer = role_answer_generation(
            requirements=req,
            semantic=sem,
            plan=plan,
            bundle=bundle,
            status=status,
            clarification_question=state.get("clarification_question"),
            error_message=state.get("error_message"),
        )
        return {
            "final_answer": answer,
            "trace": _record_trace(state, "answer_generation", t0, status.value),
        }

    @staticmethod
    def _route_after_understanding(state: WorkflowState) -> str:
        req = state.get("requirements")
        if req and req.is_causal_question:
            return "answer_generation"
        return "semantic_reasoning"

    @staticmethod
    def _route_after_planning(state: WorkflowState) -> str:
        plan = state.get("query_plan")
        if plan and plan.plan_status == "READY":
            return "retrieval_and_validation"
        return "answer_generation"

    @staticmethod
    def _route_after_retrieval(state: WorkflowState) -> str:
        status = state.get("status")
        retries = state.get("retry_count", 0)
        max_r = state.get("max_retries", 1)
        if status == SystemStatus.TOOL_ERROR and retries <= max_r:
            return "retrieval_and_validation"
        return "answer_generation"

    def _compile_graph(self):
        graph = StateGraph(WorkflowState)
        graph.add_node("question_understanding", self._node_question_understanding)
        graph.add_node("semantic_reasoning", self._node_semantic_reasoning)
        graph.add_node("query_planning", self._node_query_planning)
        graph.add_node("retrieval_and_validation", self._node_retrieval_and_validation)
        graph.add_node("answer_generation", self._node_answer_generation)

        graph.add_edge(START, "question_understanding")
        graph.add_conditional_edges(
            "question_understanding",
            self._route_after_understanding,
            {"semantic_reasoning": "semantic_reasoning", "answer_generation": "answer_generation"},
        )
        graph.add_edge("semantic_reasoning", "query_planning")
        graph.add_conditional_edges(
            "query_planning",
            self._route_after_planning,
            {"retrieval_and_validation": "retrieval_and_validation", "answer_generation": "answer_generation"},
        )
        graph.add_conditional_edges(
            "retrieval_and_validation",
            self._route_after_retrieval,
            {"retrieval_and_validation": "retrieval_and_validation", "answer_generation": "answer_generation"},
        )
        graph.add_edge("answer_generation", END)
        return graph.compile()

    def run(
        self,
        question: str,
        extraction_mode: ExtractionMode = "deterministic",
        clarification_context: dict[str, Any] | None = None,
    ) -> WorkflowState:
        """Execute the 5-role LangGraph workflow and return final WorkflowState."""
        initial_state: WorkflowState = {
            "question": question,
            "clarification_context": clarification_context,
            "extraction_mode": extraction_mode,
            "retry_count": 0,
            "max_retries": self.max_retries,
            "clarification_options": [],
            "trace": [],
        }
        return self.graph.invoke(initial_state)
