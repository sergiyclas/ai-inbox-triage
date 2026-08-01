"""Post a batch of sample tickets to the n8n webhook.

Roughly a third of them are written to be ambiguous on purpose, so the
human-in-the-loop branch fires during a demo instead of everything being routed
automatically.

    python demo/send_tickets.py
    python demo/send_tickets.py --limit 5 --delay 0.5
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import httpx
from dotenv import load_dotenv

load_dotenv()

DEFAULT_URL = os.getenv("N8N_WEBHOOK_URL", "http://localhost:8578/webhook/ticket")

# (subject, body). The comment marks what the batch is meant to exercise.
TICKETS: list[tuple[str, str]] = [
    # --- unmistakable, should be routed automatically ------------------------
    (
        "I was charged twice for my subscription",
        "My statement shows two identical charges of 29 USD on 3 March for the Pro plan. "
        "Please refund the duplicate one, the order reference is INV-90412.",
    ),
    (
        "Card declined but money left my account",
        "Checkout said the payment failed, then my bank showed a pending charge of 149 USD. "
        "Has the order gone through or should I pay again?",
    ),
    (
        "Please cancel my plan and refund this month",
        "I upgraded by mistake three days ago and have not used the plan since. "
        "Cancel the subscription and refund the 79 USD charge.",
    ),
    (
        "Refund for an order that never arrived",
        "Order 22841 was marked delivered two weeks ago but nothing arrived. "
        "The courier confirmed it was lost. I would like my money back.",
    ),
    (
        "Export to CSV crashes on large reports",
        "Exporting a report with more than about 50000 rows fails with a 500 error every time. "
        "Smaller exports work. This has happened on Chrome and Firefox.",
    ),
    (
        "Two-factor codes are rejected",
        "The authenticator app codes are refused at login even though the clock is in sync. "
        "I have been locked out of the account since this morning.",
    ),
    (
        "API returns 401 after rotating the key",
        "I rotated the API key in the dashboard and every request now returns 401, "
        "including with the new key. The old key still works, which is worrying.",
    ),
    (
        "Webhook deliveries stopped overnight",
        "We have received no webhook deliveries since 02:00 UTC. "
        "The endpoint is up and answering 200 to manual requests.",
    ),
    (
        "Invoice needs our VAT number",
        "Our finance team cannot process invoice INV-88120 because it is missing our VAT number. "
        "Can you reissue it with GB123456789 on it?",
    ),
    (
        "How do I add a teammate to my workspace?",
        "I cannot find the place to invite a colleague. We are on the Team plan.",
    ),
    (
        "Dark mode text is unreadable",
        "In dark mode the secondary text on the settings page is grey on grey. "
        "Not urgent, but it is hard to read.",
    ),
    (
        "EARN $5000 A WEEK FROM HOME!!!",
        "Click here now to discover the secret method banks do not want you to know. "
        "Limited spots, act fast, no experience needed!!!",
    ),
    (
        "Your domain registration is expiring",
        "Final notice regarding your domain listing. Send payment of 89 USD today to the account "
        "below to remain listed in the international registry.",
    ),
    (
        "Partnership opportunity for your platform",
        "Hi, I represent an SEO agency and would like to discuss backlink packages "
        "that will boost your rankings in 30 days. Reply for our price list.",
    ),
    (
        "Billed for seats we removed",
        "We removed four seats last month but this month's invoice still charges for twelve. "
        "Please correct the invoice and credit the difference.",
    ),
    (
        "Data import silently drops rows",
        "Importing a 12000 row CSV reports success but only about 9000 rows appear. "
        "No error is shown anywhere, which makes it hard to trust the importer.",
    ),
    (
        "Where can I download my invoices?",
        "I need last year's invoices for our accountant. Is there an archive somewhere?",
    ),
    (
        "Password reset email never arrives",
        "I have requested a reset four times today. Nothing in inbox or spam. "
        "Other emails from you arrive fine.",
    ),
    # --- deliberately vague, should land on the approval page ----------------
    (
        "something is wrong with my thing",
        "it stopped working yesterday and i am not sure what to do about it, please help",
    ),
    (
        "question",
        "hi, quick question about the thing we discussed, is that still the case?",
    ),
    (
        "Not sure who to ask",
        "We are re-evaluating our setup for next quarter and a few things came up. "
        "Would someone be able to walk us through the options?",
    ),
    (
        "This is unacceptable",
        "Third time this month. I have had enough and I want this sorted out today.",
    ),
    (
        "Follow-up on last week",
        "Following up on the conversation from last week, has there been any movement?",
    ),
    (
        "It says error",
        "There is an error. I took a screenshot but the form would not let me attach it.",
    ),
    (
        "Account thing",
        "Can you check my account please, something looks off compared to last month.",
    ),
    (
        "Re: your reply",
        "Thanks for getting back to me. So does that mean I still get charged or not?",
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL, help="n8n webhook URL")
    parser.add_argument("--delay", type=float, default=1.5, help="seconds between tickets")
    parser.add_argument("--limit", type=int, help="send only the first N tickets")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    tickets = TICKETS[: args.limit] if args.limit else TICKETS
    print(f"Sending {len(tickets)} tickets to {args.url}\n")

    failures = 0
    for index, (subject, body) in enumerate(tickets, start=1):
        try:
            response = httpx.post(
                args.url, json={"subject": subject, "body": body}, timeout=30.0
            )
            response.raise_for_status()
            status = "ok"
        except httpx.HTTPError as exc:
            failures += 1
            status = f"failed: {exc}"
        print(f"{index:>3}/{len(tickets)}  {subject[:52]:<54} {status}")
        if index < len(tickets):
            time.sleep(args.delay)

    print(f"\nDone. {len(tickets) - failures} accepted, {failures} failed.")
    print("Open http://localhost:8501/approvals for the tickets awaiting review.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
