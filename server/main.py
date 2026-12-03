"""Run with: uv run uvicorn server.main:app --port 8000"""

from . import firebase
from .app import create_app

app = create_app(firebase.verify_token, firebase.load_profile, firebase.agent_user_id)
