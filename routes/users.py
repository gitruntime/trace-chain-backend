from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from db import get_db
from models import User, UserLocationMap, Location
from schemas import UserCreate, UserUpdate, UserResponse, UserLocationResponse
from auth import hash_password, get_current_user, require_admin, ROLE_PERMISSIONS

router = APIRouter()


def _build_user_response(user: User, db: Session) -> dict:
    """Build user response with locations."""
    locs = (
        db.query(UserLocationMap, Location)
        .join(Location, UserLocationMap.location_id == Location.id)
        .filter(UserLocationMap.user_id == user.id)
        .all()
    )
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "permissions": user.permissions or ROLE_PERMISSIONS.get(user.role, {}),
        "assigned_locations": [
            {
                "id": ulm.id,
                "location_id": loc.id,
                "location_name": loc.name,
                "location_type": loc.location_type,
                "assigned_at": ulm.assigned_at,
            }
            for ulm, loc in locs
        ],
        "created_at": user.created_at,
    }


def _sync_locations(user: User, location_ids: List[str], db: Session):
    """Sync user's location assignments."""
    # Remove old
    db.query(UserLocationMap).filter(UserLocationMap.user_id == user.id).delete()
    # Add new
    for lid in (location_ids or []):
        loc = db.query(Location).filter(Location.id == lid).first()
        if loc:
            db.add(UserLocationMap(user_id=user.id, location_id=loc.id))


@router.get("/", response_model=List[UserResponse])
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    role: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    query = db.query(User)
    if role:
        query = query.filter(User.role == role)
    users = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()
    return [_build_user_response(u, db) for u in users]


@router.get("/me", response_model=UserResponse)
def get_current_user_info(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return _build_user_response(current_user, db)


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    return _build_user_response(user, db)


@router.post("/", response_model=UserResponse)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    existing = db.query(User).filter(User.username == payload.username).first()
    if existing:
        raise HTTPException(400, "Username already exists")

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        email=payload.email,
        full_name=payload.full_name,
        role=payload.role,
        permissions=payload.permissions,
    )
    db.add(user)
    db.flush()

    if payload.location_ids:
        _sync_locations(user, payload.location_ids, db)

    db.commit()
    db.refresh(user)
    return _build_user_response(user, db)


@router.put("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: str,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")

    if payload.username is not None:
        existing = db.query(User).filter(User.username == payload.username, User.id != user_id).first()
        if existing:
            raise HTTPException(400, "Username already exists")
        user.username = payload.username

    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
    if payload.email is not None:
        user.email = payload.email
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.permissions is not None:
        user.permissions = payload.permissions
    if payload.location_ids is not None:
        _sync_locations(user, payload.location_ids, db)

    db.commit()
    db.refresh(user)
    return _build_user_response(user, db)


@router.delete("/{user_id}")
def delete_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    if user_id == current_user.id:
        raise HTTPException(400, "Cannot delete yourself")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    db.delete(user)
    db.commit()
    return {"message": "User deleted"}



@router.post("/{user_id}/locations")
def assign_user_locations(
    user_id: str,
    location_ids: List[str],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Assign locations to a user (replaces existing)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    _sync_locations(user, location_ids, db)
    db.commit()
    return _build_user_response(user, db)


@router.get("/{user_id}/locations", response_model=List[UserLocationResponse])
def get_user_locations(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    rows = (
        db.query(UserLocationMap, Location)
        .join(Location, UserLocationMap.location_id == Location.id)
        .filter(UserLocationMap.user_id == user_id)
        .all()
    )
    return [
        {
            "id": ulm.id,
            "location_id": loc.id,
            "location_name": loc.name,
            "location_type": loc.location_type,
            "assigned_at": ulm.assigned_at,
        }
        for ulm, loc in rows
    ]
