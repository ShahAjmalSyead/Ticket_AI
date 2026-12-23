# RAG evaluation report: rag_eval_v1

Run id: 1  |  Cases: 13

## Summary

- Precision@3: 0.5667
- Recall@3: 1.0
- Answer rate: 0.6154
- Relevance: 0.4974
- Faithfulness: 0.5695
- Correctness (word F1): 0.5494
- Abstention accuracy: 1.0
- Escalation accuracy: 1.0
- Unsupported answers: 4

## Results by case

| Case | Outcome | Status | P@k | R@k | Faithfulness | Correctness | Label |
|---|---|---|---|---|---|---|---|
| payment-declined | answer | answered | 0.6667 | 1.0 | 0.6522 | 0.4776 | unsupported_answer |
| refund-timing | answer | needs_review | 0.3333 | 1.0 | 0.4348 | 0.4848 | missed_answer |
| password-reset | answer | answered | 0.3333 | 1.0 | 0.9667 | 0.6222 | good |
| order-tracking | answer | answered | 0.3333 | 1.0 | 0.8333 | 0.5294 | good |
| app-crash-on-sign-in | answer | answered | 0.6667 | 1.0 | 0.9524 | 0.7568 | good |
| two-factor-code-missing | answer | answered | 0.3333 | 1.0 | 0.6923 | 0.6977 | unsupported_answer |
| discount-code-fails | answer | answered | 0.6667 | 1.0 | 0.5814 | 0.4912 | unsupported_answer |
| accepted-payment-methods | answer | answered | 0.3333 | 1.0 | 0.6364 | 0.6667 | unsupported_answer |
| double-charge-refund-process | answer | answered | 1.0 | 1.0 | 0.8718 | 0.5574 | good |
| refund-window-conflict | review | needs_review | 1.0 | 1.0 | 0.7826 | 0.2105 | correct_escalation |
| unsupported-flights | abstain | insufficient_evidence | None | None | 0.0 | None | correct_abstention |
| unsupported-ceo-address | abstain | insufficient_evidence | None | None | 0.0 | None | correct_abstention |
| unsupported-off-topic | abstain | insufficient_evidence | None | None | 0.0 | None | correct_abstention |

## Examples

### unsupported_answer (payment-declined)

Question: My card payment fails with card declined. What should I do?

Status: answered. Cited: troubleshooting_payments.md

Reply: Hello! I am sorry to hear your card payment failed. Please try the following steps to resolve this:
1. Check that your card number, expiry date, and security code are entered correctly [S1].
2. Contact your bank, as many banks block online 

### missed_answer (refund-timing)

Question: How long do refunds take to appear on my statement?

Status: needs_review. Cited: policy_refunds_and_cancellations.md, troubleshooting_payments.md, policy_refunds_2023_update.md

Reply: Hello! Refunds take 5 to 10 business days to appear on your statement [S1, S2], though some information indicates they can also appear within 3 to 5 business days [S3]. Please let us know if you need any further assistance.

### good (password-reset)

Question: I forgot my password. How do I reset it?

Status: answered. Cited: faq_orders_and_accounts.md

Reply: To reset your password, open the sign-in page and choose "Forgot password". Enter the email address on your account to receive a reset link, which expires after 30 minutes. If the email does not arrive within 10 minutes, please check your s

### correct_escalation (refund-window-conflict)

Question: What is the refund window for a delivered item?

Status: needs_review. Cited: policy_refunds_and_cancellations.md, policy_refunds_2023_update.md

Reply: Hello! Customers may request a full refund within 14 days of delivery for any item that is unused and in its original packaging [S2]. Additionally, a later update states that customers may request a full refund within 30 days of delivery fo

### correct_abstention (unsupported-flights)

Question: Do you give free flights to Paris with every order?

Status: insufficient_evidence. Cited: none

Reply: We could not find a confident answer in our knowledge base for this ticket. Please review it manually before replying to the customer.

