import os


class Config:
    _api_id = os.environ.get("API_ID")
    API_ID = int(_api_id) if _api_id is not None else None
    API_HASH = os.environ.get("API_HASH")
    BOT_TOKEN = os.environ.get("BOT_TOKEN")
    WORKDIR = os.environ.get("WORKDIR", "./data")
    PROXY = os.environ.get("PROXY")
