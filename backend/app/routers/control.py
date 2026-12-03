from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import List

from .. import models, schemas
from ..database import get_db
from ..services.mqtt_service import publish_command
from ..services.live_stream import build_runtime_snapshot, broadcast_live_state

router = APIRouter(
    prefix="/api/control",
    tags=["control"],
)

@router.get("/schedule", response_model=List[schemas.ControlCommandResponse])
def get_pending_commands(device_id: str, db: Session = Depends(get_db)):
    commands = db.query(models.ControlCommand).filter(
        models.ControlCommand.device_id == device_id,
        models.ControlCommand.status == "PENDING"
    ).all()
    
    # Mark as executed once fetched by the device
    for cmd in commands:
        cmd.status = "EXECUTED"
    db.commit()
    
    return commands

@router.post("/command", response_model=schemas.ControlCommandResponse)
def create_command(cmd: schemas.ControlCommandCreate, db: Session = Depends(get_db)):
    db_cmd = models.ControlCommand(**cmd.model_dump())
    db.add(db_cmd)
    db.commit()
    db.refresh(db_cmd)
    try:
        publish_command(cmd.device_id, cmd.command_type)
    except Exception as e:
        print(f"[WARN] Failed to push MQTT command: {e}")
    broadcast_live_state(cmd.device_id, db)
    return db_cmd

@router.get("/runtime")
def get_motor_runtime(device_id: str, db: Session = Depends(get_db)):
    return build_runtime_snapshot(device_id, db)


