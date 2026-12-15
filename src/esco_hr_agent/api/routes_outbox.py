"""The two lists of the interview side: `GET /v1/outbox` and `GET /v1/interviewers` (T-33).

The outbox is the log of the letters that were "sent" after an approval. The list shows the
subject, the time, the receipt and the placeholder of the recipient; the address, the text of the
letter, the hash of the draft and the id of the CV are never in it. The file is read in a worker
thread, and a file that stays locked is a 503 with a fixed text. The interviewers are the owners of
the calendars that the server read at its start, in the order of the files (the choice of the sheet
of the interview, T-36).
"""

import asyncio

from fastapi import APIRouter, HTTPException

from esco_hr_agent.api.deps import ReadyDeps, RuntimeDep
from esco_hr_agent.api.schemas import InterviewersView, OutboxEntryView, OutboxView
from esco_hr_agent.tools.invitation import RECIPIENT_PLACEHOLDER
from esco_hr_agent.tools.outbox import OutboxBusyError

router = APIRouter()
OUTBOX_BUSY = "A kimenő levelek listája most nem olvasható. Kérlek próbáld újra később."


@router.get("/v1/outbox")
async def get_outbox(runtime: RuntimeDep) -> OutboxView:
    try:
        entries = await asyncio.to_thread(runtime.outbox.list_entries)
    except OutboxBusyError:
        raise HTTPException(status_code=503, detail=OUTBOX_BUSY) from None
    return OutboxView(
        entries=[OutboxEntryView.of(entry, RECIPIENT_PLACEHOLDER) for entry in entries]
    )


@router.get("/v1/interviewers")
async def get_interviewers(deps: ReadyDeps) -> InterviewersView:
    return InterviewersView(interviewers=[calendar.owner for calendar in deps.calendars])
