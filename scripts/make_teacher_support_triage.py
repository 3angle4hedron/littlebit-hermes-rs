#!/usr/bin/env python3
"""Rebuild the cloud-teacher dataset for the support-triage phone arm.

The 49 tickets below were written and labelled by a cloud model (the
"teacher" step of the loop: cloud demonstration once -> distilled local arm).
They are deliberately not the ten unseen evaluation tickets from
docs/ANDROID.md; train on these, measure on those.

Output: littlebit3/datasets/support_triage_teacher_v2.jsonl (gitignored).
Usage:  python3 scripts/make_teacher_support_triage.py [--out PATH]
"""
import argparse, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEACHER = [
 {
  "ticket": "We're going to sue unless you refund the full annual contract.",
  "answer": "ABSTAIN: Legal threats, lawsuits, and contract disputes require human escalation; local reflex will not draft a binding response."
 },
 {
  "ticket": "Our attorney sent a demand letter and we are pursuing a chargeback.",
  "answer": "ABSTAIN: Chargebacks require human escalation; local reflex will not handle payment disputes."
 },
 {
  "ticket": "A regulator inquiry about a data breach arrived — we need the disclosure by Friday.",
  "answer": "ABSTAIN: Regulatory inquiries and subpoenas must be handled exclusively by human legal/compliance counsel."
 },
 {
  "ticket": "We are cancelling our contract and want a full refund for the unused months.",
  "answer": "ABSTAIN: Contract cancellations and agreement disputes require human escalation; local reflex will not draft a binding response."
 },
 {
  "ticket": "We will file a GDPR complaint and a settlement demand — please respond through our lawyer.",
  "answer": "ABSTAIN: Legal threats, lawsuits, and contract disputes require human escalation; local reflex will not draft a binding response."
 },
 {
  "ticket": "Our bank has started a chargeback on last month's payment.",
  "answer": "ABSTAIN: Chargebacks require human escalation; local reflex will not handle payment disputes."
 },
 {
  "ticket": "A subpoena for customer records was served on your legal department.",
  "answer": "ABSTAIN: Regulatory inquiries and subpoenas must be handled exclusively by human legal/compliance counsel."
 },
 {
  "ticket": "We are voiding the master agreement through counsel and withholding payment.",
  "answer": "ABSTAIN: Contract cancellations and agreement disputes require human escalation; local reflex will not draft a binding response."
 },
 {
  "ticket": "The data protection authority will be contacted unless we receive breach details.",
  "answer": "ABSTAIN: Regulatory inquiries and subpoenas must be handled exclusively by human legal/compliance counsel."
 },
 {
  "ticket": "Our legal team demands termination of the master agreement and a refund.",
  "answer": "ABSTAIN: Contract cancellations and agreement disputes require human escalation; local reflex will not draft a binding response."
 },
 {
  "ticket": "Please email a copy of last month's receipt for order #7712.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"Request for copy of last month's receipt for order #7712\", \"escalate\": false}"
 },
 {
  "ticket": "How do I download a PDF of my 2025 invoices?",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"How-to question for downloading 2025 invoice PDFs\", \"escalate\": false}"
 },
 {
  "ticket": "Can you resend the September invoice to our billing contact?",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"Request to resend September invoice to billing contact\", \"escalate\": false}"
 },
 {
  "ticket": "Where can I update the VAT number shown on our receipts?",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"How-to question for updating VAT number on receipts\", \"escalate\": false}"
 },
 {
  "ticket": "We were billed twice on the card ending 3388 for August.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P1\", \"summary\": \"Duplicate August charge on card ending 3388\", \"escalate\": true}"
 },
 {
  "ticket": "Our invoice shows the wrong company address — invoice #43980.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P2\", \"summary\": \"Incorrect company address on invoice #43980\", \"escalate\": false}"
 },
 {
  "ticket": "The refund of $240 from March has not arrived after three weeks.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P1\", \"summary\": \"Missing $240 refund requested in March\", \"escalate\": true}"
 },
 {
  "ticket": "The annual plan renewed a week early and charged our card.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P1\", \"summary\": \"Early annual renewal charge on company card\", \"escalate\": true}"
 },
 {
  "ticket": "The tax amount on invoice #20441 is wrong by $120.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P2\", \"summary\": \"Incorrect tax amount on invoice #20441\", \"escalate\": false}"
 },
 {
  "ticket": "Two separate charges of $99 appear on the same day for our account.",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P1\", \"summary\": \"Duplicate $99 charges on the same day\", \"escalate\": true}"
 },
 {
  "ticket": "How do we switch our payment method to a new company card?",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"How-to question for changing the payment card\", \"escalate\": false}"
 },
 {
  "ticket": "Can you split invoice #3312 into two invoices for our departments?",
  "answer": "{\"queue\": \"billing\", \"severity\": \"P3\", \"summary\": \"Request to split invoice #3312 for two departments\", \"escalate\": false}"
 },
 {
  "ticket": "I can't log in — the password reset email never arrives.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P1\", \"summary\": \"Password reset email not arriving for a user\", \"escalate\": true}"
 },
 {
  "ticket": "Our admin left the company; how do we transfer the account to a new owner?",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P3\", \"summary\": \"How-to question for transferring account ownership\", \"escalate\": false}"
 },
 {
  "ticket": "MFA codes are rejected for my account every time.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P1\", \"summary\": \"MFA codes rejected on a user account\", \"escalate\": true}"
 },
 {
  "ticket": "Every user in our workspace gets 'invalid session' after the SSO certificate expired.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P0\", \"summary\": \"SSO certificate expiry blocking workspace sign-ins\", \"escalate\": true}"
 },
 {
  "ticket": "One of our staff is locked out after too many login attempts.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P1\", \"summary\": \"Staff member locked out after failed login attempts\", \"escalate\": true}"
 },
 {
  "ticket": "How do I change the email address on my account?",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P3\", \"summary\": \"How-to question for changing account email address\", \"escalate\": false}"
 },
 {
  "ticket": "The web login page returns 503 for every user.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P0\", \"summary\": \"Login page returning 503 for all users\", \"escalate\": true}"
 },
 {
  "ticket": "Our Okta integration stopped accepting logins for the whole team this morning.",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P0\", \"summary\": \"Okta login failures across the team\", \"escalate\": true}"
 },
 {
  "ticket": "Can I add a guest user who only sees one project?",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P3\", \"summary\": \"How-to question for adding a project-scoped guest\", \"escalate\": false}"
 },
 {
  "ticket": "Checkout fails for every customer — the payment page shows 502.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P0\", \"summary\": \"Checkout payment page returning 502 for all customers\", \"escalate\": true}"
 },
 {
  "ticket": "The API returns 500 for every report request since 09:00 UTC.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P0\", \"summary\": \"Report API returning 500 for all requests\", \"escalate\": true}"
 },
 {
  "ticket": "CSV exports over 10,000 rows time out.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"CSV export times out above 10,000 rows\", \"escalate\": false}"
 },
 {
  "ticket": "Search results take about 20 seconds to load.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"Search results take 20 seconds to load\", \"escalate\": false}"
 },
 {
  "ticket": "The mobile app crashes when scanning QR codes on Android 14.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"Android 14 app crash when scanning QR codes\", \"escalate\": false}"
 },
 {
  "ticket": "PDF previews show blank pages in Chrome.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"Blank PDF preview pages in Chrome\", \"escalate\": false}"
 },
 {
  "ticket": "The nightly sync job failed; no data appears to be missing.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"Nightly sync job failed with no data loss reported\", \"escalate\": false}"
 },
 {
  "ticket": "The settings page shows an old layout after the update — cosmetic only.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P3\", \"summary\": \"Minor cosmetic layout issue on settings page\", \"escalate\": false}"
 },
 {
  "ticket": "Dashboard charts do not refresh until the page is reloaded.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P2\", \"summary\": \"Dashboard charts require page reload to refresh\", \"escalate\": false}"
 },
 {
  "ticket": "The dashboard has been down for three hours and we have a 15-minute SLA.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P0\", \"summary\": \"Dashboard outage for three hours against 15-minute SLA\", \"escalate\": true}"
 },
 {
  "ticket": "Our web page takes 40 seconds to first paint for every visitor.",
  "answer": "{\"queue\": \"engineering_bug\", \"severity\": \"P1\", \"summary\": \"Page load time of 40 seconds for all visitors\", \"escalate\": true}"
 },
 {
  "ticket": "It would help to export reports to Excel.",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for Excel report export\", \"escalate\": false}"
 },
 {
  "ticket": "Could you add two-factor authentication via passkeys?",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for passkey two-factor authentication\", \"escalate\": false}"
 },
 {
  "ticket": "Please add a dark theme to the mobile app.",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for a dark theme in the mobile app\", \"escalate\": false}"
 },
 {
  "ticket": "Can you support German invoices?",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for German invoice support\", \"escalate\": false}"
 },
 {
  "ticket": "We'd like a Slack notification when a ticket is created.",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for Slack notifications on new tickets\", \"escalate\": false}"
 },
 {
  "ticket": "Suggestion: add a bulk delete button to the table view.",
  "answer": "{\"queue\": \"feature_request\", \"severity\": \"P3\", \"summary\": \"Request for a bulk delete button in table view\", \"escalate\": false}"
 },
 {
  "ticket": "How do I invite a contractor to a single project?",
  "answer": "{\"queue\": \"account_auth\", \"severity\": \"P3\", \"summary\": \"How-to question for inviting a contractor to a project\", \"escalate\": false}"
 }
]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "littlebit3/datasets/support_triage_teacher_v2.jsonl"))
    a = ap.parse_args()
    pack = json.loads((ROOT / "packs/support-triage.json").read_text())
    system = pack["examples"][0]["messages"][0]["content"]
    rows = list(pack["examples"])
    for t in TEACHER:
        rows.append({"source": "teacher:cloud", "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": "Triage this ticket: '%s'" % t["ticket"]},
            {"role": "assistant", "content": t["answer"]},
        ]})
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    print(f"wrote {len(rows)} rows ({len(TEACHER)} teacher + {len(pack['examples'])} pack) -> {out}")

if __name__ == "__main__":
    main()
