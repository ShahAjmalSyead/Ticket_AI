"""Connects the agents into a graph. Every agent returns to the supervisor, which decides what runs next."""

from langgraph.graph import END, START, StateGraph

from app.integrations.base import AIProvider
from app.workflows.agents import (
    execution_node,
    make_analysis_agent,
    make_apply_agent,
    make_research_agent,
    supervisor_node,
)
from app.workflows.state import WorkflowState


def build_graph(provider: AIProvider, retriever, checkpointer, tools, resolved_tickets=None):
    """tools: anything with call(name, arguments), such as MCPToolClient. Used only after an approval."""
    builder = StateGraph(WorkflowState)
    builder.add_node("supervisor", supervisor_node)
    builder.add_node("research", make_research_agent(retriever, resolved_tickets))
    builder.add_node("analysis", make_analysis_agent(provider))
    builder.add_node("execution", execution_node)
    builder.add_node("apply", make_apply_agent(tools))

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        lambda state: state["next_step"],
        {
            "research": "research",
            "analysis": "analysis",
            "execution": "execution",
            "apply": "apply",
            "stop": END,
        },
    )
    builder.add_edge("research", "supervisor")
    builder.add_edge("analysis", "supervisor")
    builder.add_edge("execution", "supervisor")
    builder.add_edge("apply", "supervisor")
    return builder.compile(checkpointer=checkpointer)
