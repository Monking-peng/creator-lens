import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from creator_lens.intelligence import GroundedAnswerer, retrieve_claims
from creator_lens.repository import Repository
from creator_lens.retrieval_evidence import transcript_evidence_rows
from creator_lens.semantic_retrieval import SemanticEmbedder


class AgentState(TypedDict, total=False):
    project_id: str
    question: str
    ranked_evidence: list
    answer: str
    generated_by: str
    limitations: list[str]
    confidence: float
    trace: list[dict[str, Any]]


class CreatorKnowledgeAgent:
    """Judgment workflow: retrieve, synthesize, then verify citation grounding."""

    def __init__(
        self,
        repository: Repository,
        answerer: GroundedAnswerer,
        embedder: SemanticEmbedder,
    ) -> None:
        self.repository = repository
        self.answerer = answerer
        self.embedder = embedder
        graph = StateGraph(AgentState)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("synthesize", self._synthesize)
        graph.add_node("verify_citations", self._verify_citations)
        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "synthesize")
        graph.add_edge("synthesize", "verify_citations")
        graph.add_edge("verify_citations", END)
        self.graph = graph.compile()

    async def ask(self, project_id: str, question: str) -> AgentState:
        return await self.graph.ainvoke(
            {"project_id": project_id, "question": question, "trace": []}
        )

    async def _retrieve(self, state: AgentState) -> AgentState:
        claim_rows = await self.repository.list_claim_rows(state["project_id"])
        videos = await self.repository.list_videos(state["project_id"])
        transcript_rows = transcript_evidence_rows(videos)
        rows = [*claim_rows, *transcript_rows]
        query_embedding = await self.embedder.embed_query(state["question"])
        ranked = retrieve_claims(
            state["question"], rows, limit=8, query_embedding=query_embedding
        )
        embedded_candidates = sum(bool(claim.embedding) for claim, _ in rows)
        return {
            "ranked_evidence": ranked,
            "trace": [
                *state.get("trace", []),
                {
                    "node": "retrieve",
                    "mode": "hybrid_embedding" if query_embedding else "keyword_fallback",
                    "candidates": len(rows),
                    "claim_candidates": len(claim_rows),
                    "transcript_candidates": len(transcript_rows),
                    "embedded_candidates": embedded_candidates,
                    "selected": len(ranked),
                },
            ],
        }

    async def _synthesize(self, state: AgentState) -> AgentState:
        answer, generated_by, limitations = await self.answerer.answer(
            state["question"], state.get("ranked_evidence", [])
        )
        return {
            "answer": answer,
            "generated_by": generated_by,
            "limitations": limitations,
            "trace": [
                *state.get("trace", []),
                {"node": "synthesize", "generator": generated_by},
            ],
        }

    async def _verify_citations(self, state: AgentState) -> AgentState:
        evidence = state.get("ranked_evidence", [])
        answer = state.get("answer", "")
        limitations = list(state.get("limitations", []))
        if not evidence:
            return {
                "answer": answer,
                "limitations": limitations,
                "confidence": 0.0,
                "trace": [
                    *state.get("trace", []),
                    {
                        "node": "verify_citations",
                        "valid_citations": [],
                        "grounding_passed": True,
                        "support_score": 0.0,
                        "confidence": 0.0,
                    },
                ],
            }

        grounding_passed, valid_citations, support_score = _verify_answer_grounding(
            answer, evidence
        )
        generated_by: str | None = None
        if not grounding_passed:
            answer = _extractive_fallback(state.get("question", ""), evidence)
            evidence = evidence[:3]
            valid_citations = set(range(1, len(evidence) + 1))
            support_score = 1.0
            generated_by = "证据核验回退"
            limitations.append("生成回答未通过逐段引用核验，已改用原文观点编排")
        else:
            used_numbers = sorted(valid_citations)
            citation_map = {
                old_number: new_number
                for new_number, old_number in enumerate(used_numbers, start=1)
            }
            evidence = [evidence[number - 1] for number in used_numbers]
            answer = _CITATION.sub(
                lambda match: f"[证据{citation_map[int(match.group(1))]}]",
                answer,
            )
            answer = _PLAIN_EVIDENCE_REF.sub(
                lambda match: f"证据{citation_map[int(match.group(1))]}",
                answer,
            )
            valid_citations = set(range(1, len(evidence) + 1))
        score_values = [item[0] for item in evidence[:3]]
        retrieval_confidence = min(
            1.0, sum(score_values) / max(len(score_values), 1)
        )
        citation_coverage = len(valid_citations) / max(min(len(evidence), 3), 1)
        confidence = min(
            0.96,
            retrieval_confidence * 0.65
            + citation_coverage * 0.2
            + support_score * 0.15,
        )
        result: AgentState = {
            "answer": answer,
            "ranked_evidence": evidence,
            "limitations": limitations,
            "confidence": round(confidence, 3),
            "trace": [
                *state.get("trace", []),
                {
                    "node": "verify_citations",
                    "valid_citations": sorted(valid_citations),
                    "grounding_passed": grounding_passed,
                    "support_score": round(support_score, 3),
                    "fallback": generated_by is not None,
                    "confidence": round(confidence, 3),
                },
            ],
        }
        if generated_by:
            result["generated_by"] = generated_by
        return result


