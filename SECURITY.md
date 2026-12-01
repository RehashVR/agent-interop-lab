# Security Policy

## Supported Versions

The current release is the only supported version. Security fixes are applied
to the latest release.

## Reporting a Vulnerability

Please disclose security vulnerabilities responsibly. Do not open a public
issue for security concerns. Contact the project maintainers through the
repository's security advisory mechanism or by email.

## Security Limitations

- Tool responses from MCP servers are treated as untrusted input but are not
  sandboxed by this tool.
- Real adapters (e.g. OpenCodeAdapter) execute code on your machine; review
  any adapter before use.
- The `doctor` command reports installed tooling but does not sandbox it.
- Credentials are redacted from logs and result files, but you should still
  review stored results before sharing them.

## Safe Execution

- Subprocesses use argument arrays, never `shell=True`.
- MCP subprocess servers require explicit authorization before execution.
- Nothing is uploaded automatically. All results stay under `.interop/runs/`.
