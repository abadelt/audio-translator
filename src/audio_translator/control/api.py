"""HTTP API of the Operator view (PROJ-5). Every route is guarded:

1. From another device: 404, unless ``AT_OPERATOR_REMOTE`` is on (AK-7, AK-8).
2. Password or cookie key missing or still the example value: 503 with their names (AK-12).
3. No valid login cookie: 401 (AK-9).
4. Requests that change something need the header ``X-Operator-Request`` and, if the browser
   sends one, an ``Origin`` equal to the app's own (AK-13).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from audio_translator.control.auth import (
    COOKIE_NAME,
    CSRF_HEADER,
    LOGIN_TTL_S,
    Auth,
    is_local_client,
)
from audio_translator.control.controller import ControlError, Controller
from audio_translator.control.settings import AppSettings
from audio_translator.logs import SessionLog

NO_STORE = {"Cache-Control": "no-store"}


class OperatorAccess:
    """Who may reach the Operator view at all (also used by the app's middleware)."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.locked = settings.operator_locked
        self.auth = (
            None if self.locked else Auth(settings.operator_password, settings.session_secret)
        )

    def reachable(self, request: Request) -> bool:
        if self.settings.remote_operator:
            return True
        return is_local_client(request.client.host if request.client else None)


class LoginRequest(BaseModel):
    password: str = Field(max_length=1024)


class SelectRequest(BaseModel):
    config_id: str = Field(max_length=512)


class InputRequest(BaseModel):
    input: str = Field(max_length=512)


class LanguageRequest(BaseModel):
    language: str = Field(max_length=8)


class OriginalRequest(BaseModel):
    on: bool


class StartRequest(BaseModel):
    original: bool = False
    """ "Start with original audio" after the start check found no connection (PROJ-6)."""


class BudgetRequest(BaseModel):
    cap_eur: float | None = Field(default=None, ge=0, le=1_000_000)
    """The cap the Operator saw: a second click for the same cap is ignored (EC-10)."""


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if origin is None:
        return True  # not sent by every browser for same-origin requests; the header counts
    host = request.headers.get("host", "")
    return origin in (f"http://{host}", f"https://{host}")


def operator_router(controller: Controller, access: OperatorAccess) -> APIRouter:
    api = APIRouter(prefix="/api/operator")
    log = SessionLog()

    def reachable(request: Request) -> None:
        if not access.reachable(request):
            raise HTTPException(404, "Not Found")

    def unlocked() -> Auth:
        if access.auth is None:
            raise HTTPException(
                503,
                {"locked": access.locked, "message": "The Operator view is locked."},
                headers=NO_STORE,
            )
        return access.auth

    def change(request: Request) -> None:
        if request.headers.get(CSRF_HEADER) != "1" or not _same_origin(request):
            raise HTTPException(403, "Request from another website refused.")

    def logged_in(request: Request, auth: Annotated[Auth, Depends(unlocked)]) -> None:
        if not auth.valid(request.cookies.get(COOKIE_NAME)):
            raise HTTPException(401, "Login required.", headers=NO_STORE)

    guard = [Depends(reachable)]
    read = [*guard, Depends(logged_in)]
    write = [*guard, Depends(change), Depends(logged_in)]

    def run(action: Any, *args: Any) -> dict[str, Any]:
        try:
            action(*args)
        except ControlError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        return controller.snapshot()

    @api.get("/status", dependencies=guard)
    async def status(request: Request, response: Response) -> dict[str, Any]:
        """For the login page: locked settings, login state, wait time (no Session data)."""
        response.headers.update(NO_STORE)
        auth = access.auth
        return {
            "locked": access.locked,
            "logged_in": bool(auth and auth.valid(request.cookies.get(COOKIE_NAME))),
            "retry_after_s": round(auth.locked_for(), 1) if auth else 0,
            "remote": access.settings.remote_operator,
        }

    @api.post("/login", dependencies=[*guard, Depends(change)])
    async def login(body: LoginRequest, auth: Annotated[Auth, Depends(unlocked)]) -> Response:
        result = auth.login(body.password)
        if result.ok and result.cookie:
            log.info("operator logged in")
            response = JSONResponse({"ok": True}, headers=NO_STORE)
            response.set_cookie(
                COOKIE_NAME,
                result.cookie,
                max_age=LOGIN_TTL_S,
                httponly=True,
                samesite="strict",
                path="/",
            )
            return response
        if result.retry_after_s > 0:
            log.warning("operator login locked", wait_s=round(result.retry_after_s))
            return JSONResponse(
                {"ok": False, "retry_after_s": round(result.retry_after_s, 1)},
                status_code=429,
                headers={**NO_STORE, "Retry-After": str(int(result.retry_after_s + 0.999))},
            )
        log.warning("operator login failed")
        return JSONResponse({"ok": False, "retry_after_s": 0}, 401, headers=NO_STORE)

    @api.post("/logout", dependencies=[*guard, Depends(change)])
    async def logout() -> Response:
        response = JSONResponse({"ok": True}, headers=NO_STORE)
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict")
        return response

    @api.get("/state", dependencies=read)
    async def state(response: Response) -> dict[str, Any]:
        response.headers.update(NO_STORE)
        return controller.snapshot()

    @api.get("/configs", dependencies=read)
    async def configs(response: Response) -> dict[str, Any]:
        response.headers.update(NO_STORE)
        return controller.configs()

    @api.get("/inputs", dependencies=read)
    async def inputs(response: Response) -> dict[str, Any]:
        response.headers.update(NO_STORE)
        return await controller.reload_inputs()  # reads the device list anew

    @api.get("/level", dependencies=read)
    async def level(response: Response) -> dict[str, Any]:
        response.headers.update(NO_STORE)
        return controller.level()

    @api.post("/select", dependencies=write)
    async def select(body: SelectRequest) -> dict[str, Any]:
        return run(controller.select, body.config_id)

    @api.post("/input", dependencies=write)
    async def choose_input(body: InputRequest) -> dict[str, Any]:
        return run(controller.select_input, body.input)

    @api.post("/language", dependencies=write)
    async def language(body: LanguageRequest) -> dict[str, Any]:
        return run(controller.set_language, body.language)

    @api.post("/start", dependencies=write)
    async def start(body: StartRequest | None = None) -> dict[str, Any]:
        try:
            await controller.start(original=bool(body and body.original))
        except ControlError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        return controller.snapshot()

    @api.post("/budget", dependencies=write)
    async def budget(body: BudgetRequest) -> dict[str, Any]:
        return run(controller.extend_budget, body.cap_eur)

    @api.post("/stop", dependencies=write)
    async def stop() -> dict[str, Any]:
        return run(controller.stop)

    @api.post("/original", dependencies=write)
    async def original(body: OriginalRequest) -> dict[str, Any]:
        return run(controller.play_original if body.on else controller.resume_translation)

    return api
