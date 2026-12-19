"""Isolated synthetic sessions. A bearer token grants manager access to one demo."""

import hashlib
import secrets
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.engines.matching import Candidate, Match, rank_creators
from app.models import (
    agent_runs,
    creators,
    deals,
    jobs,
    messages,
    offers,
    pending_actions,
    workspaces,
)
from app.orchestration.acceptance import live_agreement_proposal
from app.orchestration.demo import (
    agreement_proposal,
    campaign,
    candidates,
    current_offer,
    review,
)
from app.orchestration.recovery import WAITING, schedule
from app.orchestration.store import fetch, scoped, transition
from app.schemas.contracts import (
    Activity,
    CampaignTerms,
    IncomingEmail,
    IngestAccepted,
    JobStatus,
    Proposal,
    State,
)
from app.schemas.workflow import (
    Action,
    Approval,
    Confirmation,
    Dashboard,
    DealSummary,
    DealView,
    Decision,
    DemoSession,
    InboxMessage,
    Message,
    Offer,
    Reply,
)
from app.seed import seed
from app.workers.queue import TASK

router = APIRouter(tags=["Simulated workflow"])
Session = Annotated[AsyncSession, Depends(get_session)]


def require_demo(request: Request):
    if not request.app.state.settings.demo_mode:
        raise HTTPException(404, "Demo disabled")


def workspace_id(token):
    return "demo-" + hashlib.sha256(token.encode()).hexdigest()


async def check_access(
    request: Request,
    key: Annotated[
        str | None, Depends(APIKeyHeader(name="X-Demo-Key", auto_error=False))
    ],
):
    require_demo(request)
    settings = request.app.state.settings
    expected = settings.demo_access_key.get_secret_value()
    if settings.render and len(expected.strip()) < 32:
        raise HTTPException(503, "Hosted demo access is not configured")
    if expected and not secrets.compare_digest((key or "").encode(), expected.encode()):
        raise HTTPException(401, "Demo access key required")


@router.post("/demo/sessions", status_code=201, dependencies=[Depends(check_access)])
async def start(session: Session, response: Response) -> DemoSession:
    token = secrets.token_urlsafe(32)
    async with session.begin():
        await session.run_sync(seed, workspace_id(token))
    response.headers["Cache-Control"] = "no-store"
    return DemoSession(access_token=token)


@dataclass
class Scope:
    db: AsyncSession
    workspace: str

    async def get(self, table, key, *, lock=False):
        query = scoped(table, self.workspace).where(table.c.id == key)
        row = await fetch(self.db, query.with_for_update() if lock else query)
        if row is None:
            raise HTTPException(404, "Resource not found")
        return row


async def authorize(
    request: Request,
    session: Session,
    auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
):
    require_demo(request)
    workspace = workspace_id(auth.credentials)
    async with session.begin():
        if not await session.scalar(
            select(workspaces.c.is_demo).where(workspaces.c.id == workspace)
        ):
            raise HTTPException(401, "Invalid demo session")
        yield Scope(session, workspace)


Demo = Annotated[Scope, Depends(authorize, scope="function")]


