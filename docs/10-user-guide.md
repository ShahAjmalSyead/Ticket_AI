# 10. User Guide

Previous: [Configuration](09-configuration.md) | [Documentation home](README.md) | Next: [Security](11-security.md)

This guide is for support agents and administrators. No technical knowledge is needed. The screenshots show example customers and answers from a simulated AI service.

## Getting started

1. Ask your administrator for the address of the application. On the computer where it runs, it is http://127.0.0.1:8000.
2. Open it in your browser. Use **Log In** (customers) or **Admin Login** (support agents and administrators). Customers can create their own account with **Sign Up**; an administrator adds staff.
3. Use the menu on the left to move between pages. On a small screen, press the menu button at the top left.
4. The bar at the top is on every page. Type in **Search tickets** to find a ticket. The bell lists the tickets that need your attention; the number is how many are waiting, not how many are unread.

| Role | First page | Other pages |
|---|---|---|
| Customer | My tickets | Support chat, New ticket |
| Support agent | My dashboard | Support chat, Assigned tickets, New ticket, Ticket analysis, Grounded replies, Agent workflow, Documents, Search, Request traces |
| Administrator | Overview | All of the agent pages with every ticket, and Manage accounts, Evaluation, Usage metrics, AI providers |

**First use:** an administrator should [add an AI model](#ai-providers) and [upload documents](#documents). Without them the AI pages cannot help you.

## My tickets (customers)

1. The cards show your open tickets, those that wait for your reply, those that are resolved, and how long our first reply takes on average.
2. Use **All**, **Open**, **In progress** and **Resolved**, or the search box, to find a ticket.
3. Click a ticket to read the conversation and write to support. **Back to my tickets** returns to the list.

Customers do not see the priority, the category or AI drafts. These are only for staff.

## The ticket queue (staff)

**Overview**, **My dashboard** and the ticket list use the same table. Escalated tickets come first, then the most urgent.

| To do this | Do this |
|---|---|
| See only some tickets | Use the filters, or click one of the cards at the top of the dashboard |
| Give a ticket to an agent (administrators) | Choose a name in the ticket's row |
| Give several tickets to one agent (administrators) | Tick them, choose a name in the blue bar, then **Assign** |
| Accept a ticket (agents) | **Accept** |

**AI help** shows whether a ticket was analyzed, and whether an AI draft is ready, with the AI's confidence.

## Managing accounts

Administrators open **Manage accounts** from the menu or from **Overview**.

| To do this | Do this |
|---|---|
| Add an administrator | **Create Admin**, fill in the form, **Create account** |
| Change the name, email, password, role or status | **Edit** |
| Stop someone from signing in | **Deactivate**. **Activate** undoes it |
| Remove an account for good | **Delete**, then confirm. Tickets and messages are kept |

New administrators sign in with **Admin Login**. Setting a new password signs the person out everywhere.

## A typical ticket from start to finish

1. A customer creates a ticket, or staff record it under **New ticket**.
2. An administrator assigns it to an agent on **Overview**, and the agent presses **Accept**.
3. **Ticket analysis:** see how urgent it is and what it is about.
4. **Grounded replies:** get a draft with sources, correct it, and approve it.
5. Press **Approve and send to customer**. The customer sees the reply on their ticket. No email is sent.
6. Set the status to Resolved or Closed.

## Support chat

1. Open **Support chat** and type a question, or press one of the examples.
2. Customers can ask about their own tickets and the help documents. Staff can ask about every ticket they may open.
3. If the assistant prepares a change, a box shows exactly what will happen. Press the button to do it, or **Cancel**.

The assistant changes nothing by itself. Its answers can be wrong, so check important ones. The conversation is gone
when you leave the page.

## Agent workflow

AI agents search the knowledge base, explain the likely cause, and propose changes to the ticket.

1. Open **Agent workflow**, choose a ticket and press **Start workflow**. The steps appear while the agents work.
2. Read the plan, the analysis and the sources.
3. Decide:
   - **Approve and apply** makes the changes on the ticket.
   - **Request changes** needs a note. The AI writes a new plan, which you review again. This works up to three times.
   - **Reject** changes nothing.
4. The final report shows the outcome, the changes that were really made, and who decided. The approval history, tool calls and log are below it.

If a run shows **Interrupted**, or failed because the AI or the tool server was not available, press **Continue run**. It goes on from the last saved step and does not repeat a change. After a server restart you may have to wait up to four minutes first.

If the AI is not sure, the run stops with **Needs a person** and proposes nothing.

## All tickets

Administrators see every ticket here. Agents see only those assigned to them, under the name **Assigned tickets**. Click a subject to see the details.

![All tickets page with one ticket open](images/tickets.png)

| To do this | Do this |
|---|---|
| Change the status | Choose a status, then **Save status** |
| See urgent or unclear cases | Tick **Escalated only** |
| Hand a ticket to a person | Type a reason, then **Escalate to a person** |
| Finish an escalation | **Mark as handled** |
| Give it to an agent (administrators) | Choose a name under **Support agent** |
| Write to the customer | **Send reply** |
| Use an AI draft | **Use Draft**, correct the text, then **Send reply**. Sending it also approves the draft. **Stop using the draft** empties the box |
| Write something only staff can see | **Add note** |
| Delete a ticket (administrators) | **Delete ticket**, then confirm. Its drafts, messages, notes and history are deleted too, and this cannot be undone |

No email is sent about an escalation. It appears under the bell of the administrators and of the ticket's agent.

## New ticket

![New ticket page](images/new-ticket.png)

1. Fill in the customer's name, email, subject and the problem.
2. Press **Create ticket**.
3. Use the links that appear to open, analyze or answer the ticket.

Do not type passwords or full card numbers into a ticket. The subject and the description are sent to the AI provider.

## Ticket analysis

![Ticket analysis page with a result](images/ticket-analysis.png)

1. Choose a ticket.
2. Press **Analyze with AI** and wait. It usually takes a few seconds.
3. Read the category, priority, sentiment and summary.

The **first draft is not checked**. Use Grounded replies for a text you want to send. Pressing the button again replaces the old analysis.

## Grounded replies

![Grounded reply with its source and the review form](images/grounded-reply.png)

1. Choose a ticket and press **Draft grounded reply**.
2. Look at the label next to "Suggested reply":

   | Label | What to do |
   |---|---|
   | **Answered with sources** | Compare the reply with the sources, then approve it |
   | **Needs human review** | Read the reasons. The draft was not verified: check every statement |
   | **Not in knowledge base** | The documents hold no answer. Write the reply yourself |

3. Read the **Sources**. `[S1]` in the reply refers to the source with that number. These marks are left out of the text for the customer.
4. Correct the text under **Reply to the customer**.
5. Enter your name. Press **Approve and send to customer** to put the reply on the ticket, **Approve only** to save your decision without sending, or **Reject draft** with a note.

Approved and rejected drafts appear under **Review history**. Making a new draft replaces one that was not reviewed.

## Documents

![Documents page with the sample documents](images/documents.png)

**To add a document:** choose a PDF, TXT or Markdown file (up to 5 MB), enter a title, choose the type and category, and press **Upload and index**.

**To update a document:** press **Update**, choose a new file, change the details, or both, and press **Save**.

The same text cannot be uploaded twice.

"Chunks" is the number of passages the document was split into. Scanned PDFs without real text cannot be read. Remove outdated policies: if two documents disagree, the AI cannot decide which one is right.

## Search

![Search results for "The bank refused my Visa"](images/search.png)

Type a question or key words, choose filters if you like, and press **Search**. The best match is first. Search looks for the meaning, so you can ask in your own words: here "refused my Visa" finds the text about a declined card. Exact codes and names also work.

## Evaluation

This page asks the AI 15 fixed test questions and scores the answers. Use it after changing the AI model or the documents.

1. Press **Run evaluation**. It asks the AI at least 15 times, which can take minutes and **may cost money**.
2. Read the scores. They are the **overall average** of every question in every run. New runs are added by themselves.

The questions belong to the sample documents, so the scores mean little without them. [Testing](12-testing.md#evaluating-answer-quality) explains each score.

## Request traces

![Request traces page showing one request step by step](images/traces.png)

Shows what happened in each AI request: which passages were found, which model answered, how long it took and what went wrong. Filter by request, result or ticket number, then click a trace number. It contains no customer text.

## Overview: agent and AI numbers

Administrators see three groups of numbers on **Overview**: tickets, the AI agent workflow, and AI usage.
**Waiting for a decision** should not stay above zero for long: these plans need a person. If **Tool calls that worked**
or **Failed requests** gets worse, look at the run on **Agent workflow** or at **Request traces**.

## Usage metrics

![Usage metrics page](images/metrics.png)

Shows the number of requests, errors, speed and tokens, and what the AI costs:

- **API cost** shows the cost of input, output and both together, in US dollars.
- **By provider** and **By model** let you compare use and cost.
- **"Pricing unavailable"** means that no price is set for this model. [Set one](#ai-providers) to see the cost of new requests.

**To predict a cost:** choose a model, enter the number of requests, and press **Predict**. The tokens are filled in with the average of past requests. Nothing is sent to the AI.

These costs are calculated. The bill from your provider is the exact amount.

## AI providers

![AI providers page with the form to add a model](images/ai-providers.png)

**To add a model**

1. Press **Add New AI Provider**.
2. **Model Name:** choose OpenAI, Gemini or Groq.
3. **API Key:** paste the key from your account with that provider.
4. **API Model:** type the model exactly as the provider writes it, for example `gemini-3.5-flash-lite`.
5. Press **Save**. The connection is tested first. If it fails, you see the reason and can cancel or save anyway.

The first working model is used at once.

| Button | Effect |
|---|---|
| **Use this** | All AI requests now use this model |
| **Use as backup** | Used when the main model fails |
| **Test** | Checks that the key and model work |
| **Change key** | Replaces the API key |
| **Set price** | Sets the price of input and output tokens, from the provider's price page. Older costs do not change |
| **Delete** | Removes the model. The one in use cannot be deleted |

Changes here affect everyone who uses the application.

If a message on screen is unclear, see [Troubleshooting](14-troubleshooting.md).
