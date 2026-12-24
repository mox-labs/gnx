from dedupe import dedupe
from hypothesis import given
from hypothesis import strategies as st


@given(st.lists(st.integers()))
def test_keeps_first_seen_order(values):
    assert dedupe(values) == list(dict.fromkeys(values))


@given(st.lists(st.integers()))
def test_drops_every_repeat(values):
    assert len(dedupe(values)) == len(set(values))
