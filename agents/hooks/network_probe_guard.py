"""PreToolUse Bash|Write|Edit|MultiEdit hook: network checks only against this machine.

Input: hook JSON on stdin (cwd, tool_name, tool_input). Exit 2 with a reason on
stderr when a command, or code written to a temp directory, opens a connection
test to an outside address. LAN targets pass except under sandbox-exec, as do
mentions in text and anything unclear. Unparseable input blocks.
"""
import ast
import ipaddress
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coderabbit_guard as cg
import no_agent_attribution as na

MAX_DEPTH = 4
REASON = (
    "Blocked: network check against an outside address (%s). Check the sandbox against a "
    "loopback port with nothing listening, or against a listener of your own."
)
TEMP = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")
LANGS = {".py": "py", ".js": "js", ".mjs": "js", ".cjs": "js", ".ts": "js", ".rs": "rs", ".sh": "sh", ".bash": "sh", ".zsh": "sh"}
KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}")
WRAPPER_VALUES = {"env": ("-u",), "sudo": ("-u", "-g"), "timeout": ("-s", "-k"), "nice": ("-n",)}
PROBES = ("nc", "ncat", "telnet", "ping", "ping6", "traceroute", "traceroute6")
PROBE_VALUES = {
    "nc": "w p s i q x X e c I O G H J",
    "ncat": "w p s i q x X e c",
    "telnet": "l b e n",
    "ping": "c i W t s I S m l p w Q M T b G g",
    "traceroute": "m q w p f i s t g",
}
CURL_SHORT = "HdoAexbcuXwmTFKEDrCYyzPQtU"
WGET_SHORT = "OoPUetTiBwQADIXl"
LONG_VALUES = frozenset(
    "--header --data --data-raw --data-binary --data-urlencode --output --user-agent --referer "
    "--proxy --cookie --cookie-jar --user --request --write-out --max-time --connect-timeout "
    "--resolve --connect-to --form --upload-file --config --cacert --cert --key --interface "
    "--noproxy --retry --retry-delay --dns-servers --max-filesize --output-dir".split()
)
HEREDOC = re.compile(r"<<(-?)[ \t]*(?:(['\"])([A-Za-z_]\w*)\2|\\?([A-Za-z_]\w*))")
LAN_NAMES = (".local", ".lan", ".internal", ".home.arpa")
SHARED = ipaddress.ip_network("100.64.0.0/10")
MARK = re.compile(r"^__HD(\d+)__$")
DEV_NET = re.compile(r"^/dev/(?:tcp|udp)/([^/]+)/")
INTERPRETER = re.compile(r"^(?:python[\d.]*|node)$")
JS_NET = re.compile(r"""['"](?:node:)?(?:net|tls)['"]""")
JS_CONNECT = re.compile(
    r"""(?:\bconnect|\bcreateConnection)\(\s*(?:\d+\s*,\s*['"]([^'"]+)['"]|\{[^{}]*?\bhost\s*:\s*['"]([^'"]+)['"])"""
)
RS_CONNECT = re.compile(r"""\bTcpStream::connect(?:_timeout)?\s*\(\s*&?\s*\(?\s*"([^"]+)\"""")


class Refused(Exception):
    """Carry the outside host a connection test names."""


def outside(host, strict=False):
    """Return True when host clearly names another machine; unclear values are False.

    LAN addresses and names count only when strict, which means inside sandbox-exec.
    """
    host = host.strip("[]").split("%")[0].lower()
    if not host or any(c in host for c in "$`*{}<>") or host[0] in "/.-":
        return False
    if host == "localhost" or host.endswith(".localhost") or host == "host.docker.internal":
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if re.match(r"^(?:127(?:\.\d+)*|\d+)$", host) or not re.match(r"^[a-z0-9_.-]+$", host):
            return False
        return strict or ("." in host and not host.endswith(LAN_NAMES))
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback or ip.is_unspecified:
        return False
    return strict or not (ip.is_private or ip.is_link_local or ip.is_multicast or ip in SHARED)


