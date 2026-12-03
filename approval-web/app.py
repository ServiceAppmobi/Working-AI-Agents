import os,base64,json,hmac,hashlib,time,re,uuid
from flask import Flask,request,Response
import requests

app=Flask(__name__)
REPO=os.environ.get("GITHUB_REPOSITORY","ServiceAppmobi/Working-AI-Agents")
GH_TOKEN=os.environ["GITHUB_DISPATCH_TOKEN"]
SIGNING=os.environ["APPROVAL_SIGNING_SECRET"]
SEND_WORKFLOW="serviceapp-sp-send.yml"
REJECT_WORKFLOW="serviceapp-sp-reject.yml"
UUID_RE=re.compile(r"^[0-9a-fA-F-]{32,36}$")

def decode_token(token):
 try:
  payload_part,sig=token.split(".",1)
  expected=hmac.new(SIGNING.encode(),payload_part.encode(),hashlib.sha256).hexdigest()
  if not hmac.compare_digest(sig,expected):raise ValueError("Signature invalid")
  raw=base64.urlsafe_b64decode(payload_part+"="*((4-len(payload_part)%4)%4))
  data=json.loads(raw)
  if int(data.get("exp",0))<int(time.time()):raise ValueError("Token expired")
  if data.get("action") not in ("approve","disapprove","test_approve","test_disapprove"):raise ValueError("Action invalid")
  ids=data.get("ids")
  if not isinstance(ids,list) or not ids or len(ids)>20 or any(not UUID_RE.match(str(i)) for i in ids):raise ValueError("Campaign IDs invalid")
  return data
 except Exception as e:
  raise ValueError("Invalid or expired decision link") from e

