"""Small terminal CLI to chat with the Insurance Billing Assistant."""

from app.agent import BillingAgentRunner
from app.config import get_settings
from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.logging_config import configure_logging
from app.services import session_service
from app.services.dtos import DemoLoginInput
from app.services.exceptions import UnauthorizedError


def main() -> None:
    """Run an interactive terminal chat loop with demo login and confirmation prompts."""
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db(settings.database_path)
    seed_synthetic_data(settings.database_path)

    print("=== Insurance Billing Assistant CLI ===")
    print("Demo accounts: alice@example.com / POL-1001  |  bob@example.com / POL-1002")
    email = input("Email [alice@example.com]: ").strip() or "alice@example.com"
    policy = input("Policy Number [POL-1001]: ").strip() or "POL-1001"

    try:
        session = session_service.login_demo_customer(
            settings.database_path, DemoLoginInput(email=email, policy_number=policy)
        )
    except UnauthorizedError as exc:
        print(f"Login failed: {exc}")
        return

    print(f"\nLogged in as {session.customer_name} (session={session.session_id}). Type 'exit' to quit.\n")
    runner = BillingAgentRunner()

    while True:
        user_msg = input("You: ").strip()
        if not user_msg:
            continue
        if user_msg.lower() in {"exit", "quit"}:
            print("Goodbye!")
            break

        response = runner.chat(
            session_id=session.session_id,
            customer_id=session.customer_id,
            message=user_msg,
            db_path=settings.database_path,
        )

        while response["status"] == "confirmation_required":
            print(f"\nAssistant (Confirmation Required): {response['reply']}")
            choice = input("Confirm? (yes/no): ").strip().lower()
            approved = choice in {"yes", "y", "confirm"}
            response = runner.resume_confirmation(
                session_id=session.session_id,
                customer_id=session.customer_id,
                approved=approved,
                db_path=settings.database_path,
            )

        print(f"\nAssistant: {response['reply']}\n")


if __name__ == "__main__":
    main()