def refuse(host, strict=False):
    """Raise Refused when host is outside this machine."""
    if outside(host, strict):
        raise Refused(host)


def scan(text, i, nested, bodies, subs):
    """Return (flattened text, end) of shell text from i.

    Newlines become separators, heredoc bodies move to bodies, and $(...) inside
    double quotes moves to subs. With nested, stop at the unmatched ).
    """
    out, quote, depth, waiting = [], "", 0, []
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            if text[i + 1:i + 2] != "\n":
                out.append(text[i:i + 2])
            i += 2
            continue
        if quote:
            if quote == '"' and text.startswith("$(", i) and not text.startswith("$((", i):
                _, end = scan(text, i + 2, True, [], [])
                subs.append(text[i + 2:end])
                out.append("$SUB")
                i = end + 1
                continue
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;"):
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
            continue
        elif text.startswith("<<<", i):
            out.append("<<<")
            i += 3
            continue
        elif text.startswith("<<", i) and HEREDOC.match(text, i):
            m = HEREDOC.match(text, i)
            waiting.append((len(bodies), m.group(3) or m.group(4), m.group(1)))
            out.append(" __HD%d__ " % len(bodies))
            bodies.append("")
            i = m.end()
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            if nested and not depth:
                return "".join(out), i
            depth -= 1
        elif c == "\n":
            i += 1
            for n, word, dash in waiting:
                lines = []
                while i < len(text):
                    end = text.find("\n", i)
                    end = len(text) if end < 0 else end
                    line, i = text[i:end], end + 1
                    if (line.lstrip("\t") if dash else line) == word:
                        break
                    lines.append(line)
                bodies[n] = "\n".join(lines)
            waiting = []
            out.append(" ; ")
            continue
        out.append(c)
        i += 1
    return "".join(out), i


