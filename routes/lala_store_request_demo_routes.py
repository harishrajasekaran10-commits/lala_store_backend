import re
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from models.lala_store_request_demo import LalaStoreRequestDemo, DEMO_STATUSES
from utils.request import json_body

lalastore_request_demo_router = APIRouter()

EMAIL_RE = re.compile(r"^\S+@\S+\.\S+$")
MOBILE_RE = re.compile(r"^[6-9]\d{9}$")


def _s(data: dict, key: str, max_len: int = 200) -> str:
    """Trimmed, length-limited string from the payload."""
    return str(data.get(key) or "").strip()[:max_len]


# PUBLIC: called by the Request Demo page.
# Keep the path as /api/request-demo so the existing fetch() keeps working.
@lalastore_request_demo_router.post('/api/request-demo')
@lalastore_request_demo_router.post('/api/lalastore-request-demo/save')
def create_request_demo(request: Request, data: dict = Depends(json_body)):
    try:
        # honeypot: real people never fill it. Pretend success, save nothing.
        if _s(data, "website"):
            return JSONResponse({'message': 'Request received'}, status_code=201)

        name = _s(data, "name", 100)
        email = _s(data, "email", 150).lower()
        mobile = _s(data, "mobile", 10)
        when = _s(data, "when", 30)
        existing = _s(data, "existing", 5)

        if len(name) < 2:
            return JSONResponse({'message': 'Please enter your full name.'}, status_code=400)
        if not EMAIL_RE.match(email):
            return JSONResponse({'message': 'Please enter a valid email address.'}, status_code=400)
        if not MOBILE_RE.match(mobile):
            return JSONResponse({'message': 'Please enter a valid 10-digit mobile number.'}, status_code=400)
        if not when:
            return JSONResponse({'message': 'Please choose a preferred date and time.'}, status_code=400)
        if existing not in ("Yes", "No"):
            return JSONResponse({'message': 'Please tell us whether you already sell online.'}, status_code=400)

        # double-click / refresh protection
        dup = LalaStoreRequestDemo.find_recent_duplicate(mobile, when)
        if dup:
            return JSONResponse({'message': 'Request received', 'id': str(dup["_id"])}, status_code=200)

        demo = LalaStoreRequestDemo(
            name=name, email=email, mobile=mobile, when=when, existing=existing,
            company=_s(data, "company", 150),
            language=_s(data, "language", 30),
            interest=_s(data, "interest", 100),
            timeline=_s(data, "timeline", 50),
            notes=_s(data, "notes", 1000),
            ip=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", "")[:300],
        )
        result = demo.save()
        return JSONResponse({'message': 'Request received', 'id': str(result.inserted_id)}, status_code=201)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ADMIN: add your admin auth dependency to the routes below (same as the other
# /admin routes) because they return customers' phone numbers and emails.
#   /api/lalastore-request-demo/list?status=New&search=ravi&limit=25&skip=0
@lalastore_request_demo_router.get('/api/lalastore-request-demo/list')
def list_request_demos(
    status: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(25, ge=1, le=100),
    skip: int = Query(0, ge=0),
):
    if status and status not in DEMO_STATUSES:
        return JSONResponse(
            {'message': f"status must be one of: {', '.join(DEMO_STATUSES)}"},
            status_code=400,
        )
    try:
        demos, total = LalaStoreRequestDemo.find_all(status, search, limit, skip)
        return JSONResponse({
            "demos": demos, "total": total,
            "limit": limit, "skip": skip,
            "hasMore": skip + len(demos) < total,
        })
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_request_demo_router.get('/api/lalastore-request-demo/get/{demo_id}')
def get_request_demo(demo_id: str):
    try:
        demo = LalaStoreRequestDemo.find_by_id(demo_id)
        if not demo:
            return JSONResponse({'message': 'Request not found'}, status_code=404)
        return JSONResponse(demo)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_request_demo_router.put('/api/lalastore-request-demo/update/{demo_id}')
def update_request_demo(demo_id: str, payload: dict = Depends(json_body)):
    try:
        if "status" in payload and payload["status"] not in DEMO_STATUSES:
            return JSONResponse({'message': 'invalid status'}, status_code=400)
        if not LalaStoreRequestDemo.update_demo(demo_id, payload):
            return JSONResponse({'message': 'Request not found'}, status_code=404)
        return JSONResponse({'message': 'Request updated successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_request_demo_router.delete('/api/lalastore-request-demo/delete/{demo_id}')
def delete_request_demo(demo_id: str):
    try:
        if not LalaStoreRequestDemo.delete_demo(demo_id):
            return JSONResponse({'message': 'Request not found'}, status_code=404)
        return JSONResponse({'message': 'Request deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)