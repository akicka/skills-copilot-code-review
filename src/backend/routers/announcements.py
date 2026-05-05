"""Announcement endpoints for public display and teacher management."""

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from bson import ObjectId
from pydantic import BaseModel

from ..database import announcements_collection, teachers_collection

router = APIRouter(
    prefix="/announcements",
    tags=["announcements"]
)


class AnnouncementPayload(BaseModel):
    message: str
    expiration_date: str
    start_date: Optional[str] = None


def _parse_iso_date(value: str, field_name: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field_name} format. Use YYYY-MM-DD"
        ) from exc


def _validate_dates(start_date: Optional[str], expiration_date: str) -> None:
    expiration = _parse_iso_date(expiration_date, "expiration_date")

    if start_date:
        start = _parse_iso_date(start_date, "start_date")
        if start > expiration:
            raise HTTPException(
                status_code=400,
                detail="start_date cannot be later than expiration_date"
            )


def _require_teacher(username: Optional[str]) -> Dict[str, Any]:
    if not username:
        raise HTTPException(status_code=401, detail="Authentication required")

    teacher = teachers_collection.find_one({"_id": username})
    if not teacher:
        raise HTTPException(status_code=401, detail="Invalid teacher credentials")

    return teacher


def _is_announcement_active(announcement: Dict[str, Any], today: date) -> bool:
    expiration_date = _parse_iso_date(
        announcement["expiration_date"],
        "expiration_date"
    )
    if expiration_date < today:
        return False

    start_date_value = announcement.get("start_date")
    if start_date_value:
        start_date = _parse_iso_date(start_date_value, "start_date")
        if start_date > today:
            return False

    return True


def _serialize_announcement(announcement: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(announcement["_id"]),
        "message": announcement["message"],
        "start_date": announcement.get("start_date"),
        "expiration_date": announcement["expiration_date"]
    }


def _announcement_id_query(announcement_id: str) -> Dict[str, Any]:
    if ObjectId.is_valid(announcement_id):
        return {"$or": [{"_id": announcement_id}, {"_id": ObjectId(announcement_id)}]}
    return {"_id": announcement_id}


@router.get("", response_model=List[Dict[str, Any]])
def list_active_announcements() -> List[Dict[str, Any]]:
    """List active announcements for public display in the banner."""
    announcements: List[Dict[str, Any]] = []
    today = date.today()

    for announcement in announcements_collection.find({}).sort("expiration_date", 1):
        if _is_announcement_active(announcement, today):
            announcements.append(_serialize_announcement(announcement))

    return announcements


@router.get("/manage", response_model=List[Dict[str, Any]])
def list_all_announcements(teacher_username: Optional[str] = Query(None)) -> List[Dict[str, Any]]:
    """List all announcements for authenticated teachers/admins."""
    _require_teacher(teacher_username)

    announcements: List[Dict[str, Any]] = []
    for announcement in announcements_collection.find({}).sort("expiration_date", 1):
        announcements.append(_serialize_announcement(announcement))

    return announcements


@router.post("", response_model=Dict[str, Any])
def create_announcement(payload: AnnouncementPayload, teacher_username: Optional[str] = Query(None)) -> Dict[str, Any]:
    """Create a new announcement. Requires authentication."""
    _require_teacher(teacher_username)

    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")

    _validate_dates(payload.start_date, payload.expiration_date)

    document: Dict[str, Any] = {
        "message": message,
        "expiration_date": payload.expiration_date
    }

    if payload.start_date:
        document["start_date"] = payload.start_date

    result = announcements_collection.insert_one(document)
    created = announcements_collection.find_one({"_id": result.inserted_id})
    if not created:
        raise HTTPException(status_code=500, detail="Failed to create announcement")

    return _serialize_announcement(created)


@router.put("/{announcement_id}", response_model=Dict[str, Any])
def update_announcement(
    announcement_id: str,
    payload: AnnouncementPayload,
    teacher_username: Optional[str] = Query(None)
) -> Dict[str, Any]:
    """Update an announcement. Requires authentication."""
    _require_teacher(teacher_username)

    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")

    _validate_dates(payload.start_date, payload.expiration_date)

    id_query = _announcement_id_query(announcement_id)
    current = announcements_collection.find_one(id_query)
    if not current:
        raise HTTPException(status_code=404, detail="Announcement not found")

    set_updates: Dict[str, Any] = {
        "message": message,
        "expiration_date": payload.expiration_date
    }
    update_operations: Dict[str, Any] = {"$set": set_updates}

    if payload.start_date:
        set_updates["start_date"] = payload.start_date
    else:
        update_operations["$unset"] = {"start_date": ""}

    announcements_collection.update_one(id_query, update_operations)

    updated = announcements_collection.find_one(id_query)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update announcement")

    return _serialize_announcement(updated)


@router.delete("/{announcement_id}", response_model=Dict[str, str])
def delete_announcement(announcement_id: str, teacher_username: Optional[str] = Query(None)) -> Dict[str, str]:
    """Delete an announcement. Requires authentication."""
    _require_teacher(teacher_username)

    result = announcements_collection.delete_one(_announcement_id_query(announcement_id))
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Announcement not found")

    return {"message": "Announcement deleted"}