async def enqueue(scope, event, deal_id=None):
    db, ws = scope.db, scope.workspace
    # Serialize deduplication within one demo, including simultaneous first deliveries.
    await db.execute(
        select(workspaces.c.id).where(workspaces.c.id == ws).with_for_update()
    )
    if event.event_id.startswith("simulated:"):
        raise HTTPException(422, "Reserved event identifier")
    prior = await fetch(
        db, scoped(messages, ws).where(messages.c.event_id == event.event_id)
    )
    email = isinstance(event, IncomingEmail)
    sender = "brand" if email else event.sender_role
    address, subject = (event.sender, event.subject) if email else (None, None)
    if prior:
        if (
            prior.sender,
            prior.subject,
            prior.sender_role,
            prior.content,
            prior.occurred_at,
        ) != (address, subject, sender, event.body, event.received_at) or (
            not email and deal_id != prior.deal_id
        ):
            raise HTTPException(409, "Event identifier already used")
        job = await fetch(
            db, scoped(jobs, ws).where(jobs.c.idempotency_key == prior.id)
        )
        return IngestAccepted(job_id=job.id, deal_id=job.deal_id, status="queued")
    if email:
        row = await fetch(db, deals.insert().values(workspace_id=ws).returning(deals))
    else:
        row = await scope.get(deals, deal_id, lock=True)
        expected = f"AWAITING_{sender.upper()}"
        if (
            row.state == "PENDING_APPROVAL"
            and row.recovery
            and row.recovery["resume"] == expected
        ):
            await db.execute(
                pending_actions.update()
                .where(
                    pending_actions.c.workspace_id == ws,
                    pending_actions.c.deal_id == row.id,
                    pending_actions.c.status == "pending",
                    pending_actions.c.action == "follow_up",
                )
                .values(status="stale")
            )
            row = await transition(db, row, expected)
        if row.state != expected:
            raise HTTPException(409, "Unexpected sender or deal state")
        row = await transition(db, row, "NEGOTIATING", stalled_at=None, recovery=None)
    message_id = await db.scalar(
        messages.insert()
        .values(
            workspace_id=ws,
            deal_id=row.id,
            event_id=event.event_id,
            sender_role=sender,
            direction="incoming",
            sender=address,
            subject=subject,
            content=event.body,
            occurred_at=event.received_at,
        )
        .returning(messages.c.id)
    )
    job_id = await db.scalar(
        jobs.insert()
        .values(
            workspace_id=ws,
            deal_id=row.id,
            task=TASK,
            payload={"version": row.state_version, "message_id": message_id},
            idempotency_key=message_id,
        )
        .returning(jobs.c.id)
    )
    return IngestAccepted(job_id=job_id, deal_id=row.id, status="queued")


@router.post("/inbox/ingest", status_code=202)
async def ingest(event: IncomingEmail, scope: Demo) -> IngestAccepted:
    return await enqueue(scope, event)


@router.post("/deals/{deal_id}/reply", status_code=202)
async def reply(deal_id: str, event: Reply, scope: Demo) -> IngestAccepted:
    return await enqueue(scope, event, deal_id)


@router.get("/jobs/{job_id}")
async def poll(job_id: str, scope: Demo) -> JobStatus:
    job = await scope.get(jobs, job_id)
    query = (
        scoped(agent_runs, scope.workspace)
        .where(
            agent_runs.c.deal_id == job.deal_id,
            agent_runs.c.id.in_((job.payload or {}).get("runs", [])),
        )
        .order_by(agent_runs.c.created_at)
    )
    activity = tuple(
        project(Activity, row) for row in (await scope.db.execute(query)).mappings()
    )
    return JobStatus(
        job_id=job.id, deal_id=job.deal_id, status=job.status, activity=activity
    )


@router.get("/deals/{deal_id}/matches")
async def matches(deal_id: str, scope: Demo) -> list[Match]:
    row = await scope.get(deals, deal_id)
    if not row.brand_id:
        return []
    return rank_creators(campaign(row), await candidates(scope.db, scope.workspace))


def project(model, row):
    return model.model_validate({key: row[key] for key in model.model_fields})


@router.get("/deals/{deal_id}")
async def detail(deal_id: str, scope: Demo) -> DealView:
    row = await scope.get(deals, deal_id, lock=True)

    async def related(table, model):
        query = (
            scoped(table, scope.workspace)
            .where(table.c.deal_id == deal_id)
            .order_by(table.c.created_at)
        )
        return [
            project(model, item) for item in (await scope.db.execute(query)).mappings()
        ]

    return DealView(
        id=row.id,
        state=row.state,
        state_version=row.state_version,
        creator_id=row.creator_id,
        stalled_at=row.stalled_at,
        campaign_terms=row.campaign_terms or {},
        messages=await related(messages, Message),
        actions=await related(pending_actions, Action),
        offers=await related(offers, Offer),
    )


