"""Every built-in agent explains itself on the Agents screen; keep that text
honest by checking it against what the code actually reads."""

from __future__ import annotations

import inspect
import re

import pytest

from sw_agents.builtin import register_builtin_agents
from sw_agents.registry import list_agents

register_builtin_agents()
AGENTS = list_agents()


@pytest.mark.parametrize("agent", AGENTS, ids=lambda a: a.key)
def test_agent_is_described(agent):
    assert agent.description and agent.how_it_works and agent.reads_tables and agent.ai_usage


@pytest.mark.parametrize("agent", AGENTS, ids=lambda a: a.key)
def test_documented_parameters_match_the_code(agent):
    source = inspect.getsource(inspect.getmodule(agent))
    read = dict(re.findall(r'params\.get\(\s*"(\w+)",\s*([^)\n]+?)\s*\)', source))
    documented = {p.name: p for p in agent.parameters}
    assert set(documented) == set(read), "update the agent's `parameters` to match its params.get calls"
    for name, default_src in read.items():
        if default_src.startswith("_"):
            continue  # a module constant; checked by eye
        assert documented[name].default == eval(default_src), name  # our own source
