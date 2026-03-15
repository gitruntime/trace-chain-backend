import os
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session
from db import get_db
from models import User, UserLocationMap

SECRET_KEY = os.getenv("SECRET_KEY", os.getenv("JWT_SECRET_KEY", "d3v-0nly-s3cr3t-k3y-tc"))
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

security = HTTPBearer()

# super_admin   -> full access, all locations
# admin         -> legacy alias for super_admin
# factory_operator    -> pack meters into boxes at factory
# warehouse_operator  -> load boxes into containers, seal
# checkpoint_operator -> scan containers at checkpoints
# field_store_manager -> receive & verify at destination
# field_technician    -> install meters at site
# auditor             -> read-only, all locations
# operator            -> legacy alias for factory_operator

GLOBAL_ROLES = {"super_admin", "admin", "auditor"}
LOCATION_BOUND_ROLES = {
    "factory_operator", "warehouse_operator",
    "checkpoint_operator", "field_store_manager",
    "field_technician", "operator",
}
ALL_ROLES = GLOBAL_ROLES | LOCATION_BOUND_ROLES

# Role -> default permissions mapping
ROLE_PERMISSIONS = {
    "super_admin": {"can_pack": True, "can_dispatch": True, "can_scan": True, "can_seal": True, "can_break_seal": True, "can_install": True, "can_manage_users": True},
    "admin": {"can_pack": True, "can_dispatch": True, "can_scan": True, "can_seal": True, "can_break_seal": True, "can_install": True, "can_manage_users": True},
    "factory_operator": {"can_pack": True, "can_scan": True},
    "warehouse_operator": {"can_dispatch": True, "can_scan": True, "can_seal": True},
    "checkpoint_operator": {"can_scan": True, "can_break_seal": True},
    "field_store_manager": {"can_scan": True, "can_break_seal": True},
    "field_technician": {"can_scan": True, "can_install": True},
    "auditor": {"can_scan": True},
    "operator": {"can_pack": True, "can_dispatch": True, "can_scan": True},
}


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    token = credentials.credentials
    payload = decode_token(token)

    user_id = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account deactivated",
        )

    return user



def require_role(*allowed_roles: str):
    """Dependency factory that checks if user has required role."""
    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        effective = set(allowed_roles)
        # Map legacy aliases
        if "admin" in effective:
            effective.add("super_admin")
        if "operator" in effective:
            effective |= LOCATION_BOUND_ROLES
        if current_user.role not in effective:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required roles: {', '.join(allowed_roles)}"
            )
        return current_user
    return role_checker



def get_user_location_ids(user: User, db: Session) -> Optional[List[str]]:
    """
    Return list of location IDs the user is assigned to.
    Returns None for global-access roles (super_admin, admin, auditor) = no filter.
    """
    if user.role in GLOBAL_ROLES:
        return None  # No location filter needed
    assignments = db.query(UserLocationMap.location_id).filter(
        UserLocationMap.user_id == user.id
    ).all()
    return [a[0] for a in assignments]


def require_location_access(location_id: str, user: User, db: Session):
    """Raise 403 if the user doesn't have access to the given location."""
    if user.role in GLOBAL_ROLES:
        return  # global access
    allowed = get_user_location_ids(user, db)
    if location_id not in (allowed or []):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this location",
        )


def get_user_permissions(user: User) -> dict:
    """Return effective permissions for a user (custom override or role default)."""
    if user.permissions:
        return user.permissions
    return ROLE_PERMISSIONS.get(user.role, {})


def require_permission(permission: str):
    """Dependency factory that checks for a granular permission."""
    async def perm_checker(current_user: User = Depends(get_current_user)) -> User:
        perms = get_user_permissions(current_user)
        if not perms.get(permission, False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing permission: {permission}",
            )
        return current_user
    return perm_checker



require_admin = require_role("admin", "super_admin")
require_admin_or_operator = require_role("admin", "super_admin", "operator", "factory_operator", "warehouse_operator")
require_any_role = require_role("admin", "super_admin", "operator", "factory_operator", "warehouse_operator",
                                "checkpoint_operator", "field_store_manager", "field_technician", "auditor")
require_can_pack = require_permission("can_pack")
require_can_dispatch = require_permission("can_dispatch")
require_can_scan = require_permission("can_scan")
require_can_seal = require_permission("can_seal")
require_can_install = require_permission("can_install")
