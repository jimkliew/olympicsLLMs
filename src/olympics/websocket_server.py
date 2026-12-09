"""WebSocket server for streaming competition events to the dashboard."""
import asyncio
import os
import shutil
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import (
    COMPETITION_PROMPT,
    PROJECT_ROOT,
    WORKSPACES_DIR,
    CompetitionConfig,
    ModelConfig,
    get_available_models,
)
from .orchestrator import Competition, CompetitionEvent, CompetitorStatus


async def unload_all_models(ollama_host: str = "http://localhost:11434") -> list[str]:
    """Unload all models from Ollama to ensure fair start.

    Returns list of models that were unloaded.
    """
    unloaded = []
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            # Get list of running models
            response = await client.get(f"{ollama_host}/api/ps")
            if response.status_code == 200:
                data = response.json()
                models = data.get("models", [])

                # Unload each model by sending a generate request with keep_alive=0
                for model_info in models:
                    model_name = model_info.get("name", "")
                    if model_name:
                        try:
                            await client.post(
                                f"{ollama_host}/api/generate",
                                json={"model": model_name, "keep_alive": 0}
                            )
                            unloaded.append(model_name)
                        except Exception:
                            pass
    except Exception as e:
        print(f"Warning: Could not unload models: {e}")

    return unloaded


class ConnectionManager:
    """Manages WebSocket connections."""

    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        """Send message to all connected clients."""
        disconnected = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)

        # Clean up disconnected clients
        for conn in disconnected:
            self.disconnect(conn)


# Global state
manager = ConnectionManager()
current_competition: Competition | None = None
competition_lock = asyncio.Lock()


