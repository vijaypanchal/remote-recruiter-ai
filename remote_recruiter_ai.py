"""Module entry point for RemoteRecruiterAI.

Enables running the agent's utilities via ``python -m remote_recruiter_ai``:

    python -m remote_recruiter_ai diagnose   # print LLM provider diagnostics
    python -m remote_recruiter_ai            # launch the interactive CLI

Without a recognised subcommand, execution delegates to the interactive CLI
defined in :mod:`main`.
"""

from __future__ import annotations

import sys


def _run_diagnose() -> None:
    """Print the LLM provider diagnostics report."""
    from core.llm_gateway import diagnose

    print(diagnose())


def _run_cli() -> None:
    """Launch the interactive CLI (delegates to ``main.main``)."""
    import asyncio

    from main import main

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted. Goodbye.")


def main(argv: list[str] | None = None) -> None:
    """Dispatch the requested subcommand."""
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv and argv[0] in ("diagnose", "--diagnose", "check"):
        _run_diagnose()
        return

    _run_cli()


if __name__ == "__main__":
    main()
