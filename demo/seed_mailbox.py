"""Fill the demo mailbox with a realistic morning's worth of email.

Nothing here is real. The mix is deliberate: about half is noise the headers
alone can dispose of, a few are answerable without a person, and the rest are
the ones a policy should hold back - money, clients, anything ambiguous.

    python demo/seed_mailbox.py
    python demo/seed_mailbox.py --host localhost --port 8525 --limit 5
"""

from __future__ import annotations

import argparse
import os
import smtplib
import sys
import time
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()

DEFAULT_HOST = os.getenv("DEMO_SMTP_HOST", "localhost")
DEFAULT_PORT = int(os.getenv("DEMO_SMTP_PORT", "8525"))
DEFAULT_TO = os.getenv("IMAP_USER", "me@example.com")

BULK = {"List-Unsubscribe": "<https://example.invalid/unsubscribe>"}
AUTOMATED = {"Auto-Submitted": "auto-generated"}

# (from, subject, body, extra headers)
MESSAGES: list[tuple[str, str, str, dict[str, str]]] = [
    # --- worth a person's attention -----------------------------------------
    (
        "Oksana Palenko <oksana@atlasfoods.example>",
        "Рахунок за березень",
        "Доброго дня! Бухгалтерія просить рахунок за березень до п'ятниці, "
        "інакше оплата зсунеться на наступний місяць. Реквізити ті самі. Дякую!",
        {},
    ),
    (
        "Daniel Weber <d.weber@northbridge.example>",
        "Contract renewal - two questions before we sign",
        "We are ready to renew for another year. Two things: can the SLA response "
        "time go from 8 hours to 4, and does the price hold if we add two seats "
        "mid-term? Happy to jump on a call.",
        {},
    ),
    (
        "Tanya Kovalenko <tanya@boltrecruiting.example>",
        "Senior AI Engineer role - are you open?",
        "Hi Serhiy, I came across your GitHub. We are hiring a Senior AI Engineer, "
        "fully remote, EUR 85-110k. Would you be open to a 20 minute chat this week?",
        {},
    ),
    (
        "Priya Raman <priya@lumenlabs.example>",
        "Following up on the integration doc",
        "Sent the integration doc over last Tuesday. Any thoughts before we lock "
        "the scope on Friday?",
        {},
    ),
    (
        "Marko Hrytsenko <marko@friends.example>",
        "Пиво в п'ятницю?",
        "Здоров! Ми збираємось у п'ятницю о 19:00 на Подолі. Ти з нами?",
        {},
    ),
    (
        "billing@cloudhosted.example",
        "Your invoice INV-88120 is overdue",
        "Invoice INV-88120 for 240 EUR was due on 28 February. Please arrange a "
        "wire transfer to the account on the invoice to avoid suspension.",
        {},
    ),
    (
        "Anna Lysenko <anna@brightpath.example>",
        "quick question",
        "Hi, quick question about the thing we discussed last month. Is that still "
        "the plan or has something changed?",
        {},
    ),
    (
        "Support <help@paydesk.example>",
        "Re: refund for the duplicate charge",
        "We have reviewed the case and can refund one of the two charges of 29 EUR. "
        "Please confirm the IBAN we should send it to.",
        {},
    ),
    (
        "Jakub Nowak <jakub@dataroom.example>",
        "Speaking slot at the March meetup",
        "We have a 25 minute slot open on 19 March. Topic is yours. Interested?",
        {},
    ),
    (
        "Iryna <iryna@studioform.example>",
        "Logo files",
        "Attaching the final logo files. Let me know if you need other formats.",
        {},
    ),
    # --- machines talking to you --------------------------------------------
    (
        "GitHub <noreply@github.example>",
        "[sergiyclas/ai-inbox-triage] CI failed on main",
        "The workflow CI failed on commit dcc843e. View the run for details.",
        {},
    ),
    (
        "Cloud Monitoring <alerts@cloudhosted.example>",
        "[RESOLVED] High memory on worker-02",
        "worker-02 memory returned to normal at 04:12 UTC after 9 minutes.",
        AUTOMATED,
    ),
    (
        "no-reply@bank.example",
        "Card transaction 412.00 UAH",
        "A card transaction of 412.00 UAH at SILPO was authorised at 18:44.",
        AUTOMATED,
    ),
    (
        "postmaster@mail.example",
        "Undelivered Mail Returned to Sender",
        "The message to unknown@nowhere.example could not be delivered: 550 no such user.",
        AUTOMATED,
    ),
    (
        "Calendar <no-reply@calendar.example>",
        "Invitation: Design sync @ Thu 14:00",
        "Design sync, Thursday 14:00-14:45, with priya@lumenlabs.example.",
        AUTOMATED,
    ),
    # --- noise the headers can dispose of -----------------------------------
    (
        "Weekly Dev Digest <news@devweekly.example>",
        "This week in Python 3.14",
        "Free-threading lands, plus twelve links you should read this week.",
        BULK,
    ),
    (
        "The Product Letter <hello@productletter.example>",
        "How five teams cut onboarding time in half",
        "Case studies, a template, and our upcoming webinar.",
        BULK,
    ),
    (
        "Conference Updates <info@aisummit.example>",
        "Early bird ends Friday",
        "Save 30 percent on AI Summit tickets. Ends Friday at midnight.",
        BULK,
    ),
    (
        "Deals <offers@gadgetstore.example>",
        "Your weekly deals are here",
        "Up to 60 percent off keyboards, monitors and cables.",
        BULK,
    ),
    (
        "Community <digest@devforum.example>",
        "8 new replies in threads you follow",
        "Someone answered your question about IMAP idle timeouts.",
        BULK,
    ),
    (
        "SEO Growth <partners@rankfast.example>",
        "Partnership opportunity for your platform",
        "I represent an agency and would like to discuss backlink packages that "
        "will boost your rankings in 30 days. Reply for our price list.",
        {},
    ),
    (
        "WINNER NOTIFICATION <claims@prize-department.example>",
        "CONGRATULATIONS!!! YOU HAVE BEEN SELECTED",
        "You have been selected to receive 850,000 USD. Send your bank details and "
        "a processing fee of 199 USD to claim your prize today!!!",
        {},
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST, help="SMTP host of the demo mailbox")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="SMTP port")
    parser.add_argument("--to", default=DEFAULT_TO, help="mailbox to deliver to")
    parser.add_argument("--limit", type=int, help="send only the first N messages")
    parser.add_argument("--delay", type=float, default=0.2, help="seconds between messages")
    return parser.parse_args()


def build(sender: str, subject: str, body: str, headers: dict[str, str], to: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    for name, value in headers.items():
        message[name] = value
    message.set_content(body)
    return message


def main() -> int:
    args = parse_args()
    messages = MESSAGES[: args.limit] if args.limit else MESSAGES
    print(f"Delivering {len(messages)} messages to {args.to} via {args.host}:{args.port}\n")

    failures = 0
    for index, (sender, subject, body, headers) in enumerate(messages, start=1):
        try:
            with smtplib.SMTP(args.host, args.port, timeout=20) as server:
                server.send_message(build(sender, subject, body, headers, args.to))
            status = "ok"
        except (smtplib.SMTPException, OSError) as exc:
            failures += 1
            status = f"failed: {exc}"
        print(f"{index:>3}/{len(messages)}  {subject[:52]:<54} {status}")
        time.sleep(args.delay)

    print(f"\nDone. {len(messages) - failures} delivered, {failures} failed.")
    print("The scheduler picks them up within five minutes, or trigger it from n8n.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