def serialize_event(event: CompetitionEvent) -> dict:
    """Serialize a competition event to JSON-compatible dict."""
    return {
        "type": event.event_type,
        "competitor": event.competitor,
        "content": event.content,
        "timestamp": event.timestamp.isoformat(),
        "metadata": event.metadata,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for FastAPI."""
    yield
    # Cleanup on shutdown
    if current_competition:
        await current_competition.cleanup()


app = FastAPI(
    title="Orchestrator Agent Olympics",
    description="LLMs compete in various events - Event 1: Prompt Engineering",
    lifespan=lifespan,
)

# CORS for frontend (the dashboard is same-origin or proxied by Vite in dev).
# Override with a comma-separated list in OLYMPICS_CORS_ORIGINS if needed.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "OLYMPICS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CompetitionRequest(BaseModel):
    """Request to start a competition."""
    competitors: list[dict] | None = None
    csv_rows: int = 100
    max_iterations: int = 50
    timeout_seconds: int = 600


class CompetitorInfo(BaseModel):
    """Information about a competitor."""
    name: str
    model_id: str
    status: str
    score: float | None = None
    accuracy: float | None = None
    iterations: int = 0


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok"}


@app.get("/api/models")
async def list_models():
    """List all available Ollama models."""
    models = get_available_models()
    return {
        "models": [
            {"name": m.name, "model_id": m.model_id}
            for m in models
        ]
    }


@app.get("/api/prompt")
async def get_competition_prompt():
    """Get the competition prompt template."""
    return {
        "prompt": COMPETITION_PROMPT,
        "description": "This is the starting prompt given to all orchestrator models."
    }


@app.get("/api/status")
async def get_status():
    """Get current competition status."""

    if not current_competition:
        return {"running": False, "competitors": []}

    competitors = []
    for name, state in current_competition.competitors.items():
        # Serialize agents created
        agents = [
            {
                "name": agent.name,
                "prompt": agent.prompt,
                "explanation": agent.explanation,
                "reasoning": agent.reasoning,
                "iteration": agent.iteration,
                "createdAt": agent.created_at.isoformat(),
            }
            for agent in state.agents_created
        ]

        competitors.append({
            "name": name,
            "model_id": state.model.model_id,
            "status": state.status.value,
            "score": state.score,
            "accuracy": state.verification.accuracy if state.verification else None,
            "iterations": state.iterations,
            "agents_created": agents,
            "cpu_usage": round(state.cpu_usage, 1),
            "gpu_usage": round(state.gpu_usage, 1) if state.gpu_usage is not None else None,
            "peak_cpu": round(state.peak_cpu, 1),
            "peak_gpu": round(state.peak_gpu, 1) if state.peak_gpu is not None else None,
            "vram_usage": round(state.vram_usage, 1) if state.vram_usage is not None else None,
            "peak_vram": round(state.peak_vram, 1) if state.peak_vram is not None else None,
        })

    return {
        "running": any(
            s.status == CompetitorStatus.RUNNING
            for s in current_competition.competitors.values()
        ),
        "competition_id": current_competition.competition_id,
        "competitors": competitors,
    }


@app.post("/api/competition/start")
async def start_competition(request: CompetitionRequest):
    """Start a new competition."""
    global current_competition

    async with competition_lock:
        if current_competition:
            # Check if still running
            running = any(
                s.status == CompetitorStatus.RUNNING
                for s in current_competition.competitors.values()
            )
            if running:
                return {"error": "Competition already running"}

        # Clean up all previous workspaces for a fresh start
        if WORKSPACES_DIR.exists():
            for item in WORKSPACES_DIR.iterdir():
                if item.is_dir():
                    shutil.rmtree(item)

        # Reset any previous competition state
        current_competition = None

        # Unload all models from Ollama to ensure fair start (no caching advantage)
        unloaded = await unload_all_models()
        if unloaded:
            await manager.broadcast({
                "type": "system",
                "competitor": "system",
                "content": f"Unloaded {len(unloaded)} model(s) for fair start: {', '.join(unloaded)}",
                "timestamp": datetime.now().isoformat(),
                "metadata": {"unloaded_models": unloaded},
            })

        # Build config
        if request.competitors:
            competitors = [
                ModelConfig(
                    name=c.get("model_id", f"model-{i}"),  # Use model_id as name
                    model_id=c.get("model_id", "llama3.2"),
                    ollama_host=c.get("ollama_host", "http://localhost:11434"),
                )
                for i, c in enumerate(request.competitors)
            ]
        else:
            # Auto-detect models from Ollama
            competitors = get_available_models()

        config = CompetitionConfig(
            competitors=competitors,
            csv_rows=request.csv_rows,
            max_iterations=request.max_iterations,
            timeout_seconds=request.timeout_seconds,
        )

        # Event handler that broadcasts to WebSocket clients
        async def on_event(event: CompetitionEvent):
            await manager.broadcast(serialize_event(event))

        def sync_on_event(event: CompetitionEvent):
            asyncio.create_task(on_event(event))

        current_competition = Competition(config=config, on_event=sync_on_event)

        # Start competition in background
        asyncio.create_task(run_competition_task())

        return {
            "status": "started",
            "competition_id": current_competition.competition_id,
        }


async def run_competition_task():
    """Background task to run the competition."""
    if current_competition:
        try:
            await current_competition.run()
        except Exception as e:
            await manager.broadcast({
                "type": "error",
                "competitor": "system",
                "content": str(e),
                "timestamp": datetime.now().isoformat(),
                "metadata": {},
            })


@app.post("/api/competition/stop")
async def stop_competition():
    """Stop the current competition."""
    global current_competition

    async with competition_lock:
        if current_competition:
            await current_competition.cleanup()
            current_competition = None
            return {"status": "stopped"}

        return {"status": "no_competition_running"}


@app.post("/api/competition/cleanup")
async def cleanup_workspaces():
    """Clean up all workspace directories."""
    global current_competition
    import shutil

    async with competition_lock:
        # Don't cleanup if competition is running
        if current_competition:
            running = any(
                s.status == CompetitorStatus.RUNNING
                for s in current_competition.competitors.values()
            )
            if running:
                return {"error": "Cannot cleanup while competition is running"}

        # Clean up workspaces directory
        cleaned = []
        if WORKSPACES_DIR.exists():
            for item in WORKSPACES_DIR.iterdir():
                if item.is_dir():
                    cleaned.append(item.name)
                    shutil.rmtree(item)

        # Reset current competition
        current_competition = None

        # Broadcast cleanup event
        await manager.broadcast({
            "type": "cleanup",
            "competitor": "system",
            "content": f"Cleaned up {len(cleaned)} workspace(s)",
            "timestamp": datetime.now().isoformat(),
            "metadata": {"cleaned": cleaned},
        })

        return {"status": "cleaned", "workspaces_removed": cleaned}


@app.get("/api/workspaces")
async def list_workspaces():
    """List all workspace directories."""
    workspaces = []
    if WORKSPACES_DIR.exists():
        for item in WORKSPACES_DIR.iterdir():
            if item.is_dir():
                # Get basic info
                logs_dir = item / "logs"
                has_logs = logs_dir.exists()
                workspaces.append({
                    "id": item.name,
                    "has_logs": has_logs,
                })

    return {"workspaces": workspaces}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time updates."""
    await manager.connect(websocket)

    try:
        # Send current status on connect
        status = await get_status()
        await websocket.send_json({
            "type": "connected",
            "competitor": "system",
            "content": "Connected to competition server",
            "timestamp": datetime.now().isoformat(),
            "metadata": status,
        })

        # Keep connection alive and handle incoming messages
        while True:
            try:
                data = await websocket.receive_text()
                # Handle any client messages (ping, etc.)
                if data == "ping":
                    await websocket.send_json({"type": "pong"})
            except WebSocketDisconnect:
                break

    finally:
        manager.disconnect(websocket)


# Serve frontend if it exists
frontend_dist = PROJECT_ROOT / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")


def run_server(host: str = "127.0.0.1", port: int = 8000):
    """Run the WebSocket server."""
    import uvicorn
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    run_server()
