# File links

An assistant connected to Bambuddy's MCP endpoint (`/mcp`) can call the API,
but MCP cannot carry a 3MF. These tools give it a short-lived link instead, and
the `curl` command that uses it. Code: `backend/app/file_links/`.

| Tool | Does | The API key needs |
| --- | --- | --- |
| `create_library_download_link` | Link to a file of the library, valid for 5 minutes | Read status |
| `create_archive_download_link` | Link to the 3MF of an archived print, valid for 5 minutes | Read status |
| `create_library_upload_link` | Link that takes one file of up to 500 MB into the library, valid for 10 minutes | Manage library |

- The link is the credential: whoever has it can use it until it expires, so
  the API key never leaves the connector. An upload link works once; after a
  failed upload it can be tried again.
- An upload is refused if the key was deleted, disabled or lost its permission
  after asking for the link. Upload links live in memory: a restart voids them.
- The assistant runs the command itself, so the place where it runs has to
  reach Bambuddy. The link uses the address the assistant connected to or, if a
  proxy hides it behind a local one, the External URL of the settings.
- An upload never replaces a file: it is always a new one.
