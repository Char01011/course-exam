"""Serve the built classroom UI and its matching API from one local address."""
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from main import app

if __name__ == "__main__":
    frontend = Path(__file__).parent / "frontend" / "dist"
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    uvicorn.run(app, host="127.0.0.1", port=8010)
