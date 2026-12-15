"""The session endpoints and the one way a session is erased (DESIGN 11.1, 14.1).

`DELETE` and the expiry job both call `erase_session`, so what one removes the other removes: the
CVs, the messages, the confirmations (the store), the entries of the extraction cache and the
checkpoints of every thread of the session. The order is chosen for a cut run: the runs of the
session are stopped first and waited for (a run that is still alive would write a checkpoint after
the delete, with nobody to own it), then the thread ids are read from the session and the session
leaves the store last, so a failure in between leaves a session that a second call erases
completely.

The outbox keeps the address and the text of a sent letter by the id of the CV. It forgets both
after the runs are stopped (a letter that is still being written would put the address back) and
before the CVs go from the store, which is where the ids of the session are read from.
"""

import asyncio
import logging

from fastapi import APIRouter, Response

from esco_hr_agent.api.deps import LiveSession, Runtime, RuntimeDep
from esco_hr_agent.api.schemas import CvSummary, SessionCreated, SessionSummary

router = APIRouter(prefix="/v1/sessions")
_log = logging.getLogger(__name__)


@router.post("", status_code=201)
async def create_session(runtime: RuntimeDep) -> SessionCreated:
    session = await asyncio.to_thread(runtime.store.create_session)
    return SessionCreated(session_id=session.session_id)


@router.get("/{session_id}")
async def read_session(session: LiveSession) -> SessionSummary:
    return SessionSummary(
        session_id=session.session_id,
        occupation_uri=session.occupation_uri,
        cvs=[CvSummary(cv_id=cv.cv_id, alias=cv.alias, sha256=cv.sha256) for cv in session.cvs],
    )


@router.delete("/{session_id}", status_code=204)
async def delete_session(session: LiveSession, runtime: RuntimeDep) -> Response:
    await erase_session(runtime, session.session_id)
    return Response(status_code=204)


async def erase_session(runtime: Runtime, session_id: str) -> None:
    """Remove everything of the session; an unknown id is nothing to do."""
    with runtime.runs.erasing(session_id):  # from now on no run of the session can start
        await runtime.runs.stop_session(session_id)
        session = runtime.store.get_session(session_id, expired_too=True)
        if session is None:
            return
        cv_ids = [cv.cv_id for cv in session.cvs]
        await asyncio.to_thread(runtime.outbox.forget_candidates, cv_ids)
        for thread_id in session.thread_ids:
            await runtime.checkpointer.adelete_thread(thread_id)
        await _flush_checkpoint_log(runtime)
        runtime.cache.drop_session(session_id)
        await asyncio.to_thread(runtime.store.delete_session, session_id)


async def _flush_checkpoint_log(runtime: Runtime) -> None:
    """Fold the write-ahead log into the file and empty it: the log keeps the deleted rows.

    Raises if another reader of the file keeps the log: the session stays and is erased again by
    the next `DELETE` or by the expiry job.
    """
    saver = runtime.checkpointer
    async with saver.lock, saver.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)") as cursor:
        row = await cursor.fetchone()
    if row is None or row[0] != 0:  # (busy, pages in the log, pages moved)
        raise RuntimeError("the checkpoint log could not be emptied")


async def expire_forever(runtime: Runtime, poll_s: float) -> None:
    """Erase the sessions whose 24 hours are up, now and then, until cancelled."""
    while True:
        for session_id in runtime.store.expired_ids():
            try:
                await erase_session(runtime, session_id)
            except Exception as error:  # one stuck session must not stop the retention
                _log.error("expiry_failed: %s", type(error).__name__)
        await asyncio.sleep(poll_s)
