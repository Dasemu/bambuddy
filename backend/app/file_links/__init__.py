"""Fork-only: short-lived links to download and upload files, for AI assistants.

The MCP endpoint leaves out every route that takes or returns a file: a model
cannot pass a 3MF through its context. These routes give it a link instead,
which the assistant's own tools (curl) can use without the API key.
"""

from backend.app.file_links.api import install_file_links

__all__ = ["install_file_links"]
