import pytest

from pipeline.config import PipelineError, parse_run_id


def test_valid():
    r = parse_run_id("claude-free_S1_A_01")
    assert (r.model, r.scenario, r.style, r.number) == ("claude-free", "S1", "A", 1)
    assert r.image == "p3-claude-free_s1_a_01" and r.container == "p3-claude-free_S1_A_01"
    assert r.prompt_path.name == "S1_A.txt"


@pytest.mark.parametrize("bad", [
    "claude-free_S1_A_1", "claude-free_S1_A_001", "gpt_S1_A_01", "claude-free_S9_A_01",
    "claude-free_S1_B_01", "claude-free_s1_A_01", "claude-free_S1_A_01_x", "../x_S1_A_01", "",
    "claude-free_S1_A_01/../x",
])
def test_invalid(bad):
    with pytest.raises(PipelineError):
        parse_run_id(bad)


@pytest.mark.parametrize("m", ["claude-free", "claude-paid", "chatgpt", "gemini", "deepseek"])
def test_models(m):
    assert parse_run_id(f"{m}_S2_D_12").model == m
