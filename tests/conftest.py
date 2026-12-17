import pytest

import mwb.vault
from world import World


@pytest.fixture
def w(tmp_path_factory):
    return World(tmp_path_factory.mktemp("w"))  # 시험 이름이 패킷 경로에 들어가지 않게 한다


@pytest.fixture(autouse=True)
def no_fault():
    yield
    mwb.vault.FAULT_HOOK = None
