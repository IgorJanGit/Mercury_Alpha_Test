#!/usr/bin/env python3
"""Email notifier for pipeline — alerts on 401 errors, token limits, and completion."""

import sys
from datetime import datetime
from pathlib import Path

RECIPIENT = "igorjanottibusiness@gmail.com"

def check_for_401_error(output: str) -> bool:
    """Check if output contains OAuth 401 error."""
    return "401" in output and "OAuth" in output and "expired" in output

def check_for_token_limit(output: str) -> bool:
    """Check if output contains token limit error."""
    keywords = ["budget", "limit", "quota", "rate_limit", "token", "exceeded"]
    return any(kw in output.lower() for kw in keywords) and any(err in output.lower() for err in ["error", "limit", "exceeded"])

def send_email(subject: str, body: str, recipient: str = RECIPIENT) -> None:
    """Log email to file for browser automation to send via Gmail."""
    email_log = Path(__file__).parent.parent / "data" / "email_queue.log"
    email_log.parent.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().isoformat()
    with open(email_log, "a") as f:
        f.write(f"\n{'='*60}\n[{timestamp}] TO: {recipient}\nSUBJECT: {subject}\n{body}\n")
    print(f"📧 Email queued: {subject}")

def notify_completion(stats: str) -> None:
    """Send pipeline completion notification."""
    send_email(
        subject="✅ Pipeline Run Complete",
        body=f"Your pipeline has finished successfully.\n\n{stats}\n\nCheck the dashboard for details."
    )
    print("\n✅ PIPELINE COMPLETE - Completion email sent")

def notify_token_limit(error_msg: str) -> None:
    """Send token limit alert."""
    send_email(
        subject="⚠️ Token Limit Reached",
        body=f"Your pipeline has hit a token or rate limit.\n\nError: {error_msg}\n\nPlease check your API quota and restart when ready."
    )
    print(f"\n⚠️ TOKEN LIMIT - Alert sent to {RECIPIENT}")
    sys.exit(1)

def notify_oauth_error(error_msg: str) -> None:
    """Send OAuth authentication error."""
    send_email(
        subject="🔐 OAuth Token Expired",
        body=f"Your authentication token has expired.\n\nError: {error_msg}\n\nPlease re-authenticate and restart the pipeline."
    )
    print(f"\n🔐 OAUTH ERROR - Alert sent to {RECIPIENT}")
    sys.exit(1)

if __name__ == "__main__":
    # Usage: python error_handler.py --completion "<stats>"
    # Usage: python error_handler.py --error "<error_output>"
    if len(sys.argv) > 2:
        mode = sys.argv[1]
        content = sys.argv[2]

        if mode == "--completion":
            notify_completion(content)
        elif mode == "--error":
            if check_for_401_error(content):
                notify_oauth_error(content)
            elif check_for_token_limit(content):
                notify_token_limit(content)
            else:
                send_email("❌ Pipeline Error", f"Pipeline encountered an error:\n{content}")
