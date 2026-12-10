# Layer C — Five-Role LangGraph Workflow & Model Integration

## 1. Workflow Graph & Roles

[workflow.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/workflow.py) coordinates the five roles defined in [agents.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/agents.py) over a shared `WorkflowState`:

```text
START
  -> 1. question_understanding (Deterministic / Qwen3 4B + Pydantic guardrails)
        |-- [causal question] -------------------> 5. answer_generation (UNSUPPORTED_REQUEST)
        '-- [non-causal] ------------------------> 2. semantic_reasoning (Neo4j + fallback)
                                                        |
                                                        v
                                                   3. query_planning (Typed Plan)
                                                        |-- [NEEDS_CLARIFICATION / UNSUPPORTED] -> 5. answer_generation
                                                        '-- [READY] --> 4. retrieval_and_validation (PostgreSQL)
                                                                              |-- [TOOL_ERROR & retry <= max_retries] -> retry 4
                                                                              '-- [VALID / NO_DATA / INVALID_RESULT] -> 5. answer_generation
  -> END
```

## 2. Extraction Modes (`Part 13`)

1. `deterministic` — Zero-LLM rule & ontology extractor (100% deterministic, zero network dependency).
2. `qwen3_assisted` — Local Ollama `qwen3:4b` JSON extraction ([llm_client.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/llm_client.py)) with deterministic ambiguity/causal preservation and automatic fallback on timeout/unavailable service.
3. `qwen3_schema` — Schema-constrained Ollama `qwen3:4b` (`LLMExtractedFields.model_json_schema()`) validated by Pydantic + deterministic post-checks.

## 3. Observability & Bounded Recovery

- Every node appends `{node, duration_ms, status, retry_count, tool_invoked, failure_reason}` to `state["trace"]` and logs structured `workflow_trace` events.
- Only `TOOL_ERROR` triggers a bounded retry (`max_retries=1`); `NO_DATA`, `NEEDS_CLARIFICATION`, `INVALID_RESULT`, and `UNSUPPORTED_REQUEST` never retry.
