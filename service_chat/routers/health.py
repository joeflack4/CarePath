"""Health check endpoints for service_chat."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/health")
async def health():
    """
    Liveness probe endpoint.

    Always returns 200 OK if the server is running.
    Used by Kubernetes liveness probe to check if the container is alive.
    """
    return {
        "status": "ok",
        "service": "chat-api",
        "version": "0.1.0"
    }


@router.get("/ready")
async def ready(request: Request):
    """
    Readiness probe endpoint.

    Returns 200 OK only when the model is fully loaded and ready to serve requests.
    Returns 503 Service Unavailable while the model is still loading.
    Used by Kubernetes readiness probe to control traffic routing.
    """
    if request.app.state.model_ready:
        return {
            "status": "ready",
            "service": "chat-api",
            "version": "0.1.0"
        }
    else:
        return JSONResponse(
            status_code=503,
            content={
                "status": "loading",
                "service": "chat-api",
                "version": "0.1.0",
                "message": "Model is still loading, please wait"
            }
        )
