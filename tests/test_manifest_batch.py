"""inventory(index=True) reads all staged blobs through ONE git process, byte-identical to one process per file."""
import hashlib,subprocess
from tools import repository_manifest as rm


def _git(root,*args,data=None):return subprocess.run(['git',*args],cwd=root,input=data,capture_output=True,check=True).stdout


def _oracle(root):
    """Verbatim behaviour of the per-file implementation this replaced."""
    entries={}
    for record in _git(root,'ls-files','-s','-z').decode('utf-8').split('\0'):
        if not record:continue
        meta,name=record.split('\t',1)
        if name==rm.MANIFEST.name:continue
        data=_git(root,'cat-file','blob',meta.split()[1])
        entries[name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    return {'schema_version':1,'project':'lidar_lab_digital_twin','files':dict(sorted(entries.items()))}


def _repo(tmp_path):
    _git(tmp_path,'init','-q');_git(tmp_path,'config','core.autocrlf','false')
    files={'a.txt':b'one\n','empty.bin':b'','crlf.txt':b'x\r\ny\r\n','same.txt':b'one\n','no_newline':b'tail','sub/name with space.bin':bytes(range(256))*5000,
           'header_like.txt':b'0123 blob 7\nmissing\n','SOURCE_MANIFEST.json':b'{}'}
    for name,data in files.items():
        path=tmp_path/name;path.parent.mkdir(exist_ok=True);path.write_bytes(data)
    _git(tmp_path,'add','-A');(tmp_path/'a.txt').write_bytes(b'unstaged edit\n')
    return tmp_path


def test_index_inventory_is_identical_to_one_process_per_file(tmp_path):
    root=_repo(tmp_path);assert rm.inventory(root,index=True)==_oracle(root)
    assert list(rm.inventory(root,index=True)['files'])==list(_oracle(root)['files'])


def test_index_inventory_starts_a_bounded_number_of_git_processes(tmp_path,monkeypatch):
    root=_repo(tmp_path);started=[];real=subprocess.Popen.__init__
    monkeypatch.setattr(subprocess.Popen,'__init__',lambda self,args,*a,**k:(started.append(args),real(self,args,*a,**k))[1])
    rm.inventory(root,index=True);assert len(started)<=3
