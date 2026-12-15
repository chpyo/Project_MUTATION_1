import pytest

import mwb.vault
from world import World


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


@pytest.fixture(autouse=True)
def no_fault():
    yield
    mwb.vault.FAULT_HOOK = None