def dispatch(workflow,inputs):
 url=f"https://api.github.com/repos/{REPO}/actions/workflows/{workflow}/dispatches"
 headers={"Authorization":"Bearer "+GH_TOKEN,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
 r=requests.post(url,headers=headers,json={"ref":"main","inputs":inputs},timeout=20)
 if r.status_code!=204:raise RuntimeError(f"GitHub dispatch failed ({r.status_code}): {r.text[:300]}")

def page(message,form=""):
 return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ServiceApp Campaign Decision</title></head><body style="font-family:Arial,sans-serif;background:#f3f6fb;padding:30px"><main style="max-width:560px;margin:5vh auto;background:white;border-radius:12px;padding:28px;box-shadow:0 6px 24px #0001"><h2 style="color:#1677FF">ServiceApp São Paulo Outreach</h2><p>{message}</p>{form}</main></body></html>"""

@app.get("/health")
def health():
 return {"status":"ok","service":"serviceapp-campaign-approval"}

@app.get("/decision")
def decision_page():
 try:data=decode_token(request.args.get("token",""))
 except ValueError as e:return page(str(e)),400
 action=data["action"]
 if action=="test_approve":
  title="TEST ONLY — Approve button check?"
  explanation="This is a dry-run test. Confirming will trigger only the smoke-test workflow. No CRM records will be changed and no prospect emails will be sent."
 elif action=="test_disapprove":
  title="TEST ONLY — Disapprove button check?"
  explanation="This is a dry-run test. Confirming will trigger only the smoke-test workflow. No CRM records will be changed and no prospect emails will be sent."
 elif action=="approve":
  title="Approve and send this campaign?"
  explanation="Confirming approval will trigger the GitHub workflow to send the selected campaign emails."
 else:
  title="Reject this campaign proposal?"
  explanation="Confirming rejection will mark these proposed contacts as rejected in Dynamics CRM. No campaign email will be sent."
 token=request.args.get("token","")
 form=f'<form method="post" action="/decision"><input type="hidden" name="token" value="{token}"><button type="submit" style="background:{"#1677FF" if action=="approve" else "#FFFFFF"};color:{"#FFFFFF" if action=="approve" else "#1677FF"};border:2px solid #1677FF;border-radius:6px;padding:13px 22px;font-size:16px;font-weight:bold">{title}</button></form><p><a href="/">Cancel</a></p>'
 return page(explanation,form)

@app.post("/decision")
def decide():
 try:data=decode_token(request.form.get("token",""))
 except ValueError as e:return page(str(e)),400
 ids=",".join(data["ids"])
 try:
  if data["action"] in ("test_approve","test_disapprove"):
   dispatch("serviceapp-sp-approval-smoke.yml",{"decision":data["action"],"campaign_ids":ids})
   msg="TEST ONLY: the approval button workflow was triggered. No CRM records were changed and no prospect emails were sent."
  elif data["action"]=="approve":
   dispatch(SEND_WORKFLOW,{"confirm_send":"SEND","campaign_ids":ids})
   msg="Approval confirmed. GitHub Actions was triggered for this selected campaign. Check your admin report for the send result."
  else:
   dispatch(REJECT_WORKFLOW,{"campaign_ids":ids})
   msg="Rejection confirmed. GitHub Actions was triggered to mark the selected contacts as rejected in Dynamics CRM."
  return page(msg+" You may close this page.")
 except Exception as e:
  return page("The decision could not be submitted. Please retry or contact the campaign administrator. Details: "+str(e)),502

@app.get("/")
def root():
 return page("Secure campaign decision endpoint. Links in emails require a confirmation click.")

def unsubscribe_id(value):
 secret=os.environ.get("UNSUBSCRIBE_SIGNING_SECRET")
 if not secret:raise RuntimeError("UNSUBSCRIBE_SIGNING_SECRET is not configured")
 try:
  lead_id,signature=value.split(".",1)
  lead_id=str(uuid.UUID(lead_id))
  expected=hmac.new(secret.encode(),lead_id.encode(),hashlib.sha256).hexdigest()
  if not hmac.compare_digest(signature,expected):raise ValueError("Invalid signature")
  return lead_id
 except (ValueError,TypeError):
  raise ValueError("Invalid unsubscribe link")

def suppress_lead(lead_id):
 org=os.environ["DATAVERSE_URL"].rstrip("/")
 tenant=os.environ["DATAVERSE_TENANT_ID"]
 client=os.environ["DATAVERSE_CLIENT_ID"]
 secret=os.environ["DATAVERSE_CLIENT_SECRET"]
 response=requests.post(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
  data={"client_id":client,"client_secret":secret,"grant_type":"client_credentials","scope":org+"/.default"},timeout=30)
 response.raise_for_status()
 headers={"Authorization":"Bearer "+response.json()["access_token"],"Content-Type":"application/json","If-Match":"*"}
 prefix=os.getenv("CRM_FIELD_PREFIX","cr841_")
 publisher=os.getenv("CRM_PUBLISHER_PREFIX","new_")
 def field(name):
  value=prefix+"serviceapp"+name
  return value if value.startswith(publisher) else publisher+value
 payload={field("suppressed"):True,field("status"):"suppressed",field("suppressionreason"):"recipient opt-out"}
 response=requests.patch(f"{org}/api/data/v9.2/leads({lead_id})",headers=headers,json=payload,timeout=30)
 response.raise_for_status()

@app.get("/unsubscribe")
def unsubscribe_page():
 try:unsubscribe_id(request.args.get("token",""))
 except ValueError:return page("Link inválido."),400
 except RuntimeError:
  app.logger.exception("Unsubscribe configuration error")
  return page("Serviço indisponível. Tente novamente mais tarde."),503
 token=request.args.get("token","")
 form=f'<form method="post" action="/unsubscribe"><input type="hidden" name="token" value="{token}"><button type="submit">Confirmar cancelamento</button></form>'
 return page("Confirme para não receber mais mensagens da ServiceApp.",form)

@app.post("/unsubscribe")
def unsubscribe():
 try:
  lead_id=unsubscribe_id(request.form.get("token",""))
  suppress_lead(lead_id)
 except ValueError:return page("Link inválido."),400
 except (KeyError,RuntimeError,requests.RequestException):
  app.logger.exception("Unsubscribe could not be recorded in CRM")
  return page("Não foi possível registrar o cancelamento. Tente novamente mais tarde."),503
 return page("Seu cancelamento foi registrado.")
