"""PostToolUse Edit and Write hook: reject text containing an em dash.

Input: hook JSON on stdin. Inspects only the text the tool wrote
(content, new_string, edits[].new_string). Exit 2 feeds the reason back to the
agent, which then rewrites the text with " - ". Exit 0 otherwise.
"""
import json
import sys

DASH = chr(0x2014)


def written_text(tool_input):
    """Return every string the tool call put into a file."""
    texts = [tool_input.get("content"), tool_input.get("new_string")]
    texts += [e.get("new_string") for e in tool_input.get("edits", []) if isinstance(e, dict)]
    return [t for t in texts if isinstance(t, str)]


def main():
    payload = json.load(sys.stdin)
    path = payload.get("tool_input", {}).get("file_path", "the file")
    if any(DASH in t for t in written_text(payload.get("tool_input", {}))):
        print(f"Em dash found in text written to {path}. Replace it with ' - ' and write again.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
