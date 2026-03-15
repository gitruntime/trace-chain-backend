from datetime import datetime
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from db import get_db
from models import (
    Meter, Container, Truck, ContainerMeterMap, TruckContainerMap,
    MeterBox, ContainerBoxMap, User,
)
from schemas import (
    AssignMetersRequest, AssignContainersRequest,
    UnassignMetersRequest, UnassignContainersRequest,
    AssignBoxesRequest, UnassignBoxesRequest,
)
from auth import get_current_user, require_admin_or_operator

router = APIRouter()


@router.post("/meters-to-container")
def assign_meters_to_container(
    payload: AssignMetersRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Assign meters to a container."""
    container = db.query(Container).filter(Container.id == payload.container_id).first()
    if not container:
        raise HTTPException(status_code=404, detail="Container not found")
    
    assigned = []
    errors = []
    
    for meter_id in payload.meter_ids:
        meter = db.query(Meter).filter(Meter.id == meter_id).first()
        if not meter:
            errors.append(f"Meter {meter_id} not found")
            continue
        
        # Check if already assigned to this container
        existing = (
            db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.container_id == container.id)
            .filter(ContainerMeterMap.meter_id == meter.id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .first()
        )
        if existing:
            errors.append(f"Meter {meter.meter_id} already assigned to this container")
            continue
        
        # Unassign from any other container first
        other_assignments = (
            db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.meter_id == meter.id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .all()
        )
        for oa in other_assignments:
            oa.unassigned_at = datetime.utcnow()
        
        # Create new assignment
        assignment = ContainerMeterMap(
            container_id=container.id,
            meter_id=meter.id
        )
        db.add(assignment)
        assigned.append(meter.meter_id)
        
        # Update meter status
        meter.status = "assigned"
    
    # Update container status
    if assigned:
        container.status = "loaded"
    
    db.commit()
    
    return {
        "assigned": assigned,
        "errors": errors,
        "container_id": container.id
    }


@router.post("/unassign-meters")
def unassign_meters_from_container(
    payload: UnassignMetersRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Remove meters from a container."""
    unassigned = []
    errors = []
    
    for meter_id in payload.meter_ids:
        assignment = (
            db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.container_id == payload.container_id)
            .filter(ContainerMeterMap.meter_id == meter_id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .first()
        )
        
        if not assignment:
            errors.append(f"No active assignment found for meter {meter_id}")
            continue
        
        assignment.unassigned_at = datetime.utcnow()
        unassigned.append(meter_id)
    
    # Check if container is now empty
    remaining = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == payload.container_id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .count()
    )
    
    if remaining == 0:
        container = db.query(Container).filter(Container.id == payload.container_id).first()
        if container:
            container.status = "empty"
    
    db.commit()
    
    return {
        "unassigned": unassigned,
        "errors": errors
    }


@router.post("/containers-to-truck")
def assign_containers_to_truck(
    payload: AssignContainersRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Assign containers to a truck."""
    truck = db.query(Truck).filter(Truck.id == payload.truck_id).first()
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")
    
    assigned = []
    errors = []
    
    for container_id in payload.container_ids:
        container = db.query(Container).filter(Container.id == container_id).first()
        if not container:
            errors.append(f"Container {container_id} not found")
            continue
        
        # Check if already assigned to this truck
        existing = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.truck_id == truck.id)
            .filter(TruckContainerMap.container_id == container.id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        if existing:
            errors.append(f"Container {container.container_code} already assigned to this truck")
            continue
        
        # Unassign from any other truck first
        other_assignments = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.container_id == container.id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .all()
        )
        for oa in other_assignments:
            oa.unassigned_at = datetime.utcnow()
        
        # Create new assignment
        assignment = TruckContainerMap(
            truck_id=truck.id,
            container_id=container.id
        )
        db.add(assignment)
        assigned.append(container.container_code)
        
        # Update container status
        container.status = "in_transit"
    
    # Update truck status
    if assigned:
        truck.status = "loading"
    
    db.commit()
    
    return {
        "assigned": assigned,
        "errors": errors,
        "truck_id": truck.id
    }


@router.post("/unassign-containers")
def unassign_containers_from_truck(
    payload: UnassignContainersRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Remove containers from a truck."""
    unassigned = []
    errors = []
    
    for container_id in payload.container_ids:
        assignment = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.truck_id == payload.truck_id)
            .filter(TruckContainerMap.container_id == container_id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        
        if not assignment:
            errors.append(f"No active assignment found for container {container_id}")
            continue
        
        assignment.unassigned_at = datetime.utcnow()
        unassigned.append(container_id)
        
        # Update container status
        container = db.query(Container).filter(Container.id == container_id).first()
        if container:
            container.status = "delivered"
    
    # Check if truck is now empty
    remaining = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.truck_id == payload.truck_id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .count()
    )
    
    if remaining == 0:
        truck = db.query(Truck).filter(Truck.id == payload.truck_id).first()
        if truck:
            truck.status = "available"
    
    db.commit()
    
    return {
        "unassigned": unassigned,
        "errors": errors
    }


