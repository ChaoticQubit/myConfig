# Lessons index

id | trigger | guard | test | status
attribution-trailer | the harness injects a per-session reminder naming the Co-Authored-By Claude trailer and the Generated with Claude Code footer to add, so the text-only rule against attribution is contested on every turn | agents/hooks/no_agent_attribution.py | cd agents/hooks && python3 -c "import hooks_test as t; t.test_no_agent_attribution()" | guarded
worker-stale-base | a worker launched with isolation worktree gets a worktree cut from main while the work lives on a release branch, and commits on that stale base, which shows only at merge | agents/hooks/stale_base_guard.py | cd agents/hooks && python3 -c "import hooks_test as t; t.test_stale_base_guard()" | guarded
network-probe-outside | a reviewer checks that its sandbox has no network by connecting to an outside address, though every brief forbids it | agents/hooks/network_probe_guard.py | cd agents/hooks && python3 network_probe_guard_test.py | guarded
