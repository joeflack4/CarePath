"""Lab results over HL7 v2 and MLLP, stored in the shared patient record."""
import asyncio
import logging
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic_settings import BaseSettings

from carepath_common.access import User, require_user
from carepath_common.limits import RateLimiter, client_address
from features.base import Feature
from features.lab_feed import mllp
from features.lab_feed.ingest import LIVE, MESSAGES, SEED, Ingest
from features.lab_feed.report import feed_report
from features.lab_feed.synthetic import generate_feed, sample_batch, sample_for
from features.patient_record.record import PatientRecord
from features.patient_record.synthetic import CHILDREN
from features.visitors import visitor
from service_db_api.db.base import DataStore, get_store

logger = logging.getLogger(__name__)
router = APIRouter()


class Settings(BaseSettings):
    MLLP_PORT: int = 2575  # Always on 127.0.0.1. 0 picks a free port.
    MAX_LIVE_MESSAGES: int = 300  # The oldest go first, with the results they added
    SAMPLES_MAX_PER_MINUTE: int = 10  # Per client address
    SAMPLES_MAX_PER_DAY: int = 500  # All clients together
    SAMPLE_PAUSE_SECONDS: float = 0.8  # So that people can watch them arrive
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()


@router.get("/report")
async def report(
    patient: Optional[str] = None, user: User = Depends(require_user), store: DataStore = Depends(get_store)
):
    """Totals, delays, rejection reasons, messages per hour and recent messages. A patient always gets their own."""
    return await feed_report(store, user.mrn if user.role == "patient" else patient)


@router.post("/samples")
async def send_samples(request: Request, patient: Optional[str] = None, user: User = Depends(require_user),
                       who: str = Depends(visitor)):
    """
    Send synthetic messages, made here, through the MLLP listener. Nothing a caller writes is used:
    `patient` may only pick one of the synthetic children, and a patient always sends for themselves.
    """
    if user.role == "patient":
        patient = user.mrn
    child = next((c for c in CHILDREN if c.mrn == patient), None)
    if patient is not None and not child:
        raise HTTPException(status_code=400, detail="Samples are only for the synthetic children")
    state = request.app.state
    if state.lab_feed_sending.locked():
        raise HTTPException(status_code=409, detail="Samples are already being sent. Please wait a moment.")
    state.lab_feed_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR),
        settings.SAMPLES_MAX_PER_MINUTE, settings.SAMPLES_MAX_PER_DAY,
    )
    async with state.lab_feed_sending:
        messages = sample_for(child) if child else sample_batch()
        answers = await mllp.send(state.lab_feed_port, messages, settings.SAMPLE_PAUSE_SECONDS)
    if new_results := getattr(state, "new_results", None):  # The lab review agent looks at them (features/agents)
        try:
            await new_results(who, messages)
        except Exception:  # The results are stored. Telling people about them must not make this fail
            logger.exception("New results could not be reviewed")
    return {"sent": len(messages), "answers": Counter(answer.split("MSA|")[1][:2] for answer in answers)}


@asynccontextmanager
async def lifespan(app):
    record = PatientRecord(app.state.store)
    ingest = Ingest(record, settings.MAX_LIVE_MESSAGES)

    async def handle(raw: str) -> str:
        outcome = await ingest.process(raw)
        logger.log(logging.DEBUG if ingest.source == SEED else logging.INFO, "HL7 message: %s", outcome.status)
        return outcome.ack

    async with mllp.listen(handle, settings.MLLP_PORT) as port:
        app.state.lab_feed_port = port
        app.state.lab_feed_sending = asyncio.Lock()
        app.state.lab_feed_limiter = RateLimiter("Too many samples. Please wait a minute and try again.")

        async def seed() -> None:
            # Start clean if an earlier load was cut short
            while old := await record.store.delete_one(MESSAGES, {"source": SEED}):
                while await record.store.delete_one("fhir_observations", {"message_key": old["message_key"]}):
                    pass
            answers = await mllp.send(port, generate_feed(datetime.now(timezone.utc)))
            logger.info("Loaded the synthetic lab feed through MLLP port %s: %s messages", port, len(answers))

        ingest.source = SEED
        await record.seed_once("lab-feed", seed)
        ingest.source = LIVE
        yield


feature = Feature("lab-feed", router, lifespan)
