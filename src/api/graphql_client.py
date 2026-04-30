import os

import requests


class GraphQLError(Exception):
    pass


class GraphQLClient:
    def __init__(self, url=None, token=None, timeout=30):
        self.url = url or os.environ.get("BACKEND_URL")
        self.token = token or os.environ.get("BACKEND_ADMIN_TOKEN")
        self.timeout = timeout

        if not self.url:
            raise RuntimeError("BACKEND_URL env var is required")
        if not self.token:
            raise RuntimeError("BACKEND_ADMIN_TOKEN env var is required")

    def execute(self, query, variables=None):
        payload = {"query": query, "variables": variables or {}}
        headers = {
            "X-Atticard-Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        resp = requests.post(self.url, json=payload, headers=headers, timeout=self.timeout)
        resp.raise_for_status()
        body = resp.json()
        if body.get("errors"):
            raise GraphQLError(_format_errors(body["errors"]))
        return body.get("data", {})


def _format_errors(errors):
    parts = []
    for err in errors:
        msg = err.get("message", "unknown error")
        path = err.get("path")
        if path:
            parts.append(f"{'.'.join(map(str, path))}: {msg}")
        else:
            parts.append(msg)
    return "; ".join(parts)
