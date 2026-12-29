"""The agents. Each reads the shared state and returns only the fields it changes.

- supervisor: decides the next step
- research: searches the knowledge base and earlier resolved tickets for evidence
- analysis: asks the AI for a structured answer based on that evidence
- execution: proposes the actions, and makes them through the MCP tool server only after a person approves

app/workflows connects them into a graph.
"""
