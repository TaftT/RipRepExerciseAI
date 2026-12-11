"""Run locally with: uv run uvicorn server.main:app --port 8000

SERVER_STATE=firestore (set on the hosted server) keeps the request limits and ability reports in Firestore and
writes no run traces; the default keeps them on this machine.
"""

import os
from functools import partial

from exerciseai.agent import run_agent
from exerciseai.edit_agent import run_edit

from . import firebase
from .app import DAILY_LIMIT, create_app

if os.getenv("SERVER_STATE", "local").strip().lower() == "firestore":
    from .firestore_state import FirestoreFeedbackStore, FirestoreLimiter

    _db = firebase.db()
    app = create_app(
        firebase.verify_token, firebase.load_profile, firebase.agent_user_id,
        run=partial(run_agent, feedback_store=FirestoreFeedbackStore(_db), trace_dir=None),
        edit=partial(run_edit, trace_dir=None),
        limiter=FirestoreLimiter(_db, DAILY_LIMIT),
        docs=False,
    )
else:
    app = create_app(firebase.verify_token, firebase.load_profile, firebase.agent_user_id)
