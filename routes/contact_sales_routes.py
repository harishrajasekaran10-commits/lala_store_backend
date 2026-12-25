from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse

from datetime import datetime
from bson import ObjectId, json_util

import os
import logging
import threading
import smtplib
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

# TODO: adjust this import to wherever your ContactSales model lives
from models.contact_sales import ContactSales

from routers.lalastore_captcha import verify_captcha

logger = logging.getLogger(__name__)

contactsalesdata_router = APIRouter()

ALLOWED_ORIGINS = {
    "https://lalamystore.com",
    "http://localhost:3002"
}

@contactsalesdata_router.post("/api/store-contactsales/save")
async def handle_contactsales(request: Request):
    try:
        origin = request.headers.get("origin")
        if origin not in ALLOWED_ORIGINS:
            return JSONResponse(
                content={"status": False, "message": "Forbidden"},
                status_code=403
            )

        data = await request.json()
        print("data---->",data)
        
        if not verify_captcha(data.pop("captchaId", None), data.pop("captchaAnswer", None)):
            return JSONResponse(
                content={"status": False, "message": "Invalid or expired captcha"},
                status_code=400
            )

        return create_contactsalesdata(data)

    except Exception as e:
        return JSONResponse(
            content={
                "status": False,
                "message": str(e)
            },
            status_code=500
        )
        
def create_contactsalesdata(data):
    email = data.get('email')
    first_name = data.get('firstName')
    last_name = data.get('lastName')
    phone = data.get('phone')
    query = data.get('query') or "Not Given"

    # Save contact data to database first
    data["CreateAt"] = datetime.now()
    # data["UpdateAt"] = None
    contactsalesdata = ContactSales.from_json(data)
    contactsalesdata.save()

    # # Send emails in the background
    # email_thread = threading.Thread(
    #     target=send_contactsales_emails_background,
    #     args=(email, first_name, last_name, phone, query),
    #     daemon=True
    # )
    # email_thread.start()

    return JSONResponse({"message": "Contact created successfully"}, status_code=201)


def send_contactsales_emails_background(email, first_name, last_name, phone, query):
    sender_email = os.getenv("SMTP_DOMAIN_EMAIL")
    sender_password = os.getenv("SMTP_DOMAIN_PASSWORD")
    receiver_email = 'sabari@nandalalainfotech.com'
    subject_admin = 'Lalamystore Subscription Plan Request'
    subject_client = 'Thank You for Subscribing to Lalamystore'

    try:
        # Create email content for admin
        message_admin = MIMEMultipart("alternative")
        message_admin["Subject"] = subject_admin
        message_admin["From"] = sender_email
        message_admin["To"] = receiver_email
        with open('logoheader.png', 'rb') as f:
                 img = MIMEImage(f.read())
                 img.add_header('Content-ID', '<logoheader.png>')
                 message_admin.attach(img)

        # Email body in table format for admin
        email_content_admin = f"""
        <html>
        <body>
            <h2 style="color: #07ad7b;">Customer Contact Info</h2>
            <table border="1" style="border-collapse: collapse; width: 50%;">
                <tr>
                    <td style="padding: 8px; white-space: nowrap; font-weight: bold; font-family: 'Poppins', sans-serif; background-color: #f0f0f0;">First Name</td>
                    <td style="padding: 8px;">{first_name}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; white-space: nowrap; font-weight: bold; font-family: 'Poppins', sans-serif; background-color: #f0f0f0;">Last Name</td>
                    <td style="padding: 8px;">{last_name}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; white-space: nowrap; font-weight: bold; font-family: 'Poppins', sans-serif; background-color: #f0f0f0;">Email</td>
                    <td style="padding: 8px;">{email}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; white-space: nowrap; font-weight: bold; font-family: 'Poppins', sans-serif; background-color: #f0f0f0;">Phone Number</td>
                    <td style="padding: 8px;">{phone}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; white-space: nowrap; font-weight: bold; font-family: 'Poppins', sans-serif; background-color: #f0f0f0;">Additional Information</td>
                    <td style="padding: 8px;">{query}</td>
                </tr>
            </table>
             <p style="padding-top:1rem; padding-botton:1rem;">Best regards,</p>
            <a href="https://lalamystore.com/contactus.html" target="_blank">
            <img src="cid:logoheader.png" alt="Logo" style="width:150px;height:auto;" />
            </a>
        </body>
        </html>
        """

        # Attach the email content for admin
        message_admin.attach(MIMEText(email_content_admin, "html"))

        # Send email to admin using SMTP_SSL
        with smtplib.SMTP_SSL('smtpout.secureserver.net', 465) as server:
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, receiver_email, message_admin.as_string())

        # Create email content for client
        message_client = MIMEMultipart("alternative")
        message_client["Subject"] = subject_client
        message_client["From"] = sender_email
        message_client["To"] = email
        message_client["Cc"] = receiver_email
        with open('logoheader.png', 'rb') as f:
                 img = MIMEImage(f.read())
                 img.add_header('Content-ID', '<logoheader.png>')
                 message_client.attach(img)
        email_content_client = f"""
        <html>
        <body>
            <p style="font-size: 16px; font-weight: bold;">Hi {first_name},</p>
            <p>Thank you for choosing Lalamystore!</p>
            <p>We've successfully received your details, and our sales experts will connect with you shortly.</p>
            <p>We're happy to have you with us and excited to support your business!</p>
            <p style="padding-top:1rem;">Best regards,</p>
            <p style="font-size: 1rem;font-weight: bold;">Sales Team - Lalamystore</p>
            <a href="https://lalamystore.com/contactus.html" target="_blank">
            <img src="cid:logoheader.png" alt="Logo" style="width:180px; height:auto;" />
            </a>
        </body>
        </html>
        """
        print("11111111111")

        # Attach the email content for client
        message_client.attach(MIMEText(email_content_client, "html"))

        # Send email to client using SMTP_SSL
        print("receiver_email---->",receiver_email)
        with smtplib.SMTP_SSL('smtpout.secureserver.net', 465) as server:
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, [email, receiver_email], message_client.as_string())

        logger.info(f"Contact sales emails sent successfully for {email}")

    except Exception as e:
        logger.error(f"Failed to send contact sales emails for {email}: {str(e)}")


