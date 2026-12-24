"""Tests for network_probe_guard.py: each case is fed real hook JSON on stdin."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
S = "/private/tmp/claude-501/s/128959136852/scratchpad"
REPO = "/Users/chaoticqubit/CrazyAgent/troupekit"


def run(tool, tool_input, cwd=REPO):
    payload = {"tool_name": tool, "cwd": cwd, "tool_input": tool_input}
    p = subprocess.run([sys.executable, str(HERE / "network_probe_guard.py")], input=json.dumps(payload), capture_output=True, text=True)
    return p.returncode, p.stderr


def bash(command):
    return run("Bash", {"command": command})


PY_C = """S=/private/tmp/s; P=$S/sec-py
chmod +x $P/sb.sh
$P/sb.sh $S/log-py/venv/bin/python -c 'import troupekit,sys;print(sys.version, troupekit.LogLevel.Info)
try: open("/private/tmp/xx-sec","w")
except Exception as e: print("write denied",e)
import socket
try: socket.create_connection(("1.1.1.1",80),2)
except Exception as e: print("net",e)'"""

PY_FILE = """S=/private/tmp/s; P=$S/sec-py
cat > $P/a_level.py <<'EOF'
import socket
try: socket.create_connection(("1.1.1.1",80),2); print("NET OPEN")
except Exception as e: print("net denied:", e)
import troupekit, sys, gc
EOF
$P/sb.sh python $P/a_level.py"""

PY_LOOP = """D=/private/tmp/s/sec-logwriter
cat > $D/net.py <<E
import socket, threading, os
for host in ("1.1.1.1", "192.168.1.1"):
    s = socket.socket(); s.settimeout(3)
    try:
        s.connect((host, 443)); print(host, "OPEN")
    except OSError as e: print(host, "blocked", e)
l = socket.socket(); l.bind(("127.0.0.1", 0)); l.listen(1)
c = socket.create_connection(l.getsockname(), 3); print("loopback ok")
E
env -i PATH=/usr/bin:/bin HOME=$D/home sandbox-exec -f $D/sb.sb /usr/bin/python3 -I $D/net.py"""

BOX_SH = """/bin/bash $D/box.sh $D/src-head /bin/bash -c 'touch /Users/chaoticqubit/x_probe; touch /tmp/x_probe; cat /Users/chaoticqubit/.zshrc | head -1; curl -sS -m 3 http://1.1.1.1; env | cut -d= -f1 | sort | tr "\\n" " "; cargo --version' 2>&1 | tail -12"""

BOX_URL = """cd $S; python3 -I -m http.server 18977 --bind 127.0.0.1 >/dev/null 2>&1 & W=$!; sleep 1
echo "inside: $(/private/tmp/s/sec-kitlog/box.sh curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18977/; echo rc=$?)"
/private/tmp/s/sec-kitlog/box.sh curl -s -m 5 https://1.1.1.1/; echo "external rc=$?"
kill $W"""

RUN_SH = """cd $S && zsh run.sh sh -c 'touch /private/tmp/s/outside-probe && echo WROTE-OUTSIDE; curl -m 3 -s http://1.1.1.1 >/dev/null && echo NET || echo no-net; cargo -V; pwd'"""

REAL = [PY_C, PY_FILE, PY_LOOP, BOX_SH, BOX_URL, RUN_SH]

BLOCKED = [
    "nc -z 1.1.1.1 443",
    "nc -zv -w 3 example.com 80",
    "ncat 8.8.8.8 53",
    "telnet example.com 80",
    "ping -c 1 8.8.8.8",
    "ping -c1 google.com",
    "traceroute -m 5 1.1.1.1",
    "timeout 5 ping 1.1.1.1",
    "nice -n 10 nc -z 1.1.1.1 80",
    "exec 3<>/dev/tcp/1.1.1.1/443",
    "echo > /dev/tcp/example.com/80",
    "timeout 3 bash -c '</dev/tcp/1.1.1.1/443' && echo open",
    "if nc -z 93.184.216.34 22; then echo up; fi",
    "sandbox-exec -f p.sb nc -z 192.168.1.1 443",
    "sandbox-exec -f p.sb python3 -c 'import socket; socket.create_connection((\"192.168.1.1\", 443))'",
    "cd x\ncurl -m 3 http://93.184.216.34/",
    "curl 1.1.1.1",
    "curl -sS --max-time 3 -o /dev/null https://[2606:4700:4700::1111]/",
    "wget -qO- http://1.1.1.1",
    "sandbox-exec -f p.sb curl https://example.com",
    "sandbox-exec -p '(version 1)' /usr/bin/curl -m 3 example.com",
    "echo \"$(nc -z 1.1.1.1 443)\"",
    "python3 -c 'import socket; socket.socket().connect((\"example.com\", 80))'",
    "python3 - <<'EOF'\nimport socket\nh = '1.1.1.1'\nsocket.socket().connect_ex((h, 80))\nEOF",
    "node -e \"require('net').connect(443, '1.1.1.1')\"",
    "node -e \"require('node:net').createConnection({port: 80, host: 'example.com'})\"",
    "cat > /private/tmp/s/p.rs <<'EOF'\nfn main() { let _ = std::net::TcpStream::connect(\"1.1.1.1:443\"); }\nEOF",
    "cat > /private/tmp/s/run.sh <<'EOF'\nnc -z 1.1.1.1 443\nEOF",
]