class Shell:
    """Check one shell command text and everything it nests."""

    def __init__(self, cwd, depth=0):
        """Remember the working directory and the nesting depth."""
        self.cwd, self.depth, self.bodies, self.moved = cwd, depth, [], False

    def check(self, command, sandbox=False):
        """Raise Refused for an outside connection test; unreadable quoting passes."""
        if self.depth > MAX_DEPTH:
            return
        subs = []
        flat, _ = scan(command, 0, False, self.bodies, subs)
        try:
            tokens = [t for t, _ in na.lexed(flat)]
        except ValueError:
            return
        words, targets, redirect = [], [], False
        for token in tokens + [";"]:
            if redirect:
                targets.append(token)
                redirect = False
            elif token and set(token) <= set("();<>|&") and set(token) & set("<>") and token != "<<<":
                redirect = True
                if words and words[-1].isdigit():
                    words.pop()
            elif token and set(token) <= set("();|&"):
                self.statement(words, targets, sandbox)
                words, targets = [], []
            else:
                words.append(token)
        for sub in subs:
            self.nest(sub, sandbox)

    def nest(self, script, sandbox):
        """Check a script nested in this one."""
        Shell(self.cwd, self.depth + 1).check(script, sandbox)

    def statement(self, words, targets, sandbox):
        """Check one statement and its redirect targets."""
        for target in targets:
            m = DEV_NET.match(target)
            if m:
                refuse(m.group(1), sandbox)
        docs = [self.bodies[int(MARK.match(w).group(1))] for w in words if MARK.match(w)]
        self.run([w for w in words if not MARK.match(w)], targets, docs, sandbox)

    def run(self, words, targets, docs, sandbox):
        """Dispatch on the command word of a statement."""
        words = unwrap(words)
        if not words:
            return
        name, args = os.path.basename(words[0]), words[1:]
        if name == "cd":
            self.moved = True
        elif name == "sandbox-exec":
            while args and args[0].startswith("-"):
                args = args[2:] if args[0] in ("-f", "-p", "-n", "-D") else args[1:]
            self.run(args, targets, docs, True)
        elif name in na.SHELLS:
            self.shell(args, targets, docs, sandbox)
        elif name == "eval":
            self.nest(" ".join(args), sandbox)
        elif INTERPRETER.match(name):
            self.interpreter("js" if name == "node" else "py", args, targets, docs, sandbox)
        elif name in PROBES:
            probe(name.rstrip("6"), args, sandbox)
        elif name in ("curl", "wget"):
            fetch(name, args, sandbox)
        elif name.endswith(".sh"):
            self.wrapper(args, targets, docs, sandbox)
        elif name in ("cat", "tee"):
            for path in targets + (args if name == "tee" else []):
                for doc in docs:
                    self.written(path, doc)

    def shell(self, args, targets, docs, sandbox):
        """Check sh -c, a heredoc fed to a shell, or the command handed to a script."""
        for i, arg in enumerate(args):
            if na.SHELL_C.match(arg) and i + 1 < len(args):
                self.nest(args[i + 1], sandbox)
                return
            if not arg.startswith("-"):
                self.wrapper(args[i + 1:], targets, docs, sandbox)
                return
        for doc in docs:
            self.nest(doc, sandbox)

    def wrapper(self, args, targets, docs, sandbox):
        """Find the real command among a wrapper script's arguments."""
        for i, arg in enumerate(args):
            name = os.path.basename(arg)
            if name in PROBES + na.SHELLS + ("curl", "wget", "sandbox-exec") or INTERPRETER.match(name):
                self.run(args[i:], targets, docs, sandbox)
                return

    def interpreter(self, lang, args, targets, docs, sandbox):
        """Check inline code or a heredoc program given to Python or Node."""
        flags = ("-c",) if lang == "py" else ("-e", "-p", "--eval", "--print")
        for i, arg in enumerate(args):
            if arg in flags and i + 1 < len(args):
                code(lang, args[i + 1], self.cwd, sandbox)
                return
            if arg == "-":
                break
            if not arg.startswith("-"):
                return
        for doc in docs:
            code(lang, doc, self.cwd, sandbox)

    def written(self, path, text):
        """Check a heredoc saved as a code file, unless it lands outside temp space."""
        lang = LANGS.get(os.path.splitext(path)[1])
        if not lang:
            return
        if path.startswith("/"):
            scratch = path.startswith(TEMP)
        else:
            scratch = path.startswith("$") or self.moved or (self.cwd + "/").startswith(TEMP)
        if scratch:
            code(lang, text, self.cwd)


def unwrap(words):
    """Drop keywords, assignments and wrapper commands from the front of a statement."""
    i = 0
    while i < len(words):
        name = os.path.basename(words[i])
        if words[i] in KEYWORDS or cg.is_assignment(words[i]):
            i += 1
        elif name in cg.WRAPPERS:
            i += 1
            while i < len(words) and (words[i].startswith("-") or cg.is_assignment(words[i]) or re.match(r"^\d+(?:\.\d+)?[smhd]?$", words[i])):
                i += 2 if words[i] in WRAPPER_VALUES.get(name, ()) else 1
        else:
            break
    return words[i:]


def positionals(args, short):
    """Return the arguments that are neither options nor option values."""
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg.startswith("--"):
            skip = arg in LONG_VALUES
        elif arg.startswith("-") and len(arg) > 1:
            first = next((n for n, c in enumerate(arg[1:], 1) if c in short), None)
            skip = first == len(arg) - 1
        else:
            out.append(arg)
    return out


def probe(name, args, sandbox):
    """Check nc, ncat, telnet, ping or traceroute; listening and unix sockets pass."""
    if name in ("nc", "ncat"):
        clusters = "".join(a[1:] for a in args if re.match(r"^-[A-Za-z0-9]+$", a))
        if "l" in clusters or "U" in clusters or "--listen" in args or "--unixsock" in args:
            return
    found = positionals(args, PROBE_VALUES[name].split())
    if found:
        refuse(found[-1] if name == "ping" else found[0], sandbox)


