"""FastAPI Router for Phase 2 Authentication, Opaque __Host- Cookies, CSRF & User Profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from .repository import ActiveSessionResolution
from .schemas import (
    AuthenticatedSessionResponse,
    CSRFTokenResponse,
    LoginRequest,
    LogoutResponse,
    RegisterAcceptedResponse,
    RegisterRequest,
    ResendVerificationRequest,
    VerifyEmailRequest,
    VerifyEmailResponse,
)
from .service import AuthService


auth_router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/v1/users", tags=["users"])


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def _extract_client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _set_host_session_cookie(response: Response, *, cookie_name: str, raw_sid: str, max_age: int) -> None:
    """Set __Host-jebrex_sid cookie strictly compliant with RFC 6265bis __Host- rules:
    Secure=True, HttpOnly=True, Path='/', Domain omitted, SameSite='lax'.
    """
    response.set_cookie(
        key=cookie_name,
        value=raw_sid,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _clear_host_session_cookie(response: Response, *, cookie_name: str) -> None:
    response.delete_cookie(
        key=cookie_name,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


async def require_authenticated_session(
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> ActiveSessionResolution:
    cookie_val = request.cookies.get(svc.settings.session_cookie_name)
    return await svc.authenticate_cookie(cookie_val)


async def require_csrf_protected_session(
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: AuthService = Depends(get_auth_service),
) -> ActiveSessionResolution:
    svc.assert_csrf(
        sid_hash=resolved.sid_hash,
        csrf_token=request.headers.get("X-CSRF-Token"),
        origin=request.headers.get("Origin"),
        content_type=request.headers.get("Content-Type"),
        require_json_content_type=True,
    )
    return resolved


@auth_router.post("/register", status_code=202, response_model=RegisterAcceptedResponse)
async def register_endpoint(
    payload: RegisterRequest,
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> RegisterAcceptedResponse:
    return await svc.register(
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        client_ip=_extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        request_id=getattr(request.state, "request_id", "unknown"),
    )


@auth_router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email_endpoint(
    payload: VerifyEmailRequest,
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> VerifyEmailResponse:
    return await svc.verify_email(
        raw_token=payload.token,
        client_ip=_extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        request_id=getattr(request.state, "request_id", "unknown"),
    )


@auth_router.post("/resend-verification", status_code=202, response_model=RegisterAcceptedResponse)
async def resend_verification_endpoint(
    payload: ResendVerificationRequest,
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> RegisterAcceptedResponse:
    return await svc.resend_verification(
        email=payload.email,
        client_ip=_extract_client_ip(request),
        RequestId=getattr(request.state, "request_id", "unknown"),
    )


@auth_router.post("/login", response_model=AuthenticatedSessionResponse)
async def login_endpoint(
    payload: LoginRequest,
    request: Request,
    response: Response,
    svc: AuthService = Depends(get_auth_service),
) -> AuthenticatedSessionResponse:
    raw_sid, auth_resp = await svc.login(
        email=payload.email,
        password=payload.password,
        client_ip=_extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    _set_host_session_cookie(
        response,
        cookie_name=svc.settings.session_cookie_name,
        raw_sid=raw_sid,
        max_age=svc.settings.session_ttl_seconds,
    )
    return auth_resp


@auth_router.get("/csrf", response_model=CSRFTokenResponse)
async def issue_csrf_token_endpoint(
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: AuthService = Depends(get_auth_service),
) -> CSRFTokenResponse:
    return CSRFTokenResponse(csrf_token=svc.csrf.issue_token(resolved.sid_hash))


@auth_router.post("/logout", response_model=LogoutResponse)
async def logout_endpoint(
    request: Request,
    response: Response,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: AuthService = Depends(get_auth_service),
) -> LogoutResponse:
    out = await svc.logout_current(
        resolved=resolved,
        client_ip=_extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    _clear_host_session_cookie(response, cookie_name=svc.settings.session_cookie_name)
    return out


@auth_router.post("/logout-all", response_model=LogoutResponse)
async def logout_all_endpoint(
    request: Request,
    response: Response,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: AuthService = Depends(get_auth_service),
) -> LogoutResponse:
    out = await svc.logout_all_devices(
        resolved=resolved,
        client_ip=_extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    _clear_host_session_cookie(response, cookie_name=svc.settings.session_cookie_name)
    return out


@users_router.get("/me", response_model=AuthenticatedSessionResponse)
async def get_current_user_endpoint(
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: AuthService = Depends(get_auth_service),
) -> AuthenticatedSessionResponse:
    return svc.build_session_response(resolved)