async def decide(scope, action_id, decision):
    db, ws = scope.db, scope.workspace
    # Lock the deal before the action, matching the concurrent reply path.
    ref = await scope.get(pending_actions, action_id)
    row = await scope.get(deals, ref.deal_id, lock=True)
    action = await scope.get(pending_actions, action_id, lock=True)
    if (
        action.status != "pending"
        or row.state != "PENDING_APPROVAL"
        or action.deal_version != row.state_version
        or decision.state_version != row.state_version
    ):
        raise HTTPException(409, "Stale or already reviewed action")
    if action.action == "confirm":
        return await confirm(scope, row, action, decision)
    proposal = Proposal.model_validate(action.proposal)
    approved = isinstance(decision, Approval)
    target = "REJECTED"
    if approved:
        if decision.edited_draft:
            proposal = proposal.model_copy(
                update={"draft_message": decision.edited_draft}
            )
        result = await review(db, row, proposal, action.deal_version)
        if not result.ready_for_review:
            raise HTTPException(409, detail=list(result.blockers))
        target = "AWAITING_" + proposal.recipient.upper()
        await db.execute(
            messages.insert().values(
                workspace_id=ws,
                deal_id=row.id,
                event_id="simulated:" + action.id,
                sender_role="manager",
                direction="outgoing",
                content=proposal.draft_message,
                occurred_at=func.now(),
                simulated=True,
            )
        )
    else:
        await db.execute(
            offers.update()
            .where(
                offers.c.workspace_id == ws,
                offers.c.deal_id == row.id,
                offers.c.version == action.deal_version,
            )
            .values(status="rejected")
        )
    if action.action == "follow_up":
        target = row.recovery["resume"]
    await transition(db, row, target, stalled_at=None, recovery=None)
    updated = await fetch(
        db,
        pending_actions.update()
        .where(pending_actions.c.workspace_id == ws, pending_actions.c.id == action_id)
        .values(
            status="approved" if approved else "rejected",
            reviewer_id="manager",
            reviewed_at=func.now(),
            review_notes=decision.notes,
            draft=proposal.draft_message,
            proposal=proposal.model_dump(mode="json"),
        )
        .returning(pending_actions),
    )
    return project(Action, updated)


@router.post("/actions/{action_id}/approve")
async def approve(action_id: str, decision: Approval, scope: Demo) -> Action:
    return await decide(scope, action_id, decision)


