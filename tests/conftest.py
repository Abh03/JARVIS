import copy, socket
from pathlib import Path
import pytest
from thin_jarvis.config import load
from thin_jarvis.memory import Memory
from thin_jarvis.adapters.fake import FakeAdapter
from thin_jarvis.service import Engine

@pytest.fixture
def config(tmp_path):
    c=copy.deepcopy(load())
    c['ai']['adapter']='fake';c['service']['state_dir']=str(tmp_path/'state');Path(c['service']['state_dir']).mkdir()
    c['ai']['workspace']=str(tmp_path/'workspace');c['browser']['profile_dir']=str(tmp_path/'state'/'browser')
    c['gmail']['token_file']=str(tmp_path/'state'/'missing-token.json');c['gmail']['enabled']=False
    c['browser']['enabled']=False;c['telegram']['enabled']=False
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));c['service']['port']=sock.getsockname()[1]
    return c

@pytest.fixture
def memory(tmp_path):
    m=Memory(tmp_path/'memory.sqlite3');yield m;m.close()

@pytest.fixture
def engine(config):
    return Engine(config,FakeAdapter())
