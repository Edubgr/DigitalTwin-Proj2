"""FastAPI composition root. Run with: uvicorn main:app --reload."""

import asyncio
import logging
import traceback
from contextlib import asynccontextmanager

from config import (
    EXPERIMENT_DB,
    FILTER_WINDOW,
    FRONTEND_DIR,
    HOST_ARCHITECTURE,
    PHYSICAL_PID_CONFIG_PATH,
    PID_CONFIG_PATH,
    ROBOT_PROFILE_PATH,
    SERIAL_BAUDRATE,
    SERIAL_PORT,
    URDF_MESH_DIR,
)
from control import RobotControl
from experiments import ExperimentStore
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from moveit_api import router as moveit_router
from moveit_api import set_coordinator, set_model
from pid_config import load_pid_config
from serial_manager import ESP32Serial
from process_serial import ProcessESP32Serial
from sequential_serial import SequentialESP32Serial
from simulation.service import SimulationService
from websocket_api import RobotWebSocket
from timing import summarize_cycles

logger = logging.getLogger(__name__)
serial_class = {
    "sequential": SequentialESP32Serial,
    "concurrent": ProcessESP32Serial,
    "current_asyncio_backend": ESP32Serial,
}[HOST_ARCHITECTURE]
esp32 = serial_class(port=SERIAL_PORT, baudrate=SERIAL_BAUDRATE, filter_window=FILTER_WINDOW)
control = RobotControl(esp32)
simulation = SimulationService(ROBOT_PROFILE_PATH)
websocket_api = RobotWebSocket(control, PID_CONFIG_PATH)
experiments = ExperimentStore(EXPERIMENT_DB)


async def maintain_serial():
    while True:
        reader = esp32._reader_thread
        if not esp32.connected and (reader is None or not reader.is_alive()):
            try:
                await asyncio.to_thread(esp32.connect)
            except Exception as exc:
                logger.warning("ESP32 indisponível; nova tentativa automática: %s", exc)
                control.warn("ESP32 connection", exc, code="connection_error")
        await asyncio.sleep(2)


async def supervise(component, factory):
    """Keep background services and diagnostics available after recoverable failures."""
    while True:
        try:
            await factory()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("%s failed; retrying", component)
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            control.warn(component, exc, location=f"{frame.filename}:{frame.lineno}")
        else:
            control.warn(component, "Background service returned unexpectedly; restarting")
        await asyncio.sleep(0.1)


@asynccontextmanager
async def lifespan(app):
    websocket_api.pid_lock = asyncio.Lock()
    set_coordinator(websocket_api)
    try:
        await asyncio.to_thread(simulation.initialize)
    except Exception as exc:
        logger.exception("Falha ao carregar o modelo de simulação")
        control.warn("Simulation initialization", exc)
    control.attach_simulation(simulation)
    set_model(simulation.description)
    try:
        await asyncio.to_thread(experiments.open)
        control.store = experiments
    except Exception as exc:
        experiments.error = str(exc)
        control.warn("Recording", exc)
    # Gains must load even when the hardware is offline.
    load_pid_config(PID_CONFIG_PATH, control.pid)
    load_pid_config(PHYSICAL_PID_CONFIG_PATH, control.physical_pid)
    tasks = [
        asyncio.create_task(supervise("Control loop", control.run)),
        asyncio.create_task(supervise("Feedback broadcaster", websocket_api.broadcast_feedback)),
    ]
    if not control.sequential_io:
        tasks.append(asyncio.create_task(supervise("ESP32 connection", maintain_serial)))
    app.state.background_tasks = tasks

    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        control.stop_motors()
        if control.sequential_io:
            esp32.close()
        else:
            await asyncio.to_thread(esp32.close)
        await asyncio.to_thread(experiments.close)
        control.store = None


app = FastAPI(lifespan=lifespan)
app.include_router(moveit_router)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR / "static"), name="static")
app.websocket("/ws")(websocket_api.endpoint)


@app.middleware("http")
async def revalidate_frontend(request, call_next):
    response = await call_next(request)
    if request.url.path in ("/", "/urdf", "/robot") or request.url.path.startswith("/static/"):
        # Keep ETag/304 caching, but never reuse outdated control scripts without checking.
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/model")
async def robot_model():
    if simulation.description is None:
        raise HTTPException(503, "Model unavailable")
    return {**simulation.description.metadata(), "urdf": simulation.description.visual_tree}


@app.get("/api/health")
async def backend_health():
    tasks = getattr(app.state, "background_tasks", [])
    backend_ready = bool(tasks) and all(not task.done() for task in tasks)
    return {
        "ok": backend_ready,
        "backend_ready": backend_ready,
        "hardware_ready": control.hardware_available,
        "telemetry": esp32.get_feedback(),
        "simulation_ready": simulation.engine is not None and simulation.error is None,
        "storage_error": experiments.error,
        "execution": control.execution_state(),
    }


@app.get("/api/diagnostics/timing")
async def loop_timing(
    after: int | None = Query(None, ge=0), limit: int = Query(1000, ge=1, le=6000)
):
    snapshot = control.timing.snapshot(after=after, limit=limit)
    snapshot["summary"] = await asyncio.to_thread(summarize_cycles, snapshot["samples"])
    return snapshot


@app.get("/assets/model/{asset_id}")
async def model_asset(asset_id: str):
    model = simulation.description
    path = model.assets.get(asset_id) if model and model.assets else None
    if path is None or asset_id not in model.asset_bytes:
        raise HTTPException(404, "Mesh not found")
    return Response(model.asset_bytes[asset_id], media_type="application/octet-stream")


@app.get("/api/experiments")
async def experiment_list():
    return await asyncio.to_thread(experiments.list_runs)


@app.get("/api/experiments/{run_id}")
async def experiment_detail(run_id: str):
    result = await asyncio.to_thread(experiments.get, run_id)
    if result is None:
        raise HTTPException(404, "Experiment not found")
    return result


@app.get("/")
async def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/urdf")
@app.get("/robot")
async def urdf_viewer():
    return FileResponse(FRONTEND_DIR / "urdf.html")


@app.get("/assets/meshes/{mesh_name}")
async def mesh_asset(mesh_name: str):
    mesh_path = (URDF_MESH_DIR / mesh_name).resolve()
    if mesh_path.parent != URDF_MESH_DIR.resolve() or not mesh_path.is_file():
        raise HTTPException(status_code=404, detail="Mesh not found")
    return FileResponse(mesh_path, media_type="application/sla")