@router.post("/actions/{action_id}/reject")
async def reject(action_id: str, decision: Decision, scope: Demo) -> Action:
    return await decide(scope, action_id, decision)


Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/deals")
async def list_deals(
    scope: Demo, state: State | None = None, limit: Limit = 25, offset: Offset = 0
) -> list[DealSummary]:
    query = scoped(deals, scope.workspace)
    if state:
        query = query.where(deals.c.state == state)
    query = (
        query.order_by(deals.c.last_activity.desc(), deals.c.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        project(DealSummary, row) for row in (await scope.db.execute(query)).mappings()
    ]


@router.get("/messages")
async def inbox(
    scope: Demo, limit: Limit = 25, offset: Offset = 0
) -> list[InboxMessage]:
    query = (
        scoped(messages, scope.workspace)
        .where(messages.c.direction == "incoming")
        .order_by(messages.c.occurred_at.desc(), messages.c.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        project(InboxMessage, row) for row in (await scope.db.execute(query)).mappings()
    ]


@router.get("/creators")
async def directory(scope: Demo) -> list[Candidate]:
    return await candidates(scope.db, scope.workspace)


@router.get("/dashboard")
async def dashboard(scope: Demo) -> Dashboard:
    def count(table, *filters):
        return (
            select(func.count())
            .select_from(table)
            .where(table.c.workspace_id == scope.workspace, *filters)
            .scalar_subquery()
        )

    totals = await fetch(
        scope.db,
        select(
            count(deals).label("deals"),
            count(creators).label("creators"),
            count(pending_actions, pending_actions.c.status == "pending").label(
                "pending_actions"
            ),
        ),
    )
    return Dashboard.model_validate(totals)


async def confirm(scope, row, action, decision):
    proof = Confirmation.model_validate(action.proposal)
    approved = isinstance(decision, Approval)
    if approved and decision.edited_draft:
        raise HTTPException(422, "Confirmation has no outgoing draft")
    offer = await current_offer(scope.db, row, "creator")
    if (
        not offer
        or offer.version != proof.offer_version
        or row.creator_id != proof.creator_id
    ):
        raise HTTPException(409, "Offer or creator changed")
    if approved:
        terms = campaign(row).terms
        if (
            terms != CampaignTerms.model_validate(offer.terms)
            or terms.budget != offer.amount
            or row.budget != offer.amount
            or row.currency != offer.currency
            or row.provenance.get("budget_event_id", row.provenance["source_event_id"])
            != proof.brand_event_id
        ):
            raise HTTPException(409, "Agreed terms changed")
        verify = (
            live_agreement_proposal
            if row.provenance.get("adapter") == "injected"
            else agreement_proposal
        )
        check = await verify(scope.db, row, proof, offer)
        if not check:
            raise HTTPException(409, "Acceptance evidence changed")
        result = await review(scope.db, row, check, action.deal_version)
        if not result.ready_for_review:
            raise HTTPException(409, detail=list(result.blockers))
    await scope.db.execute(
        offers.update()
        .where(offers.c.workspace_id == scope.workspace, offers.c.id == offer.id)
        .values(status="confirmed" if approved else "rejected")
    )
    await transition(scope.db, row, "CONFIRMED" if approved else "REJECTED")
    updated = await fetch(
        scope.db,
        pending_actions.update()
        .where(
            pending_actions.c.workspace_id == scope.workspace,
            pending_actions.c.id == action.id,
        )
        .values(
            status="approved" if approved else "rejected",
            reviewer_id="manager",
            reviewed_at=func.now(),
            review_notes=decision.notes,
        )
        .returning(pending_actions),
    )
    return project(Action, updated)


@router.get("/recovery")
async def recovery(scope: Demo) -> list[DealSummary]:
    query = (
        scoped(deals, scope.workspace)
        .where(deals.c.stalled_at.is_not(None))
        .order_by(deals.c.stalled_at)
    )
    return [
        project(DealSummary, row) for row in (await scope.db.execute(query)).mappings()
    ]


@router.post("/deals/{deal_id}/recover", status_code=202)
async def recover(deal_id: str, scope: Demo) -> IngestAccepted:
    """Simulate inactivity now, without changing the system clock."""
    row = await scope.get(deals, deal_id, lock=True)
    if row.state not in WAITING:
        raise HTTPException(409, "Recovery requires a waiting deal")
    job_id = await schedule(scope.db, row, manual=True)
    return IngestAccepted(job_id=job_id, deal_id=deal_id, status="queued")


@router.post("/deals/{deal_id}/negotiate", status_code=202)
async def negotiate(deal_id: str, scope: Demo) -> IngestAccepted:
    """Ask for clarification on an unresolved reply to a known campaign."""
    row = await scope.get(deals, deal_id, lock=True)
    if row.state != "CLARIFICATION_REQUIRED" or not row.brand_id:
        raise HTTPException(
            409, "Only unresolved campaign replies can be negotiated manually"
        )
    key = f"negotiate:{row.id}:{row.state_version}"
    prior = await fetch(
        scope.db, scoped(jobs, scope.workspace).where(jobs.c.idempotency_key == key)
    )
    if prior:
        job_id = prior.id
    else:
        job_id = await scope.db.scalar(
            jobs.insert()
            .values(
                workspace_id=scope.workspace,
                deal_id=row.id,
                task=TASK,
                idempotency_key=key,
                payload={"version": row.state_version, "kind": "negotiate"},
            )
            .returning(jobs.c.id)
        )
    return IngestAccepted(job_id=job_id, deal_id=deal_id, status="queued")
