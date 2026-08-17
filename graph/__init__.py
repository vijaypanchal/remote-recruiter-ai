"""Graph package for RemoteRecruiterAI.

This package contains the LangGraph workflow definition for the
RemoteRecruiterAI agent, including the shared state schema and the
individual node implementations.
"""

from graph.workflow import build_graph

__all__ = ["build_graph"]