@router.get("/meters-in-container/{container_id}")
def get_meters_in_container(
    container_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Get all meters currently assigned to a container."""
    assignments = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container_id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .all()
    )
    
    return [
        {
            "meter_id": a.meter.id,
            "meter_code": a.meter.meter_id,
            "assigned_at": a.assigned_at
        }
        for a in assignments
    ]


@router.get("/containers-on-truck/{truck_id}")
def get_containers_on_truck(
    truck_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Get all containers currently assigned to a truck."""
    assignments = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.truck_id == truck_id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .all()
    )
    
    return [
        {
            "container_id": a.container.id,
            "container_code": a.container.container_code,
            "assigned_at": a.assigned_at
        }
        for a in assignments
    ]



@router.post("/boxes-to-container")
def assign_boxes_to_container(
    payload: AssignBoxesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator),
):
    """Assign meter boxes to a container."""
    container = db.query(Container).filter(Container.id == payload.container_id).first()
    if not container:
        raise HTTPException(404, "Container not found")

    assigned = []
    errors = []

    for box_id in payload.meter_box_ids:
        box = db.query(MeterBox).filter(
            (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
        ).first()
        if not box:
            errors.append(f"Box {box_id} not found")
            continue

        existing = (
            db.query(ContainerBoxMap)
            .filter(ContainerBoxMap.container_id == container.id,
                    ContainerBoxMap.meter_box_id == box.id,
                    ContainerBoxMap.unloaded_at.is_(None))
            .first()
        )
        if existing:
            errors.append(f"Box {box.box_code} already in this container")
            continue

        # Unassign from other containers
        others = (
            db.query(ContainerBoxMap)
            .filter(ContainerBoxMap.meter_box_id == box.id,
                    ContainerBoxMap.unloaded_at.is_(None))
            .all()
        )
        for o in others:
            o.unloaded_at = datetime.utcnow()

        mapping = ContainerBoxMap(
            container_id=container.id,
            meter_box_id=box.id,
            loaded_by_user_id=current_user.id,
        )
        db.add(mapping)
        assigned.append(box.box_code)

        box.status = "containerized"
        if box.meter:
            box.meter.status = "containerized"

    if assigned:
        container.status = "loaded"
    db.commit()

    return {"assigned": assigned, "errors": errors, "container_id": container.id}


@router.post("/unassign-boxes")
def unassign_boxes_from_container(
    payload: UnassignBoxesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator),
):
    """Remove boxes from a container."""
    unassigned = []
    errors = []

    for box_id in payload.meter_box_ids:
        assignment = (
            db.query(ContainerBoxMap)
            .filter(ContainerBoxMap.container_id == payload.container_id,
                    ContainerBoxMap.meter_box_id == box_id,
                    ContainerBoxMap.unloaded_at.is_(None))
            .first()
        )
        if not assignment:
            errors.append(f"No active assignment for box {box_id}")
            continue

        assignment.unloaded_at = datetime.utcnow()
        unassigned.append(box_id)

    remaining = (
        db.query(ContainerBoxMap)
        .filter(ContainerBoxMap.container_id == payload.container_id,
                ContainerBoxMap.unloaded_at.is_(None))
        .count()
    )
    if remaining == 0:
        container = db.query(Container).filter(Container.id == payload.container_id).first()
        if container:
            container.status = "empty"

    db.commit()
    return {"unassigned": unassigned, "errors": errors}


@router.get("/boxes-in-container/{container_id}")
def get_boxes_in_container(
    container_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator),
):
    """Get all boxes currently loaded in a container."""
    assignments = (
        db.query(ContainerBoxMap)
        .filter(ContainerBoxMap.container_id == container_id,
                ContainerBoxMap.unloaded_at.is_(None))
        .all()
    )
    results = []
    for a in assignments:
        box = db.query(MeterBox).filter(MeterBox.id == a.meter_box_id).first()
        if box:
            results.append({
                "box_id": box.id,
                "box_code": box.box_code,
                "meter_id": box.meter_id,
                "meter_code": box.meter.meter_id if box.meter else None,
                "status": box.status,
                "loaded_at": a.loaded_at,
            })
    return results
