"""An HL7 v2 lab feed: messages arrive over MLLP, are stored in SQLite, and are served as FHIR."""
import logging
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from features.base import Feature
from features.lab_feed import mllp
from features.lab_feed.config import settings
from features.lab_feed.routes import router
from features.lab_feed.store import open_db
from features.lab_feed.synthetic import startup_feed

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    db = open_db()
    server = await mllp.listen(db, settings.MLLP_PORT)
    port = server.sockets[0].getsockname()[1]
    app.state.lab_feed_db, app.state.lab_feed_port, app.state.lab_feed_batches = db, port, deque()
    try:
        acks = await mllp.send(port, startup_feed(datetime.now(timezone.utc)))
        logger.info("Lab feed listening on %s:%s, loaded %s messages", mllp.HOST, port, len(acks))
        yield
    finally:
        server.close()
        db.close()


feature = Feature("lab-feed", router, lifespan)
