# Lessons index

id | trigger | guard | test | status
attribution-trailer | the harness injects a per-session reminder naming the Co-Authored-By Claude trailer and the Generated with Claude Code footer to add, so the text-only rule against attribution is contested on every turn | agents/hooks/no_agent_attribution.py | cd agents/hooks && python3 -c "import hooks_test as t; t.test_no_agent_attribution()" | guarded
