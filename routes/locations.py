from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional
from db import get_db
from models import Location
from schemas import LocationCreate, LocationUpdate, LocationResponse
from auth import get_current_user, require_role

router = APIRouter()


@router.get("/", response_model=List[LocationResponse])
def list_locations(
    search: Optional[str] = Query(None),
    location_type: Optional[str] = Query(None),
    active: Optional[bool] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, le=500),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    query = db.query(Location)
    
    if search:
        query = query.filter(Location.name.ilike(f"%{search}%"))
    if location_type:
        query = query.filter(Location.location_type == location_type)
    if active is not None:
        query = query.filter(Location.active == active)
    
    return query.order_by(Location.name).offset(skip).limit(limit).all()


@router.get("/{location_id}", response_model=LocationResponse)
def get_location(
    location_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    location = db.query(Location).filter(Location.id == location_id).first()
    if not location:
        raise HTTPException(status_code=404, detail="Location not found")
    return location


@router.post("/", response_model=LocationResponse)
def create_location(
    payload: LocationCreate,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    # Check for duplicate name
    existing = db.query(Location).filter(Location.name == payload.name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Location with this name already exists")
    
    location = Location(
        name=payload.name,
        location_type=payload.location_type,
        address=payload.address,
        lat=payload.lat,
        lon=payload.lon,
        active=payload.active
    )
    db.add(location)
    db.commit()
    db.refresh(location)
    return location


@router.put("/{location_id}", response_model=LocationResponse)
def update_location(
    location_id: str,
    payload: LocationUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    location = db.query(Location).filter(Location.id == location_id).first()
    if not location:
        raise HTTPException(status_code=404, detail="Location not found")
    
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(location, key, value)
    
    db.commit()
    db.refresh(location)
    return location


@router.delete("/{location_id}")
def delete_location(
    location_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin"))
):
    location = db.query(Location).filter(Location.id == location_id).first()
    if not location:
        raise HTTPException(status_code=404, detail="Location not found")
    
    db.delete(location)
    db.commit()
    return {"message": "Location deleted"}


@router.get("/types/list")
def list_location_types(current_user = Depends(get_current_user)):
    return {
        "types": ["FACTORY", "WAREHOUSE", "FIELD_STORE", "DEPOT", "OTHER"]
    }
