# utils/request.py
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from utils.images import has_image_url, resolve_image_urls


async def json_body(request: Request) -> dict:
    """JSON body as a dict; {} when it is missing or invalid (like Flask's get_json(force=True, silent=True)).

    Image URLs from our own responses (/api/lalastore-image/...) are swapped
    back for the stored base64 image, so saving a record that was read from
    the API keeps its images (see utils/images.py)."""
    try:
        data = await request.json()
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    if has_image_url(data):
        data = await run_in_threadpool(resolve_image_urls, data)
    return data
