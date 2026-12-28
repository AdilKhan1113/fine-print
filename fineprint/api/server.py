"""The local web server: a JSON API and the built web page, for this computer only."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi import Path as InPath
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fineprint.agent.digest import Digest, build_digest
from fineprint.agent.perform import PAYLOAD
from fineprint.agent.runner import NothingToAnswer
from fineprint.agent.state import Decision
from fineprint.agent.view import ChangeView, inbox, view
from fineprint.api.models import (
    AuditRow,
    ChangeDetail,
    DecisionIn,
    Deleted,
    DeleteIn,
    GoogleView,
    Overview,
    Passage,
    PlanChoice,
    PlanIn,
    PlanPatch,
    PlansOut,
    PlanView,
    Progress,
    Question,
    SettingsPatch,
    SettingsView,
    SourceView,
    Total,
    VoiceIn,
)  # fmt: skip
from fineprint.app import App, build_fetcher
from fineprint.google.connect import Feature, GoogleError
from fineprint.google.vault import VaultError
from fineprint.ingest.models import Message
from fineprint.ingest.normalise import dedupe, read_file
from fineprint.llm.base import Meter
from fineprint.llm.factory import build_model
from fineprint.money.amounts import Money
from fineprint.money.periods import BillingPeriod
from fineprint.plans.history import yearly_cost_by_month
from fineprint.plans.registry import Plan, Registry, slug, totals
from fineprint.rag.ask import Answer, ask

log = logging.getLogger(__name__)

MAX_UPLOAD = 200 * 1024 * 1024
MAX_JSON = 1024 * 1024
ActionId = Annotated[str, InPath(pattern=r"^\d+-[a-z-]{1,40}$")]


def plan_view(p: Plan) -> PlanView:
    yearly = p.yearly()
    return PlanView(
        id=p.id, provider=p.provider, name=p.name, hint=p.hint, period=p.period, renewal_date=p.renewal_date,
        price=str(p.price) if p.price else None, amount=str(p.price.amount) if p.price else None,
        currency=p.price.currency if p.price else None, yearly=str(yearly.money) if yearly else None,
        yearly_formula=yearly.formula if yearly else None, status=p.status, origin=p.origin,
        confirmed=p.confirmed, needs_review=p.needs_review,
    )  # fmt: skip


class Worker:
    """Processes new mail in one background thread, so the page stays responsive."""

    def __init__(self, app: App) -> None:
        self._app = app
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.progress = Progress(running=False, done=0, total=0, failed=0)

    def start(self) -> None:
        with self._lock:
            if self.progress.running:
                return
            self.progress = Progress(running=True, done=0, total=0, failed=0)
            self._thread = threading.Thread(target=self._run, name="fineprint-worker", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        failed, problem = 0, None
        try:
            failed = self._app.assistant.process_new(self._step)["failed"]
            problem = self._app.assistant.problem
        except Exception:
            log.exception("processing stopped")
            problem = (
                "Reading stopped because of an unexpected error. The terminal has the details."
            )
        self.progress = self.progress.model_copy(
            update={"running": False, "failed": failed, "problem": problem}
        )

    def _step(self, done: int, total: int) -> None:
        self.progress = Progress(running=True, done=done, total=total, failed=0)

    def stop(self) -> None:
        self._app.assistant.stop()
        self.wait()

    def wait(self) -> None:
        if self._thread:
            self._thread.join()


def create_api(app: App, start_worker: bool = True) -> FastAPI:
    store, settings, google = app.store, app.settings, app.google
    registry = Registry(store)
    worker = Worker(app)

    @asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        if start_worker and store.unprocessed():
            worker.start()
        yield

    api = FastAPI(
        title="Fine Print",
        docs_url=None,
        redoc_url=None,
        lifespan=life,
        max_body_size=MAX_JSON,
        # FastAPI can export traces when OTEL_* variables are set. This app must never do that.
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    api.state.worker = worker
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])

    @api.middleware("http")
    async def same_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Another website open in the same browser must not be able to press buttons here."""
        if request.method not in {"GET", "HEAD"}:
            origin = request.headers.get("origin")
            same = origin is None or urlsplit(origin).netloc == request.headers.get("host")
            if not same or request.headers.get("x-fine-print") != "1":
                return JSONResponse({"detail": "This request did not come from Fine Print."}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def get_change(change_id: int) -> dict[str, Any]:
        row = store.change(change_id)
        if row is None:
            raise HTTPException(404, "That change is not here any more.")
        return row

    # --- inbox -------------------------------------------------------------------------------------

    @api.get("/api/overview")
    def overview() -> Overview:
        counted = store.row("SELECT count(*) AS n FROM messages")
        return Overview(
            today=settings.today(), demo=settings.demo_now is not None, model=app.model.name,
            model_choice=store.preference("model", settings.model), messages=counted["n"] if counted else 0,
            attention=sum(c.needs_attention for c in inbox(store, settings.today())),
            totals=[Total(**t) for t in totals(registry.all())], progress=worker.progress,
        )  # fmt: skip

    @api.get("/api/changes")
    def changes() -> list[ChangeView]:
        return inbox(store, settings.today())

    @api.get("/api/changes/{change_id}")
    def change(change_id: int) -> ChangeDetail:
        row = get_change(change_id)
        message = store.message(row["message_id"])
        used = store.row("SELECT usage FROM messages WHERE id = %s", message.id)
        shown = view(row, settings.today())
        return ChangeDetail(
            change=shown, body=message.body, links=message.links, forwarded=message.forwarded_from is not None,
            flags=row["flags"], extraction=row["extraction"], impact=row["impact"], match=row["match"],
            terms=row["terms"], actions=store.actions(change_id),
            plan_choices=[plan_view(p) for i in shown.which_plan if (p := registry.get(i))],
            usage=used["usage"] if used else None,
        )  # fmt: skip

    def answer(change_id: int, decision: Decision) -> ChangeDetail:
        get_change(change_id)
        try:
            app.assistant.answer(change_id, decision)
        except NothingToAnswer as exc:
            raise HTTPException(409, str(exc)) from exc
        return change(change_id)

    @api.post("/api/changes/{change_id}/actions/{action_id}")
    def decide(change_id: int, action_id: ActionId, body: DecisionIn) -> ChangeDetail:
        """Approve (with any edits) or reject exactly one action."""
        if body.payload is not None:
            try:
                PAYLOAD.validate_python(body.payload)
            except ValidationError as exc:
                first = exc.errors()[0]
                raise HTTPException(
                    422, f"{'.'.join(map(str, first['loc'])) or 'action'}: {first['msg']}"
                ) from exc
        return answer(
            change_id, Decision(action_id=action_id, decision=body.decision, payload=body.payload)
        )

    @api.post("/api/changes/{change_id}/plan")
    def choose_plan(change_id: int, body: PlanChoice) -> ChangeDetail:
        return answer(change_id, Decision(plan_id=body.plan_id))

    @api.post("/api/changes/{change_id}/close")
    def close(change_id: int) -> ChangeView:
        get_change(change_id)
        store.run("UPDATE changes SET closed = NOT closed WHERE id = %s", change_id)
        return view(get_change(change_id), settings.today())

    @api.get("/api/actions/{action_id}/file")
    def action_file(action_id: ActionId) -> Response:
        action = store.action(action_id)
        name = (action or {}).get("result") or {}
        path = settings.var_dir / store.schema / str(name.get("file", ""))
        if not action or action["status"] != "done" or not name.get("file") or not path.is_file():
            raise HTTPException(404, "There is no file for this action.")
        kind = "text/calendar" if path.suffix == ".ics" else "message/rfc822"
        return _download(path.read_bytes(), f"fine-print-{path.name}", kind)

    @api.get("/api/source/message")
    def message_source(id: str) -> SourceView:
        row = store.row("SELECT id FROM messages WHERE id = %s", id)
        if row is None:
            raise HTTPException(404, "That email is not here any more.")
        m = store.message(row["id"])
        return SourceView(
            kind="message", title=m.subject, provider=f"{m.sender_name} <{m.sender_email}>",
            day=m.sent_at.astimezone(settings.zone).date(), passages=[Passage(title="", text=m.body)],
        )  # fmt: skip

    @api.get("/api/source/terms/{snapshot_id}")
    def terms_source(snapshot_id: int) -> SourceView:
        row = store.row("SELECT * FROM terms_snapshots WHERE id = %s", snapshot_id)
        if row is None:
            raise HTTPException(404, "Those terms are not here any more.")
        return SourceView(
            kind="terms", title=row["title"], provider=row["domain"],
            day=row["fetched_at"].astimezone(settings.zone).date(), url=row["url"],
            passages=[Passage(title=s["title"], text=s["text"]) for s in row["sections"]],
        )  # fmt: skip

    # --- plans -------------------------------------------------------------------------------------

    @api.get("/api/plans")
    def plans() -> PlansOut:
        every, events = registry.all(), registry.events()
        sums = totals(every)
        history = {
            t["currency"]: yearly_cost_by_month(events, settings.today(), t["currency"])
            for t in sums
        }
        return PlansOut(plans=[plan_view(p) for p in every], totals=[Total(**t) for t in sums],
                        history=history, events=[_event(e) for e in events])  # fmt: skip

    def _price(amount: str, currency: str) -> Money:
        try:
            return Money.of(amount, currency)
        except (ValueError, ArithmeticError) as exc:
            raise HTTPException(422, "That price is not a valid amount.") from exc

    def _period(text: str) -> str:
        try:
            return BillingPeriod.parse(text).name
        except ValueError as exc:
            raise HTTPException(
                422, "Use weekly, monthly, quarterly, yearly, or “every 28 days”."
            ) from exc

    @api.post("/api/plans", status_code=201)
    def add_plan(body: PlanIn) -> PlanView:
        plan = Plan(
            id=slug(body.provider, body.name), provider=body.provider, name=body.name, domain=body.domain.lower() or None,
            hint=body.hint or None, price=_price(body.amount, body.currency), period=_period(body.period),
            renewal_date=body.renewal_date, origin="manual", confirmed=True,
        )  # fmt: skip
        if not plan.id or registry.get(plan.id):
            raise HTTPException(409, "You already have a plan with that name.")
        registry.save(plan)
        registry.record(plan.id, settings.today(), "added by you", None, plan.price, plan.period)
        return plan_view(plan)

    @api.patch("/api/plans/{plan_id}")
    def edit_plan(plan_id: str, body: PlanPatch) -> PlanView:
        plan = registry.get(plan_id)
        if plan is None:
            raise HTTPException(404, "That plan is not here any more.")
        update = body.model_dump(exclude_unset=True, exclude={"amount", "period"})
        if body.amount is not None:
            update["price"] = _price(body.amount, plan.price.currency if plan.price else "AED")
        if body.period is not None:
            update["period"] = _period(body.period)
        new = plan.model_copy(update=update)
        registry.save(new)
        if new.status == "cancelled" and plan.status != "cancelled":
            registry.record(plan.id, settings.today(), "cancelled", None, None, None)
        elif (new.price, new.period, new.status) != (plan.price, plan.period, plan.status):
            registry.record(
                plan.id, settings.today(), "changed by you", None, new.price, new.period
            )
        return plan_view(new)

    @api.delete("/api/plans/{plan_id}", status_code=204)
    def remove_plan(plan_id: str) -> None:
        if not registry.delete(plan_id):
            raise HTTPException(404, "That plan is not here any more.")

    # --- ask and digest ----------------------------------------------------------------------------

    @api.post("/api/ask")
    def ask_question(body: Question) -> Answer:
        return ask(store, app.embedder, app.model, Meter(), body.question)

    def _digest() -> Digest:
        return build_digest(
            inbox(store, settings.today()), totals(registry.all()), settings.today()
        )

    @api.get("/api/digest")
    def digest() -> Digest:
        return _digest()

    @api.get("/api/digest.eml")
    def digest_file() -> Response:
        """An unsent email with no recipient. It opens in the user's own mail app."""
        text = _digest()
        draft = EmailMessage(policy=SMTP)
        draft["Subject"] = text.title
        draft["X-Unsent"] = "1"
        draft.set_content(text.as_text())
        return _download(draft.as_bytes(), "fine-print-digest.eml", "message/rfc822")

    # --- mail in -----------------------------------------------------------------------------------

    def take_in(messages: list[Message]) -> dict[str, int]:
        unique, repeated = dedupe(iter(messages))
        added = store.add_messages(unique)
        if added:
            worker.start()
        return {"read": len(messages), "added": added, "repeated": repeated}

    @api.post("/api/process")
    def process() -> Progress:
        """Try the mail that could not be read last time again."""
        worker.start()
        return worker.progress

    @api.post("/api/demo")
    def load_demo() -> dict[str, int]:
        """The synthetic mailbox that ships with the project. It never mixes with real mail."""
        if settings.demo_now is None:
            raise HTTPException(409, "Start Fine Print with --demo to use the demo mailbox.")
        return take_in(list(read_file(settings.data_dir / "demo" / "mailbox.mbox", "demo")))

    @api.post("/api/import", max_body_size=MAX_UPLOAD)
    async def import_file(request: Request, name: str) -> dict[str, int]:
        """The file is the raw request body, so it streams to disk instead of filling memory."""
        suffix = Path(name).suffix.lower()
        if suffix not in {".mbox", ".eml"}:
            raise HTTPException(422, "Choose an .mbox or .eml file.")
        with TemporaryDirectory() as folder:
            path = Path(folder) / f"upload{suffix}"
            with path.open("wb") as out:
                async for part in request.stream():
                    out.write(part)
            messages = await run_in_threadpool(lambda: list(read_file(path, "file")))
        if not messages:
            raise HTTPException(422, "No emails were found in that file.")
        return await run_in_threadpool(take_in, messages)

    # --- settings ----------------------------------------------------------------------------------

    def _google_view() -> GoogleView:
        if google is None:
            return GoogleView(configured=False, granted=[])
        try:
            return GoogleView(configured=google.configured, granted=google.granted())
        except VaultError as exc:
            return GoogleView(configured=False, granted=[], problem=str(exc))

    @api.get("/api/settings")
    def read_settings() -> SettingsView:
        return SettingsView(
            model=store.preference("model", settings.model),
            model_names={"replay": settings.recording, "ollama": settings.ollama_model,
                         "anthropic": settings.anthropic_model},
            anthropic_key=bool(os.environ.get("ANTHROPIC_API_KEY")),
            reminder_days=store.preference("reminder_days", 3), weekend=store.preference("weekend", [5, 6]),
            fetch_terms=store.preference("fetch_terms", True), voice=VoiceIn(**store.preference("voice", {})),
            google=_google_view(), timezone=settings.timezone,
        )  # fmt: skip

    @api.patch("/api/settings")
    def change_settings(body: SettingsPatch) -> SettingsView:
        wanted = body.model_dump(exclude_none=True)
        if "model" in wanted:
            if body.model == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
                raise HTTPException(
                    422,
                    "Set ANTHROPIC_API_KEY before you start Fine Print to use the hosted model.",
                )
            app.assistant.deps.model = build_model(
                settings.model_copy(update={"model": body.model})
            )
        if "fetch_terms" in wanted:
            app.assistant.deps.fetcher = build_fetcher(settings, bool(body.fetch_terms))
        for name, value in wanted.items():
            store.set_preference(name, value)
        return read_settings()

    @api.get("/api/audit")
    def audit() -> list[AuditRow]:
        found = store.rows("SELECT at, event, detail FROM audit_log ORDER BY id DESC LIMIT 200")
        return [AuditRow(**r) for r in found]

    @api.post("/api/google/{feature}")
    def google_connect(feature: Feature) -> GoogleView:
        if google is None:
            raise HTTPException(409, "Google sign-in is not available here.")
        try:
            google.connect(feature)
        except (GoogleError, VaultError) as exc:
            raise HTTPException(409, str(exc)) from exc
        store.audit("google_permission_added", {"feature": feature}, settings.now())
        return _google_view()

    @api.post("/api/google-sync")
    def google_sync() -> dict[str, int]:
        if google is None:
            raise HTTPException(409, "Google sign-in is not available here.")
        try:
            return take_in(list(google.messages()))
        except (GoogleError, VaultError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @api.get("/api/export")
    def export() -> Response:
        data = json.dumps(store.export(), indent=1, ensure_ascii=False).encode()
        return _download(data, "fine-print-export.json", "application/json")

    @api.post("/api/delete")
    def delete(body: DeleteIn) -> Deleted:
        worker.stop()
        gone = app.forget_everything()
        app.assistant.deps.model = build_model(settings)
        return Deleted(**asdict(gone))

    if settings.web_dir.is_dir():
        api.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return api


def _event(e: dict[str, Any]) -> dict[str, Any]:
    price = str(Money(e["price_minor"], e["currency"])) if e["price_minor"] is not None else None
    return {"plan_id": e["plan_id"], "day": e["day"], "kind": e["kind"], "price": price, "period": e["period"],
            "message_id": e["message_id"]}  # fmt: skip


def _download(data: bytes, name: str, kind: str) -> Response:
    return Response(
        data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
