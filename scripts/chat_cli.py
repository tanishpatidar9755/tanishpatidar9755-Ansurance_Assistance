"""Login-free terminal CLI to chat with the Insurance Billing Assistant."""

from app.agent import BillingAgentRunner
from app.config import get_settings
from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.logging_config import configure_logging
from app.services import session_service


def main() -> None:
    """Run an interactive login-free terminal chat loop with conversational verification."""
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db(settings.database_path)
    seed_synthetic_data(settings.database_path)

    session = session_service.create_anonymous_session(settings.database_path)
    runner = BillingAgentRunner()

    print("=== Insurance Billing Assistant CLI ===")
    print("Demo member: MEM12345 | DOB: 15/08/1998 | ZIP: 462001 (Medical or Dental Insurance)")
    print("Type 'exit' to quit.\n")
    print("Assistant: Hi! How can I help you today?\n")

    while True:
        user_msg = input("You: ").strip()
        if not user_msg:
            continue
        if user_msg.lower() in {"exit", "quit"}:
            print("Goodbye!")
            break

        response = runner.chat(
            session_id=session.session_id,
            message=user_msg,
            db_path=settings.database_path,
        )

        while response["status"] == "confirmation_required":
            print(f"\nAssistant (Confirmation Required): {response['reply']}")
            choice = input("Confirm? (yes/no): ").strip().lower()
            approved = choice in {"yes", "y", "confirm"}
            response = runner.resume_confirmation(
                session_id=session.session_id,
                approved=approved,
                db_path=settings.database_path,
            )

        print(f"\nAssistant: {response['reply']}\n")


if __name__ == "__main__":
    main()
