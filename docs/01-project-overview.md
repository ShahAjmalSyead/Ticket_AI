# 1. Project Overview

[Documentation home](README.md) | Next: [System architecture](02-system-architecture.md)

## Introduction

**AI-Powered Customer Support Copilot** is a web application for customer support teams. The API and the web pages call it "AI Customer Support Ticket System" and "AI Customer Support Tickets".

Support agents record customer problems as *tickets*. An AI model then helps in two ways:

1. **Ticket analysis** sorts the ticket: category, priority, sentiment, a short summary, and whether a person should take over.
2. **Grounded replies** drafts an answer using only the company's own documents, and shows which document each statement came from.

**The AI never sends anything to a customer.** A support agent reads every draft and approves or rejects it. Agents write to customers themselves, in the conversation on the ticket. The application sends no email.

## Problems it solves

| Problem | How the application helps |
|---|---|
| Agents spend time reading and sorting tickets | AI analysis fills in category, priority, sentiment and a summary |
| Answers are spread over many company documents | Documents are uploaded once, and searched together |
| AI models can invent facts | Replies must cite company documents and pass several checks. Anything doubtful is marked for review |
| Urgent or unclear cases get lost | They are put on an escalated list, with the reason |
| A single AI company can fail or change its prices | Several AI providers are supported, with retries, a backup model, and switching from a web page |
| It is hard to know how well an AI feature works | Every AI request is recorded, and a fixed set of test questions measures quality |

## Main objectives

- Keep a person in control of everything a customer receives.
- Base replies on company documents, and say so when they hold no answer.
- Work with different AI providers without changing code.
- Keep working, or fail clearly, when an AI provider has problems.
- Protect API keys and customer data.

## Key features

| Feature | Summary | Details |
|---|---|---|
| Ticket management | Create, list, view, change and delete tickets | [6.1](06-functional-documentation.md#61-ticket-management) |
| AI ticket analysis | Category, priority, sentiment, summary, escalation, first draft | [6.2](06-functional-documentation.md#62-ai-ticket-analysis) |
| Grounded replies | Drafts with citations and automatic checks | [6.3](06-functional-documentation.md#63-grounded-replies) |
| Agent review | Edit and approve, or reject, every draft | [6.4](06-functional-documentation.md#64-agent-review) |
| Escalation | Automatic or manual hand-over to a person | [6.5](06-functional-documentation.md#65-escalation) |
| Knowledge base | Upload PDF, TXT and Markdown files, and search them | [6.6](06-functional-documentation.md#66-knowledge-base) |
| AI providers | Save models and encrypted keys, test, switch, set a backup | [6.7](06-functional-documentation.md#67-ai-provider-management) |
| Evaluation | Scores search and answers on fixed questions | [6.8](06-functional-documentation.md#68-evaluation) |
| Traces and metrics | Every AI request step by step, with tokens, cost and errors | [6.9](06-functional-documentation.md#69-traces-and-usage-metrics) |
| Cost tracking | Input and output cost of every AI call at its model's own price, totals, and predictions | [6.11](06-functional-documentation.md#611-cost-tracking) |
| Reliability | Timeouts, retries, backup model, caching, rate limits | [6.10](06-functional-documentation.md#610-reliability) |

## Target users

| User | What they do |
|---|---|
| Customers | Create tickets, follow their status, and write with support |
| Support agents | Accept the tickets assigned to them, read the AI analysis, answer customers |
| Administrators | Assign tickets, manage accounts, set up AI providers, check cost, errors and quality |
| Developers | Extend the application or use its API |

The first three are account roles, and the server enforces them. See [Security](11-security.md#authentication-and-authorization).

## Project history

The code calls its two stages Phase 1 and Phase 2.

- **Phase 1:** the ticket API, AI analysis with Google Gemini, the first web page, and tests.
- **Phase 2:** more AI providers, the knowledge base, grounded replies with review, evaluation, tracing, reliability features, and one web page per task.

Phase 2 kept the Phase 1 ticket endpoints. Ticket analysis now also writes a trace, can use tools, and is protected by retries and a backup model.

[`Project_Explanation.pdf`](Project_Explanation.pdf) in this folder explains Phase 1 only. Where it differs from these documents, these documents are current.
