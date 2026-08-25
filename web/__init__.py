"""Web UI package for RemoteRecruiterAI.

Exposes a FastAPI application that wraps the existing LangGraph pipeline in a
chat-based interface: upload a CV/PDF or paste a profile link, watch each
pipeline stage stream in as a progress event, then approve / edit / reject the
drafted InMail messages.
"""
