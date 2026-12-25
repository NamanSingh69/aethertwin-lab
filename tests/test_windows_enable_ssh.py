"""The laptop's key must get a line of its own in administrators_authorized_keys. Runs only that part of the script, on a scratch folder."""
import os,subprocess
from pathlib import Path
import pytest

SCRIPT=Path(__file__).resolve().parents[1]/'deployment/lab/windows_enable_ssh.ps1'
OLD='ssh-ed25519 AAAAold desktop';NEW='ssh-ed25519 AAAAnew laptop'


@pytest.mark.skipif(os.name!='nt',reason='Windows PowerShell only')
@pytest.mark.parametrize('existing,expected',[(None,[NEW]),('',[NEW]),(OLD,[OLD,NEW]),(OLD+'\r\n',[OLD,NEW]),(OLD+'\r\n'+NEW,[OLD,NEW])])
def test_the_new_key_never_joins_the_line_before_it(tmp_path,existing,expected):
    text=SCRIPT.read_text(encoding='utf-8');part=text[text.index('$keys='):text.index('icacls $keys')]
    (tmp_path/'ssh').mkdir();keys=tmp_path/'ssh/administrators_authorized_keys'
    if existing is not None:keys.write_bytes(existing.encode())
    command=f"$ErrorActionPreference='Stop';$env:ProgramData='{tmp_path}';$key='{NEW}'\n{part}"
    for _ in range(2):  # a second run adds nothing
        subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],check=True,capture_output=True,text=True)
        assert keys.read_text().splitlines()==expected


@pytest.mark.skipif(os.name!='nt',reason='Windows PowerShell only')
@pytest.mark.parametrize('encoding',['utf-16','utf-8-sig'])
@pytest.mark.parametrize('existing',[OLD,OLD+'\r\n'+NEW])
def test_a_key_file_that_sshd_cannot_read_is_written_again_in_ascii(tmp_path,encoding,existing):
    text=SCRIPT.read_text(encoding='utf-8');part=text[text.index('$keys='):text.index('icacls $keys')]
    (tmp_path/'ssh').mkdir();keys=tmp_path/'ssh/administrators_authorized_keys';keys.write_bytes(existing.encode(encoding))
    command=f"$ErrorActionPreference='Stop';$env:ProgramData='{tmp_path}';$key='{NEW}'\n{part}"
    subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],check=True,capture_output=True,text=True)
    assert keys.read_bytes().decode('ascii').splitlines()==[OLD,NEW]
