import os
from pathlib import Path
env = Path(__file__).with_name(".env")
if env.exists():  # loaded before the app reads its settings; real environment variables win
    for line in env.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#") and value.strip():
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
import uvicorn
from app.web import create_app, PORT
if __name__ == "__main__":
    uvicorn.run(create_app(), host=os.getenv("HOST", "0.0.0.0"), port=PORT)
