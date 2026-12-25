import traceback
import requests

# ================= FILL THESE =================
SMS_AUTH_KEY = "400768AUFWkIqRC25D67f640eaP1"
SMS_SENDER_ID = "NDLALA"
SMS_API_URL = "https://api.msg91.com/api/v5/flow"   # same URL your invoice reminder uses
SMS_TEMPLATE_ID_OTP = "6ae5c5474babe3a8930c9ed2"   # MSG91 Flow/Template ID of your approved OTP template
# ==============================================
# OTP template text in MSG91 should look like:
#   Your LALA Store OTP is ##var1##. Valid for 5 minutes.


def send_otp_sms(mobile: str, otp: str) -> tuple[bool, str]:
    """Send the OTP using the MSG91 Flow API. Returns (ok, message)."""
    try:
        mobile = (mobile or "").strip()
        if not mobile:
            return False, "Mobile number missing"

        if not (SMS_AUTH_KEY and SMS_SENDER_ID and SMS_TEMPLATE_ID_OTP) or SMS_AUTH_KEY.startswith("PASTE_"):
            return False, "SMS credentials not configured (auth key / sender id / template id)"

        payload = {
            "sender": SMS_SENDER_ID,
            "short_url": "0",
            "mobiles": f"91{mobile}",
            "flow_id": SMS_TEMPLATE_ID_OTP,
            "var1": otp,
        }
        headers = {"Content-Type": "application/json", "authkey": SMS_AUTH_KEY}

        response = requests.post(SMS_API_URL, json=payload, headers=headers, timeout=10)
        print(f"[SMS] MSG91 status={response.status_code} mobile={mobile} reply={response.text}")

        try:
            data = response.json()
        except ValueError:
            data = {}

        if response.status_code in (200, 201) and str(data.get("type", "")).lower() == "success":
            return True, "sent"

        return False, str(data.get("message") or response.text or "SMS provider error")

    except Exception as e:
        print(f"Error sending OTP SMS: {e}")
        print(traceback.format_exc())
        return False, "Could not send SMS"