# =====================================================================
# ADMIN PANEL ROUTES (new): list, update, delete
# Used by src/components/admin/ContactSalesAdmin.tsx
# Uses the existing ContactSales model methods (pymongo): get_allAdmin, find_one, delete
# and the new ContactSales.update.
# NOTE: add your admin auth on these routes (same as your demo-request admin routes).
# =====================================================================
from datetime import timezone

ALLOWED_CONTACTSALES_STATUS = {
    "New", "Contacted", "Scheduled", "Completed", "Purchased", "Dropped", "No Show",
}


def _iso(v):
    # CreateAt / UpdateAt may be a datetime or a plain string
    if not v:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def _serialize_contactsales(c):
    # c is a plain MongoDB document (dict)
    return {
        "_id": str(c.get("_id")),
        "firstName": c.get("firstName") or "",
        "lastName": c.get("lastName") or "",
        "email": c.get("email") or "",
        "phone": c.get("phone") or "",
        "query": c.get("query") or "",
        "status": c.get("status") or "New",  # old records have no status -> Pending
        "adminNotes": c.get("adminNotes") or "",
        "CreateAt": _iso(c.get("CreateAt")),
        "UpdateAt": _iso(c.get("UpdateAt")),
    }


@contactsalesdata_router.get("/api/store-contactsales/list")
async def list_contactsales(limit: int = 100, skip: int = 0):
    try:
        limit = max(1, min(limit, 500))
        skip = max(0, skip)
        # existing model method: newest first (sorted by CreateAt), no date filter
        clients, total = ContactSales.get_allAdmin(skip, limit, "")
        items = [_serialize_contactsales(c) for c in clients]
        return JSONResponse({"status": True, "contactsales": items, "total": total})
    except Exception as e:
        logger.exception("Failed to list contact sales")  # full traceback in the backend console
        return JSONResponse({"status": False, "message": str(e)}, status_code=500)


@contactsalesdata_router.put("/api/store-contactsales/update/{contact_id}")
async def update_contactsales(contact_id: str, request: Request):
    try:
        if not ObjectId.is_valid(contact_id):
            return JSONResponse({"status": False, "message": "Invalid id"}, status_code=400)
        oid = ObjectId(contact_id)

        body = await request.json()
        if "status" not in body and "adminNotes" not in body:
            return JSONResponse({"status": False, "message": "Nothing to update"}, status_code=400)

        if not ContactSales.find_one(oid):
            return JSONResponse({"status": False, "message": "Not found"}, status_code=404)

        fields = {}
        if "status" in body:
            if body["status"] not in ALLOWED_CONTACTSALES_STATUS:
                return JSONResponse({"status": False, "message": "Invalid status"}, status_code=400)
            fields["status"] = body["status"]
        if "adminNotes" in body:
            fields["adminNotes"] = str(body["adminNotes"] or "")[:1000]
        fields["UpdateAt"] = datetime.now(timezone.utc)

        ContactSales.update(oid, fields)
        updated = ContactSales.find_one(oid)
        return JSONResponse({"status": True, "contactsales": _serialize_contactsales(updated)})
    except Exception as e:
        logger.exception(f"Failed to update contact sales {contact_id}")
        return JSONResponse({"status": False, "message": str(e)}, status_code=500)


@contactsalesdata_router.delete("/api/store-contactsales/delete/{contact_id}")
async def delete_contactsales(contact_id: str):
    try:
        if not ObjectId.is_valid(contact_id):
            return JSONResponse({"status": False, "message": "Invalid id"}, status_code=400)
        result = ContactSales.delete(ObjectId(contact_id))
        if result.deleted_count == 0:
            return JSONResponse({"status": False, "message": "Not found"}, status_code=404)
        return JSONResponse({"status": True, "message": "Deleted"})
    except Exception as e:
        logger.exception(f"Failed to delete contact sales {contact_id}")
        return JSONResponse({"status": False, "message": str(e)}, status_code=500)