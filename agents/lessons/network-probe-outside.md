# network-probe-outside

## Rule

A sandbox's network rule is checked against this machine only: a loopback port
with nothing listening, or a listener of your own. Never against an outside
address.

## The occurrences

Reviewer agents checked that their sandbox had no network by connecting to
1.1.1.1, and the profile was still too loose: `curl http://1.1.1.1` through a
sandbox wrapper, `socket.create_connection(("1.1.1.1", 80))` from a probe file,
and a loop that ran `s.connect((host, 443))` over 1.1.1.1.

## Why text was not enough

Every review brief already forbade it. The probe is written while the sandbox
profile is being built, so only a gate on the call itself cannot be skipped.

## The guard

`agents/hooks/network_probe_guard.py`, a PreToolUse hook on `Bash` and on
`Write|Edit|MultiEdit`, registered in `agents/settings.json`. It refuses `nc`,
`ncat`, `telnet`, `ping`, `traceroute`, `/dev/tcp`, `curl` or `wget` to a bare
outside IP (any outside host under `sandbox-exec`), and Python, Node or Rust
socket connects to a literal outside host. Code is read from `-c` and `-e`
arguments, from heredocs, and from files written to a temp directory.

LAN, link-local, multicast, `.local` and single-word hosts pass outside
`sandbox-exec`, because device and container work uses them.

It lets unclear cases pass: a host held in a shell variable or computed at run
time, a UDP connect, a script file it did not see written, code inside `docker`
or `ssh`, and clients other than the ones above. A `sandbox-exec` inside a
wrapper script such as `box.sh` is not seen, so only a public address is refused
there.

## How to verify

From the repo root:

    cd agents/hooks && python3 network_probe_guard_test.py

`test_real_past_commands_are_refused` feeds the hook the commands that ran. Move
the hook aside and they go red.
