"""FastAPI application entry point."""

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if _PROJECT_ROOT not in sys.path:
    # `uvicorn main:app` from backend/ otherwise cannot import sibling packages.
    sys.path.insert(0, _PROJECT_ROOT)

from backend.routes.assistant import router as assistant_router
from backend.routes.compare import router as compare_router
from backend.routes.predict import router as predict_router
from backend.routes.search import router as search_router


app = FastAPI(
    title="AI Smart Shopping Assistant API",
    description=(
        "Search products, compare listings, forecast prices, and ask "
        "shopping-related questions."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(search_router)
app.include_router(compare_router)
app.include_router(predict_router)
app.include_router(assistant_router)


@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    """Report that the API process is responsive."""
    return {"status": "ok"}