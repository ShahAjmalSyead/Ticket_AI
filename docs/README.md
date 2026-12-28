# Documentation

Complete documentation of the **AI-Powered Customer Support Copilot**. For a short introduction, see the [project README](../README.md).

## Where to start

| You want to | Read |
|---|---|
| Know what the application does | [Project overview](01-project-overview.md) |
| Use the application | [User guide](10-user-guide.md) |
| Install it | [Installation and setup](04-installation-and-setup.md) |
| Fix a problem | [Troubleshooting](14-troubleshooting.md) |
| Change or extend the code | [System architecture](02-system-architecture.md), then [Project structure](05-project-structure.md) |
| Understand or demonstrate the AI agents | [Agent workflow and MCP](16-agent-workflow.md), then [the eight scenarios](12-testing.md#the-eight-agent-workflow-scenarios) |
| Connect another program | [API documentation](07-api-documentation.md) |
| Run it for a team | [Security](11-security.md), then [Deployment](13-deployment.md) |

## All documents

| No. | Document | Content |
|---|---|---|
| 1 | [Project overview](01-project-overview.md) | Purpose, features, users |
| 2 | [System architecture](02-system-architecture.md) | Parts, how they communicate, design choices |
| 3 | [Technology stack](03-technology-stack.md) | Technologies and versions |
| 4 | [Installation and setup](04-installation-and-setup.md) | From an empty computer to a running application |
| 5 | [Project structure](05-project-structure.md) | Folders and files |
| 6 | [Functional documentation](06-functional-documentation.md) | How each feature works |
| 7 | [API documentation](07-api-documentation.md) | All endpoints with examples |
| 8 | [Database documentation](08-database-documentation.md) | Tables, relationships, ER diagram |
| 9 | [Configuration](09-configuration.md) | All environment variables |
| 10 | [User guide](10-user-guide.md) | Step-by-step use, with screenshots |
| 11 | [Security](11-security.md) | What is protected, and what is not |
| 12 | [Testing](12-testing.md) | Automated tests and answer quality |
| 13 | [Deployment](13-deployment.md) | Running it on a server |
| 14 | [Troubleshooting and FAQ](14-troubleshooting.md) | Common problems and solutions |
| 15 | [Future improvements](15-future-improvements.md) | Known limitations and ideas |
| 16 | [Agent workflow and MCP](16-agent-workflow.md) | The agents, approvals, tools, failures and recovery |

[`Project_Explanation.pdf`](Project_Explanation.pdf) is an older introduction to Phase 1.

## Terms

| Term | Meaning |
|---|---|
| Ticket | One customer problem |
| Knowledge base | The uploaded company documents |
| Passage or chunk | A part of a document, up to 800 characters |
| Embedding or vector | Numbers that represent the meaning of a passage or question, used for search |
| ChromaDB | The vector database: it stores the embeddings and finds the closest ones |
| Grounded reply | A reply based only on company documents, with citations |
| Escalation | Handing a ticket to a person |
| Provider | A company or service that offers AI models |
| Backup or fallback | The model used when the main one fails |
| Token | The unit in which AI providers measure and charge for text |
| Trace | The record of one AI request |

## What could not be confirmed from the code

- How and where the application is hosted
- The oldest supported PostgreSQL, Redis and browser versions
- How it performs with many users or documents
- How OpenAI, Groq and Anthropic behave with real keys
- The licence

## Keeping this up to date

Update the matching document in the same change as the code. The examples and versions were taken from the application in December 2026.