_CITATION = re.compile(r"\[证据(\d+)\]")
_PLAIN_EVIDENCE_REF = re.compile(r"(?<!\[)证据(\d+)(?!\])")
_GENERIC_SUPPORT_TOKENS = {
    "博主",
    "认为",
    "观点",
    "可以",
    "应该",
    "这个",
    "问题",
    "来说",
    "内容",
    "证据",
}


def _verify_answer_grounding(
    answer: str,
    evidence: list,
) -> tuple[bool, set[int], float]:
    """Require valid citations and lexical support for every substantive paragraph.

    This guard intentionally prefers a safe extractive fallback over publishing a
    fluent answer whose citations merely point at an in-range evidence card.
    """

    cited_numbers = [int(value) for value in _CITATION.findall(answer)]
    if not cited_numbers or any(value < 1 or value > len(evidence) for value in cited_numbers):
        return False, set(), 0.0
    plain_reference_numbers = [
        int(value) for value in _PLAIN_EVIDENCE_REF.findall(answer)
    ]
    if any(
        value < 1 or value > len(evidence) or value not in cited_numbers
        for value in plain_reference_numbers
    ):
        return False, set(cited_numbers), 0.0

    support_scores: list[float] = []
    for unit in _answer_support_units(answer):
        if not unit:
            continue
        plain_text = _CITATION.sub("", unit).strip()
        unit_tokens = _support_tokens(plain_text)
        if len(unit_tokens) < 2:
            continue
        unit_citations = [int(value) for value in _CITATION.findall(unit)]
        if not unit_citations and _is_limitation_unit(plain_text):
            continue
        if not unit_citations:
            return False, set(cited_numbers), 0.0
        evidence_text = " ".join(
            f"{evidence[index - 1][1].text} {evidence[index - 1][1].excerpt}"
            for index in unit_citations
        )
        evidence_tokens = _support_tokens(evidence_text)
        overlap = unit_tokens & evidence_tokens
        if len(overlap) < 2:
            return False, set(cited_numbers), 0.0
        score = len(overlap) / max(len(unit_tokens), 1)
        if score < 0.18:
            return False, set(cited_numbers), score
        support_scores.append(score)

    if not support_scores:
        return False, set(cited_numbers), 0.0
    return True, set(cited_numbers), sum(support_scores) / len(support_scores)


def _answer_support_units(answer: str) -> list[str]:
    units: list[str] = []
    for paragraph in (item.strip() for item in re.split(r"\n+", answer)):
        if not paragraph:
            continue
        # Keep a citation written immediately after punctuation attached to the
        # sentence it supports before splitting into independently checked units.
        normalized = re.sub(
            r"([。！？!?；;])(\s*(?:\[证据\d+\]\s*)+)",
            r"\2\1",
            paragraph,
        )
        units.extend(
            item.strip()
            for item in re.split(r"(?<=[。！？!?；;])", normalized)
            if item.strip()
        )
    return units


def _is_limitation_unit(value: str) -> bool:
    return any(
        marker in value
        for marker in (
            "证据不足",
            "证据未",
            "资料不足",
            "资料没有",
            "没有足够",
            "未提及",
            "无法确认",
            "尚不能确认",
            "相关细节不足",
        )
    )


def _support_tokens(value: str) -> set[str]:
    normalized = re.sub(r"\s+", "", value.casefold())
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", normalized))
    tokens = {
        chinese[index : index + 2]
        for index in range(max(len(chinese) - 1, 0))
    }
    tokens.update(re.findall(r"[a-z0-9]{2,}", normalized))
    return {token for token in tokens if token not in _GENERIC_SUPPORT_TOKENS}


def _extractive_fallback(question: str, evidence: list) -> str:
    heading = (
        f"关于“{question}”，档案中能直接确认的观点是："
        if question
        else "档案中能直接确认的观点是："
    )
    lines = [heading]
    for index, (_, claim, _) in enumerate(evidence[:3], start=1):
        lines.append(f"{index}. {claim.text} [证据{index}]")
    return "\n".join(lines)
