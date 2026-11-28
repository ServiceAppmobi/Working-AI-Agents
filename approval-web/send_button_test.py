import os,base64,json,hmac,hashlib,time,requests
from urllib.parse import quote
BASE=os.environ["APPROVAL_BASE_URL"].rstrip("/")
SECRET=os.environ["APPROVAL_SIGNING_SECRET"]
TO=os.environ["ADMIN_EMAIL"]
KEY=os.environ["RESEND_API_KEY"]
FROM=os.environ["EMAIL_FROM"]
TEST_ID="00000000-0000-4000-8000-000000000001"
def make_token(action):
    payload={"ids":[TEST_ID],"action":action,"exp":int(time.time())+3600}
    raw=json.dumps(payload,separators=(",",":"),sort_keys=True).encode()
    part=base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig=hmac.new(SECRET.encode(),part.encode(),hashlib.sha256).hexdigest()
    return part+"."+sig
approve=BASE+"/decision?token="+quote(make_token("test_approve"))
disapprove=BASE+"/decision?token="+quote(make_token("test_disapprove"))
html=f"""<!doctype html><html><body style="margin:0;background:#edf2f7;font-family:Arial,sans-serif;padding:24px">
<div style="max-width:640px;margin:auto;background:#fff;border-radius:20px;padding:32px">
<h1 style="color:#0b1729">ServiceApp — test przycisków</h1>
<p>To jest raport testowy. Kliknij jeden przycisk, a następnie potwierdź decyzję na stronie.</p>
<p style="color:#a33;font-weight:bold">TEST ONLY — żaden kontakt CRM nie zostanie zmieniony i żaden e-mail do potencjalnych klientów nie zostanie wysłany.</p>
<p style="margin:28px 0"><a href="{approve}" style="display:inline-block;background:#1677FF;color:white;text-decoration:none;padding:14px 26px;border-radius:6px;font-weight:bold">Approve — TEST</a></p>
<p><a href="{disapprove}" style="display:inline-block;background:white;color:#1677FF;border:2px solid #1677FF;text-decoration:none;padding:12px 24px;border-radius:6px;font-weight:bold">Disapprove — TEST</a></p>
<p style="font-size:12px;color:#667">Linki wygasają za godzinę. Każdy przycisk uruchamia wyłącznie workflow smoke-test.</p>
</div></body></html>"""
r=requests.post("https://api.resend.com/emails",headers={"Authorization":"Bearer "+KEY},json={"from":FROM,"to":[TO],"subject":"ServiceApp — test przycisków Approve / Disapprove","html":html,"text":"Raport testowy. Kliknięcia uruchamiają wyłącznie dry-run; bez zmian CRM i bez wysyłki do leadów."},timeout=30)
r.raise_for_status()
print("Test decision email sent to admin only:",r.json().get("id"))