def fetch(name, args, sandbox):
    """Check curl or wget: a bare outside IP always, any outside host under sandbox-exec."""
    if "--unix-socket" in args:
        return
    short = CURL_SHORT if name == "curl" else WGET_SHORT
    for url in positionals(args, short):
        m = re.match(r"^(?:([A-Za-z][\w+.-]*)://)?(?:[^/?#@]*@)?(\[[^\]]*\]|[^/?#:]*)", url)
        if not m or (m.group(1) or "").lower() == "file":
            continue
        host = m.group(2).strip("[]")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not sandbox:
                continue
        refuse(host, sandbox)


def constants(node, env):
    """Return the strings a Python expression can plainly hold."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name):
        return env.get(node.id, [])
    return []


def python_code(text, sandbox):
    """Refuse a socket call in this Python source whose host is plainly outside."""
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError, RecursionError):
        return
    env = {}
    for node in nodes:
        if isinstance(node, ast.Assign):
            names, values = node.targets, [node.value]
        elif isinstance(node, ast.For) and isinstance(node.iter, (ast.Tuple, ast.List)):
            names, values = [node.target], node.iter.elts
        else:
            continue
        for name in names:
            if isinstance(name, ast.Name):
                for value in values:
                    env.setdefault(name.id, []).extend(constants(value, {}))
    udp = "SOCK_DGRAM" in text
    for node in nodes:
        if not isinstance(node, ast.Call) or not node.args:
            continue
        call = getattr(node.func, "attr", getattr(node.func, "id", ""))
        first = node.args[0]
        hosts = []
        if call == "open_connection":
            hosts = constants(first, env)
        elif call == "create_connection" or (call in ("connect", "connect_ex") and not udp):
            if isinstance(first, ast.Tuple) and len(first.elts) >= 2:
                hosts = constants(first.elts[0], env)
        for host in hosts:
            refuse(host, sandbox)


def code(lang, text, cwd, sandbox=False):
    """Check program text in one of the known languages."""
    if lang == "py":
        python_code(text, sandbox)
    elif lang == "sh":
        Shell(cwd, 1).check(text, sandbox)
    elif lang == "js" and JS_NET.search(text):
        for m in JS_CONNECT.finditer(text):
            refuse(m.group(1) or m.group(2), sandbox)
    elif lang == "rs":
        for m in RS_CONNECT.finditer(text):
            refuse(re.sub(r":\d+$", "", m.group(1)), sandbox)


def check_file(tool, tool_input, cwd):
    """Check code a Write or Edit call puts into a temp directory."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path.startswith(TEMP):
        return
    lang = LANGS.get(os.path.splitext(path)[1])
    if not lang:
        return
    if tool == "MultiEdit":
        parts = [e.get("new_string") for e in tool_input.get("edits") or [] if isinstance(e, dict)]
    else:
        parts = [tool_input.get("content" if tool == "Write" else "new_string")]
    for part in parts:
        if isinstance(part, str):
            code(lang, part, cwd)


def main():
    try:
        payload = json.load(sys.stdin)
        tool = payload.get("tool_name", "Bash")
        tool_input = payload["tool_input"]
        assert isinstance(tool_input, dict)
        cwd = payload.get("cwd") or os.getcwd()
        if tool == "Bash":
            assert isinstance(tool_input["command"], str)
    except (ValueError, KeyError, TypeError, AttributeError, AssertionError):
        print("Blocked: network_probe_guard could not parse the hook input.", file=sys.stderr)
        return 2
    try:
        if tool == "Bash":
            Shell(cwd).check(tool_input["command"])
        elif tool in ("Write", "Edit", "MultiEdit"):
            check_file(tool, tool_input, cwd)
    except Refused as found:
        print(REASON % found, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
