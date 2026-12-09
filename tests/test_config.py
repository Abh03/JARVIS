import tomllib
from pathlib import Path
import pytest
from thin_jarvis.config import load

def rewritten(tmp_path,old,new):
    text=(Path(__file__).resolve().parents[1]/'config.example.toml').read_text()
    path=tmp_path/'config.toml';path.write_text(text.replace(old,new));return path

@pytest.mark.parametrize('old,new',[
    ('host = "127.0.0.1"','host = "0.0.0.0"'),
    ('adapter = "codex"','adapter = "claude"'),
    ('silence_seconds = 0.8','silence_seconds = 0.01'),
    ('max_chars = 2400','max_chars = 999999'),
    ('idle_seconds = 3600','idle_seconds = 0'),
])
def test_config_rejects_unsafe_or_unsupported_values(tmp_path,old,new):
    with pytest.raises(ValueError):load(rewritten(tmp_path,old,new))

def test_no_credential_in_example():
    text=(Path(__file__).resolve().parents[1]/'config.example.toml').read_text()
    config=tomllib.loads(text)
    assert 'token' not in config['telegram'] and config['service']['host']=='127.0.0.1'

@pytest.mark.parametrize('key,value',[('sandbox','all'),('approval_policy','sometimes'),('web_search','yes')])
def test_invalid_ai_access_policy(tmp_path,key,value):
    defaults={'sandbox':'danger-full-access','approval_policy':'never','web_search':'live'}
    with pytest.raises(ValueError):load(rewritten(tmp_path,f'{key} = "{defaults[key]}"',f'{key} = "{value}"'))
