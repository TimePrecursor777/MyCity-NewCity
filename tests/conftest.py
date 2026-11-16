import pytest
from redrawn.core.registry import load_builtins
from redrawn.data.synthetic import build

load_builtins()


@pytest.fixture
def small_city():
    return build(size_m=6000, street_m=500, zone_m=2000, population=40_000, jobs=20_000)
