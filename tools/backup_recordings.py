"""A second, checked copy of the day's files when there is no single drive with room: spread over what there is.

    python tools/backup_recordings.py FOLDER... --to PLACE [PLACE...]

Name the folders in order of importance: they are copied in that order, each file whole, to the first place with room.
A place is any folder: USB sticks, a phone's SD card, a shared folder of a friend's laptop, an SSD. Recordings are many small
files, so one recording may be spread over several sticks; copying the folders back together restores it. Every copy is read back and
compared (SHA-256). Nothing is ever deleted or overwritten; a file that changed since its copy is kept beside it (guide.v2.json). Key files are left out. Run it again any time: it goes on where it stopped.
Exit 0: everything has a second copy. 1: something has not, or a folder was not there (named). 2: nothing done, wrong folders.
"""
from __future__ import annotations
import argparse,hashlib,json,os,shutil,sys
from pathlib import Path

INDEX='aethertwin_backup_index.json';RESERVE=200*1024**2  # bytes left free on each place


def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while block:=f.read(1<<20):h.update(block)
    return h.hexdigest()


def secret(path):return path.suffix.lower() in ('.key','.pem') or path.name.startswith(('id_','.env'))


def copy(source,target):
    """Copy, flush to the device, read back; the name appears only when the content is right."""
    target.parent.mkdir(parents=True,exist_ok=True);part=target.with_name(target.name+'.part');digest=hashlib.sha256()
    with open(source,'rb') as a,open(part,'wb') as b:
        while block:=a.read(1<<20):digest.update(block);b.write(block)
        b.flush();os.fsync(b.fileno())
    if sha256(part)!=digest.hexdigest():raise OSError('read back differently')
    os.replace(part,target);return digest.hexdigest()


def present(x,name):
    try:return (x/name).exists()
    except OSError:return False  # a share that dropped out: copying there fails and the next place is tried


def is_original(copy,folder):
    try:return copy.exists() and os.path.samefile(copy,folder)
    except OSError:return False  # the share dropped out just now: nothing can be copied there either


def main(argv=None,free=lambda p:shutil.disk_usage(p).free,reserve=RESERVE):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0],formatter_class=argparse.RawDescriptionHelpFormatter,epilog=__doc__)
    p.add_argument('folders',type=Path,nargs='+',help='Most important first');p.add_argument('--to',type=Path,nargs='+',required=True,metavar='PLACE');a=p.parse_args(argv)
    folders=[f.resolve() for f in a.folders];places=[x.resolve() for x in a.to]
    absent=[f for f in folders if not f.is_dir()];folders=[f for f in folders if f.is_dir()]
    for f in absent:print(f'NOT THERE, left out: {f}')
    if not folders:return 2
    for f in folders:
        if any(x==f or f in x.parents for x in places):print(f'A place inside {f} would copy itself');return 2
        for x in places:
            if is_original(x/f.name,f):print(f'{x} is where {f.name} already lies: that is the original, not a copy. Give another drive');return 2
    if len({f.name.lower() for f in folders})<len(folders):print('Two folders have the same name: copy them in separate runs to separate places');return 2
    index={}
    for x in list(places):
        try:
            x.mkdir(parents=True,exist_ok=True)
            try:index[x]=json.loads((x/INDEX).read_text(encoding='utf-8'))
            except (FileNotFoundError,ValueError):index[x]={}
            if not isinstance(index[x],dict):index[x]={}
            if any(x.stat().st_dev==f.stat().st_dev for f in folders):print(f'NOTE: {x} is on the same disk as the originals: if that disk dies, both are gone')
        except OSError as exc:print(f'{x} cannot be used: {exc}');places.remove(x)
    single=[];differ=[];left=[];newer=[];done=copied=0
    def same(x,name,digest):
        try:return sha256(x/name)==digest
        except OSError as exc:print(f'  {x}: {name} cannot be read back: {exc}',flush=True);return False
    for folder in folders:
        # The newest recording first: when room is short, today's data matter more than last month's.
        def order(q):top=folder/q.relative_to(folder).parts[0];return (-top.stat().st_mtime if top.is_dir() else -float('inf'),q.as_posix())
        for source in sorted((q for q in folder.rglob('*') if q.is_file()),key=order):
            name=(Path(folder.name)/source.relative_to(folder)).as_posix()
            try:size=source.stat().st_size
            except OSError as exc:print(f'  {name}: {exc}',flush=True);differ.append(name);continue
            if secret(source):left.append(name);continue
            there=[x for x in places if present(x,name)]
            there_before=bool(there)
            if there:
                try:digest=sha256(source)
                except OSError as exc:print(f'  {name}: {exc}',flush=True);differ.append(name);continue
                good=[x for x in there if same(x,name,digest)]
                if good:done+=1;index[good[0]].setdefault(name,{'sha256':digest,'bytes':size});continue
                # The old copy is as it was written, so the file itself changed: a new version goes beside it. A damaged copy is named.
                k=2
                while there and all((index[x].get(name) or {}).get('sha256') not in (None,digest) and same(x,name,index[x][name]['sha256']) for x in there):
                    name=(Path(folder.name)/source.relative_to(folder).with_name(f'{source.stem}.v{k}{source.suffix}')).as_posix();k+=1;there=[x for x in places if present(x,name)]
                    good=[x for x in there if same(x,name,digest)]
                    if good:break
                if good:done+=1;newer.append(name);continue
                if there:differ.append(name);continue
            for x in places:
                try:
                    if free(x)-size<reserve:continue
                    index[x][name]={'sha256':copy(source,x/name),'bytes':size};done+=1;copied+=size
                    if there_before:newer.append(name)
                    break
                except OSError as exc:print(f'  {x}: {name}: {exc}',flush=True)
            else:single.append((name,size));continue
            if done%100==0:print(f'  {done} files, {copied/1024**3:.1f} GB copied',flush=True)
        for x in places:
            try:(x/INDEX).write_text(json.dumps(index[x],indent=1),encoding='utf-8')
            except OSError as exc:print(f'  {x}: no index written: {exc}',flush=True)
        print(f'{folder.name}: '+('second copy complete' if not any(n.startswith(folder.name+'/') for n in [s[0] for s in single]+differ) else 'NOT complete'),flush=True)
    if newer:print(f'{len(newer)} files changed since their first copy, both are kept; the highest .v number is the newest: '+', '.join(newer[:10])+(' ...' if len(newer)>10 else ''))
    if left:print(f'Left out (keys): {", ".join(left)}')
    if differ:print('DIFFERENT or unreadable on the other side, left as they are; look at both: '+', '.join(differ[:10])+(f' and {len(differ)-10} more' if len(differ)>10 else ''))
    if single:
        print(f'ONE COPY ONLY: {len(single)} files, {sum(s for _,s in single)/1024**3:.2f} GB, from {single[0][0]} on. Add another place and run it again; delete nothing on the laptop')
    print(f'{done} files have a checked second copy ({copied/1024**3:.2f} GB copied now)'+('. Unplug the sticks, plug them in again and run it once more: only then is every file read from the stick itself' if copied else ''))
    return 1 if single or differ or absent else 0


if __name__=='__main__':raise SystemExit(main())
