"""Production entry: serve the API and the built frontend on Render.

Local development is unchanged (use Restart-Course.cmd or uvicorn main:app).
On Render the app must bind 0.0.0.0 and the PORT env var, and the Vite build
output (frontend/dist) is mounted so the same origin serves both /api and the UI.
"""
import os
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from main import app

# Mount the built UI only when it exists, so local development is unaffected.
frontend = Path(__file__).parent / "frontend" / "dist"
if frontend.exists():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
