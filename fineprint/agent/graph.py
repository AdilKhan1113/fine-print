"""The assistant as a LangGraph graph: one run per email.

    screen → classify → extract → verify → match_plan → diff_terms → assess → propose → approval ⇄ perform

The graph stops at ``approval`` and stays stopped, in PostgreSQL, until the user answers. Each answer
resumes the same run for one item. Nothing before that point has any effect outside the database.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from fineprint.actions.drafts import Voice
from fineprint.agent.assess import Impact, assess
from fineprint.agent.perform import PAYLOAD, NotApproved, Performer
from fineprint.agent.propose import propose
from fineprint.agent.state import Decision, State
from fineprint.classify.models import NOTICES, RELEVANT, Label
from fineprint.db.store import Store
from fineprint.extract.models import Extraction
from fineprint.extract.service import (
    Prepared,
    classify,
    finish_extraction,
    prepare,
    raw_claims,
    terms_link,
)
from fineprint.extract.verify import Claim, Claims
from fineprint.llm.base import Meter, Model, ModelError, Usage
from fineprint.money.dates import SATURDAY_SUNDAY
from fineprint.plans.registry import NOT_LISTED, Match, Plan, Registry, match_plan
from fineprint.terms.fetch import Fetcher
from fineprint.terms.service import review_terms

Graph = CompiledStateGraph[State, None, State, State]

log = logging.getLogger(__name__)


@dataclass
class Deps:
    store: Store
    model: Model
    fetcher: Fetcher
    performer: Performer
    now: Callable[[], datetime]
    zone: ZoneInfo
    max_calls: int = 6
    max_tokens: int = 40_000
    max_seconds: float = 600.0

    @property
    def registry(self) -> Registry:
        return Registry(self.store)

    def prepared(self, state: State) -> Prepared:
        weekend = frozenset(self.store.preference("weekend", sorted(SATURDAY_SUNDAY)))
        return prepare(self.store.message(state["message_id"]), self.zone, weekend)

    def meter(self, state: State) -> Meter:
        """Continue the message's running total, so the limits hold across every node."""
        spent = [Usage(**u) for u in state.get("usage", [])]
        return Meter(
            self.max_calls, self.max_tokens, self.max_seconds, spent, state.get("fetches", 0)
        )

    def plan(self, state: State) -> Plan | None:
        plan_id = state.get("plan_id")
        return self.registry.get(plan_id) if plan_id else None

    def voice(self) -> Voice:
        return Voice(**self.store.preference("voice", {}))


