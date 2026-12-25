import base64
import io
import random
import secrets
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from utils.database import mongo

CAPTCHA_LENGTH = 6
CAPTCHA_TTL_SECONDS = 120
IMG_WIDTH, IMG_HEIGHT = 240, 70

_FONT_CANDIDATES = [
    "DejaVuSans-Bold.ttf",
    "LiberationSans-Bold.ttf",
    "arialbd.ttf",
    "Arial Bold.ttf",
    "Arial.ttf",
]

_index_ready = False


def _collection():
    """Returns the captcha collection and makes sure the auto-expiry index exists."""
    global _index_ready
    col = mongo.db.SupportCaptcha
    if not _index_ready:
        col.create_index("expireAt", expireAfterSeconds=0)
        _index_ready = True
    return col


def _get_font(size):
    for name in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _rand_color(low, high):
    return (random.randint(low, high), random.randint(low, high), random.randint(low, high))


def _draw_image(text):
    img = Image.new("RGB", (IMG_WIDTH, IMG_HEIGHT), (245, 247, 246))
    draw = ImageDraw.Draw(img)

    for _ in range(350):
        draw.point(
            (random.randint(0, IMG_WIDTH - 1), random.randint(0, IMG_HEIGHT - 1)),
            fill=_rand_color(150, 215),
        )
    for _ in range(5):
        draw.line(
            [(random.randint(0, IMG_WIDTH), random.randint(0, IMG_HEIGHT)),
             (random.randint(0, IMG_WIDTH), random.randint(0, IMG_HEIGHT))],
            fill=_rand_color(150, 210),
            width=random.randint(1, 2),
        )

    font = _get_font(42)
    slot = IMG_WIDTH // (len(text) + 1)
    for i, ch in enumerate(text):
        layer = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((12, 6), ch, font=font, fill=_rand_color(10, 90) + (255,))
        layer = layer.rotate(random.randint(-25, 25), resample=Image.BICUBIC, expand=False)
        x = slot // 2 + i * slot + random.randint(-3, 3)
        y = random.randint(2, 10)
        img.paste(layer, (x, y), layer)

    # strike-through lines drawn over the digits make simple OCR harder
    for _ in range(3):
        draw.line(
            [(random.randint(0, 30), random.randint(15, IMG_HEIGHT - 15)),
             (random.randint(IMG_WIDTH - 30, IMG_WIDTH), random.randint(15, IMG_HEIGHT - 15))],
            fill=_rand_color(60, 140),
            width=2,
        )

    img = img.filter(ImageFilter.SMOOTH)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_captcha():
    # secrets (not random) so the answer cannot be predicted
    answer = "".join(secrets.choice("0123456789") for _ in range(CAPTCHA_LENGTH))
    captcha_id = secrets.token_urlsafe(24)

    _collection().insert_one({
        "_id": captcha_id,
        "answer": answer,
        "expireAt": datetime.now(timezone.utc) + timedelta(seconds=CAPTCHA_TTL_SECONDS),
    })

    png = _draw_image(answer)
    return {
        "captchaId": captcha_id,
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
    }


def verify_captcha(captcha_id, answer):
    """Single use: the captcha is removed as soon as it is checked."""
    if not captcha_id or not answer:
        return False
    if not isinstance(captcha_id, str) or not isinstance(answer, str):
        return False

    doc = _collection().find_one_and_delete({"_id": captcha_id})
    if not doc:
        return False 

    expire_at = doc.get("expireAt")
    if expire_at is not None:
        if expire_at.tzinfo is None:
            expire_at = expire_at.replace(tzinfo=timezone.utc)
        if expire_at < datetime.now(timezone.utc):
            return False

    return secrets.compare_digest(doc["answer"], answer.strip())