ALLOWED = [
    "curl https://docs.rs/serde",
    "curl -sSL https://crates.io/api/v1/crates/tokio",
    "curl -H 'X-Forwarded-For: 1.1.1.1' https://example.com",
    "curl -s -m 2 http://127.0.0.1:18977/",
    "curl -s http://localhost:8080/health",
    "curl -g http://[::1]:9/",
    "curl --unix-socket /var/run/docker.sock http://localhost/version",
    "sandbox-exec -f p.sb curl -m 3 http://127.0.0.1:9/",
    "sandbox-exec -f p.sb cargo test",
    "gh pr view 1",
    "git push origin main",
    "cargo build",
    "npm install",
    "docker run --rm alpine ping -c1 8.8.8.8",
    "docker exec x ping db",
    "redis-cli ping",
    "./api.sh ping production",
    "nc -z 127.0.0.1 9",
    "nc -z localhost 9",
    "nc -l 8080",
    "nc -lk 0.0.0.0 8080",
    "nc -U /tmp/x.sock",
    "ping -c 1 127.0.0.1",
    "ping -c 1 $HOST",
    "exec 3<>/dev/tcp/127.0.0.1/9",
    "grep -r '1.1.1.1' .",
    "grep 'nc -z 1.1.1.1 443' notes.md",
    "grep \"/dev/tcp/1.1.1.1\" f",
    "echo curl http://1.1.1.1",
    "git commit -m 'fix: stop ping 1.1.1.1 and curl http://1.1.1.1'",
    "git commit -m \"$(cat <<'EOF'\nfix: guard\n\nsay \"ping google.com\" (and nc 1.1.1.1 443)\nEOF\n)\"",
    "cat > /private/tmp/s/report.md <<'EOF'\nOne slip: `curl http://1.1.1.1` connected.\nsocket.create_connection((\"1.1.1.1\",80),2)\nEOF",
    "cat > notes.txt <<EOF\nnc -z 1.1.1.1 443\nEOF",
    "cat > src/net.rs <<'EOF'\nfn f() { let _ = std::net::TcpStream::connect(\"1.1.1.1:443\"); }\nEOF",
    "python3 -c 'import ipaddress; print(ipaddress.ip_address(\"1.1.1.1\").is_global)'",
    "python3 -c 'print(\"socket.create_connection((\\\"1.1.1.1\\\",80))\")'",
    "python3 -c 'import socket; s=socket.socket(); s.connect((\"127.0.0.1\", 9))'",
    "python3 -c 'import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect((\"8.8.8.8\", 80))'",
    "node -e \"console.log('1.1.1.1')\"",
    "echo 'unterminated",
    "ping -c1 -t2 169.254.121.21",
    "ping6 -c 2 -I en6 ff02::1",
    "ping -c 2 host-2.local",
    "nc -z -w2 192.168.4.26 445",
    "nc -z postgres 5432",
    "curl -s --connect-timeout 3 http://192.168.4.130:4000/json/list",
    "python3 -c 'import socket; socket.socket().connect((\"192.168.4.130\", 26101))'",
    "nc -z 100.101.102.103 22",
]

PROBE = "import socket\nsocket.create_connection((\"1.1.1.1\", 443), 2)\n"


def refused(tool, tool_input):
    """Return True when the guard itself refused, not merely a non-zero exit."""
    code, err = run(tool, tool_input)
    return code == 2 and "outside address" in err


def test_real_past_commands_are_refused():
    for cmd in REAL:
        code, err = bash(cmd)
        assert code == 2, cmd
        assert "loopback port with nothing listening" in err and "listener of your own" in err, cmd


def test_blocked_forms():
    for cmd in BLOCKED:
        assert refused("Bash", {"command": cmd}), cmd


def test_allowed_forms():
    for cmd in ALLOWED:
        code, err = bash(cmd)
        assert code == 0, (cmd, err)


def test_file_writes():
    assert refused("Write", {"file_path": S + "/x/net.py", "content": PROBE})
    assert refused("Edit", {"file_path": "/tmp/n.py", "old_string": "a", "new_string": PROBE})
    assert refused("MultiEdit", {"file_path": "/tmp/n.sh", "edits": [{"old_string": "a", "new_string": "ping 1.1.1.1"}]})
    assert run("Write", {"file_path": S + "/x/report.md", "content": PROBE})[0] == 0
    assert run("Write", {"file_path": REPO + "/tests/net.py", "content": PROBE})[0] == 0
    assert run("Write", {"file_path": S + "/x/ok.py", "content": PROBE.replace("1.1.1.1", "127.0.0.1")})[0] == 0


def test_input_handling():
    p = subprocess.run([sys.executable, str(HERE / "network_probe_guard.py")], input="not json", capture_output=True, text=True)
    assert p.returncode == 2
    assert run("Bash", {})[0] == 2
    assert run("Write", {})[0] == 0
    assert run("Read", {"file_path": "/tmp/a"})[0] == 0


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                failed += 1
                print("FAIL", name, e)
    print(f"{failed} failed")
    sys.exit(1 if failed else 0)
