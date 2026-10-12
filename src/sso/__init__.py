"""
src/sso — national identity integration (OIDC).
"""
from src.sso.oidc import OIDCService, OIDCError, oidc_service
from src.sso.state import SSOStateStore, PendingLogin, state_store

__all__ = [
    "OIDCService",
    "OIDCError",
    "oidc_service",
    "SSOStateStore",
    "PendingLogin",
    "state_store",
]