def _spent(meter: Meter) -> State:
    return {"usage": [u.__dict__ for u in meter.calls], "fetches": meter.fetches}


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver[Any]) -> Graph:
    store = deps.store

    def screen(state: State) -> State:
        flags = deps.prepared(state).flags
        if flags:
            store.audit(
                "injection_flagged",
                {"message": state["message_id"], "count": len(flags)},
                deps.now(),
            )
        return {"flags": [f.__dict__ for f in flags]}

    def classify_node(state: State) -> State:
        meter = deps.meter(state)
        prepared = deps.prepared(state)
        got = classify(prepared, deps.registry.domains(), deps.model, meter)
        store.save_classification(state["message_id"], got, prepared.flags)
        return {"classification": got.model_dump(mode="json"), **_spent(meter)}

    def after_classify(state: State) -> Literal["extract", "finish"]:
        return "extract" if Label(state["classification"]["label"]) in RELEVANT else "finish"

    def extract_node(state: State) -> State:
        meter = deps.meter(state)
        label = Label(state["classification"]["label"])
        error = None
        claims: Claims = {}
        try:
            claims = raw_claims(deps.prepared(state), label, deps.model, meter)
        except ModelError as exc:
            error = str(exc)
        plain = {name: [(c.value, c.line) for c in found] for name, found in claims.items()}
        return {"claims": plain, "extract_error": error, **_spent(meter)}

    def verify_node(state: State) -> State:
        """Every value passes the deterministic verifier here. Nothing later reads the raw claims."""
        label = Label(state["classification"]["label"])
        claims: Claims = {
            name: [Claim(v, n) for v, n in found] for name, found in state["claims"].items()
        }
        checked = finish_extraction(deps.prepared(state), label, claims, state.get("extract_error"))
        return {"extraction": checked.model_dump(mode="json")}

    def match_node(state: State) -> State:
        message = store.message(state["message_id"])
        ex = Extraction.model_validate(state["extraction"])
        match = match_plan(message, ex, deps.registry.all())
        plan_id = deps.registry.learn(message, ex, match)
        return {"match": match.model_dump(), "plan_id": plan_id or match.plan_id}

    def terms_node(state: State) -> State:
        message = store.message(state["message_id"])
        label = Label(state["classification"]["label"])
        link = terms_link(message)
        if link is None or message.origin_domain not in deps.registry.domains():
            return {"terms": None}
        meter = deps.meter(state)
        result = review_terms(
            store, deps.fetcher, deps.model, meter, url=link.url, domain=message.origin_domain,
            message_id=message.id, at=message.sent_at, explain=label in NOTICES,
        )  # fmt: skip
        return {"terms": result.model_dump(mode="json"), **_spent(meter)}

    def after_terms(state: State) -> Literal["assess", "finish"]:
        return "assess" if Label(state["classification"]["label"]) in NOTICES else "finish"

    def assess_node(state: State) -> State:
        ex = Extraction.model_validate(state["extraction"])
        plan = deps.plan(state)
        impact = assess(ex, plan)
        change_id = store.save_change(
            {
                "message_id": state["message_id"],
                "plan_id": state.get("plan_id"),
                "match": state["match"],
                "label": state["classification"]["label"],
                "extraction": state["extraction"],
                "impact": impact.model_dump(mode="json"),
                "act_by": impact.act_by,
                "key_date": impact.key_date,
                "terms": state.get("terms"),
            }
        )
        return {"impact": impact.model_dump(mode="json"), "change_id": change_id}

    def propose_node(state: State) -> State:
        plan = deps.plan(state)
        found = propose(
            store.message(state["message_id"]),
            Extraction.model_validate(state["extraction"]),
            Impact.model_validate(state["impact"]),
            plan,
            deps.now().astimezone(deps.zone).date(),
            int(store.preference("reminder_days", 3)),
            deps.voice(),
        )
        for p in found:
            action_id = f"{state['change_id']}-{p.payload.kind.replace('_', '-')}"
            store.add_action(
                action_id,
                state["change_id"],
                p.payload.kind,
                p.payload.model_dump(mode="json"),
                p.why,
            )
        return {}

    def approval(state: State) -> Command[Literal["perform", "assess", "approval", "finish"]]:
        """Pause for the user. Everything above ``interrupt`` re-runs on resume, so it only reads."""
        question = state["match"]["candidates"] if state["match"]["status"] == "ambiguous" else []
        pending = [a["id"] for a in store.actions(state["change_id"]) if a["status"] == "pending"]
        if not question and not pending:
            return Command(goto="finish")
        answer: Decision = interrupt(
            {"which_plan": question, "actions": pending}, response_schema=Decision
        )
        if answer.plan_id is not None:
            if answer.plan_id not in [*question, NOT_LISTED]:
                return Command(goto="approval")
            chosen = None if answer.plan_id == NOT_LISTED else answer.plan_id
            match = Match(status="confirmed", plan_id=chosen, reason="you told us")
            return Command(goto="assess", update={"match": match.model_dump(), "plan_id": chosen})
        action_id = answer.action_id or ""
        action = store.action(action_id)
        if action_id not in pending or action is None:
            return Command(goto="approval")
        payload = PAYLOAD.validate_python(answer.payload or action["payload"])
        if payload.kind != action["kind"]:
            return Command(goto="approval")
        approved = answer.decision == "approve"
        recorded = store.decide_action(
            action_id, approved, payload.model_dump(mode="json"), deps.now()
        )
        if approved and recorded:
            return Command(goto="perform", update={"approved_action": action_id})
        return Command(goto="approval")

    def perform(state: State) -> State:
        if action_id := state.get("approved_action"):
            try:
                deps.performer.perform(action_id)
            except NotApproved:
                raise
            except Exception:  # recorded as failed; the other suggestions must stay answerable
                log.exception("an approved action could not be completed")
        return {"approved_action": None}

    def finish(state: State) -> State:
        return {}

    graph = StateGraph(State)
    graph.add_node("screen", screen)
    graph.add_node("classify", classify_node)
    graph.add_node("extract", extract_node)
    graph.add_node("verify", verify_node)
    graph.add_node("match_plan", match_node)
    graph.add_node("diff_terms", terms_node)
    graph.add_node("assess", assess_node)
    graph.add_node("propose", propose_node)
    graph.add_node("approval", approval)
    graph.add_node("perform", perform)
    graph.add_node("finish", finish)
    graph.add_edge(START, "screen")
    graph.add_edge("screen", "classify")
    graph.add_conditional_edges("classify", after_classify)
    graph.add_edge("extract", "verify")
    graph.add_edge("verify", "match_plan")
    graph.add_edge("match_plan", "diff_terms")
    graph.add_conditional_edges("diff_terms", after_terms)
    graph.add_edge("assess", "propose")
    graph.add_edge("propose", "approval")
    graph.add_edge("perform", "approval")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
