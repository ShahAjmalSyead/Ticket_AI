from pathlib import Path

KNOWLEDGE_BASE_DIR = Path(__file__).resolve().parents[2] / "knowledge_base"

# Title, document type and category for each sample document in the knowledge_base folder.
SAMPLE_DOCUMENTS: dict[str, tuple[str, str, str]] = {
    "faq_orders_and_accounts.md": ("Orders and account FAQ", "FAQ", "Account"),
    "policy_refunds_and_cancellations.md": ("Refund and cancellation policy", "Policy", "Billing"),
    "policy_refunds_2023_update.md": ("Refund update (2023)", "Policy", "Billing"),
    "product_guide_payment_methods.md": ("Payment methods and billing accounts", "Product Doc", "Billing"),
    "resolved_tickets_login_and_app.md": ("Resolved tickets: login and app issues", "Resolved Ticket", "Technical"),
    "troubleshooting_payments.md": ("Payments and billing troubleshooting", "Troubleshooting", "Billing"),
}
