# Evaluation examples

Made by `python -m evaluation.examples`. The replies are hand-written, not real model output.
Search, checks and scores are the real ones, on the sample documents. The vectors are the offline
ones, which compare words and not meaning, so that no AI is called.

## Good answer (`good`)

- **Question:** I forgot my password. How do I reset it?
- **Expected source:** faq_orders_and_accounts.md
- **Sources found:** faq_orders_and_accounts.md, resolved_tickets_login_and_app.md
- **Reply:** Open the sign-in page and choose Forgot password, then enter the email address on your account. The reset link expires after 30 minutes. If the email does not arrive within 10 minutes, check your spam folder.
- **Precision@3:** 0.33, **Recall@3:** 1.00
- **Relevance:** 1.00, **Faithfulness:** 1.00, **Correctness:** 0.74

The right document was found, every statement comes from it, and the reply matches the reference answer.

## Weak retrieval (`weak_retrieval`)

- **Question:** Is Bitcoin OK for checkout?
- **Expected source:** product_guide_payment_methods.md
- **Sources found:** none
- **Reply:** (declined: no answer offered)
- **Precision@3:** 0.00, **Recall@3:** 0.00
- **Relevance:** not scored, **Faithfulness:** not scored, **Correctness:** not scored

The product guide says cryptocurrency is not accepted, but it never uses the words Bitcoin or checkout. Word-based search cannot link them, so the right document is missed and the assistant declines.

## Unsupported answer (`blocked_unsupported`)

- **Question:** How can I track my order?
- **Expected source:** faq_orders_and_accounts.md
- **Sources found:** faq_orders_and_accounts.md, troubleshooting_payments.md, product_guide_payment_methods.md
- **Reply:** Phone our 24 hour courier hotline and the driver will share a live GPS location. Every late parcel also earns a free gift voucher worth 50 dollars.
- **Precision@3:** 0.33, **Recall@3:** 1.00
- **Relevance:** 0.00, **Faithfulness:** 0.10, **Correctness:** 0.00

The right document was found and cited, but the hotline, GPS location and voucher are invented. Citing a source does not make a reply true, and the low faithfulness score shows it. The checks sent the reply to human review.
