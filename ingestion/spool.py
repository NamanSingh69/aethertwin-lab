"""Optional second copy of the raw data on the capture node (``--spool DIR``, off by default).

The messages the node sends (IMU rows, sweeps, encoded camera frames) are also written to files of its own disk,
whether or not a processing host is connected, so a lost Wi-Fi link does not lose them. tools/recover_spool.py turns
the folder into a recording. Loopback tested only; never run on the rig.

The device threads only append to a bounded queue; one writer thread does all disk work. A slow, full or failing card
loses copy data (counted in the node status), never stream data. At the size cap the oldest files of this run are
removed; files of earlier runs are never touched, and count towards the cap.

A file is ``MAGIC`` then records ``[u32 length][transport header, meta JSON, payload][u32 CRC32]``; the first record is
the node identity. No key, session tag or other secret is written. A record cut off by a power cut ends its file.
"""
from __future__ import annotations
from collections import deque
from pathlib import Path
import json,os,re,shutil,threading,time,zlib
import numpy as np
from . import raw_transport as rt

FILE_MAGIC=b'ATSPOOL1\n'
NAME=re.compile(r'spool-([0-9a-f]{12})-(\d{6})\.atsp')
ITEM_OVERHEAD=64  # bytes counted per queued item on top of its data


def encode(kind,meta,payload=b''):
    meta_bytes=rt._json(meta);header=rt.HEADER.pack(rt.MAGIC,rt.VERSION,kind,0,0,len(meta_bytes),len(payload))
    body=b''.join((header,meta_bytes,payload))
    return b''.join((rt.LENGTH.pack(len(body)),body,rt.LENGTH.pack(zlib.crc32(body))))


class Spool:
    def __init__(self,directory,*,max_bytes=8*1024**3,min_free_bytes=4*1024**3,file_bytes=64*1024**2,queue_bytes=32*1024**2,
                 sync_seconds=2.,free_bytes=None):
        self.directory=Path(directory);self.max_bytes=int(max_bytes);self.min_free_bytes=int(min_free_bytes)
        if self.max_bytes<1 or self.min_free_bytes<0 or file_bytes<1 or queue_bytes<1:raise ValueError('Spool limits must be positive')
        self.file_bytes=max(1,min(int(file_bytes),self.max_bytes//4));self.queue_bytes=int(queue_bytes);self.sync_seconds=float(sync_seconds)
        self.free_bytes=free_bytes or (lambda:shutil.disk_usage(self.directory).free)
        self.cv=threading.Condition();self.queue=deque();self.queued=0;self.closing=False;self.thread=None
        self.counts={'written':0,'written_bytes':0,'dropped_queue_full':0,'dropped_cap':0,'dropped_low_disk':0,'dropped_write_error':0,'rotated_files':0}
        self.last_error=None;self.stream=None;self.path=None;self.size=0;self.total=0;self.closed_files=deque();self.index=0
        self.session='';self.header=b'';self.retry_at=0.;self.synced=0.

    def start(self,identity,session):
        self.session=str(session)[:12];self.header=encode(rt.IDENTITY,identity)
        self.thread=threading.Thread(target=self._run,name='spool-writer',daemon=True);self.thread.start();return self

    # ---- device threads: never any disk work here
    def imu(self,seq,row):self._offer(rt.IMU,int(seq),np.asarray(row,'<f8').tobytes())
    def cloud(self,meta,points):self._offer(rt.CLOUD,meta,np.ascontiguousarray(points,'<f4'))
    def camera(self,meta,body):self._offer(rt.CAMERA,meta,body)

    def _offer(self,kind,key,data):
        size=ITEM_OVERHEAD+(data.nbytes if isinstance(data,np.ndarray) else len(data))
        with self.cv:
            if self.thread is None or self.closing:return
            if self.queued+size>self.queue_bytes:self.counts['dropped_queue_full']+=1;return
            self.queue.append((kind,key,data,size));self.queued+=size;self.cv.notify()

    def status(self):
        with self.cv:return {'directory':str(self.directory),**self.counts,'queued_bytes':self.queued,'last_error':self.last_error}

    def close(self,timeout=30.):
        with self.cv:self.closing=True;self.cv.notify_all()
        if self.thread is not None:self.thread.join(timeout)

    # ---- writer thread
    def _run(self):
        try:
            self.directory.mkdir(parents=True,exist_ok=True)
            self.total=sum(p.stat().st_size for p in self.directory.iterdir() if NAME.fullmatch(p.name))
        except OSError as error:self.last_error=f'{type(error).__name__}: {error}'
        while True:
            with self.cv:
                self.cv.wait_for(lambda:self.queue or self.closing,self.sync_seconds);closing=self.closing
                batch=[self.queue.popleft()] if self.queue else []
                # Contiguous IMU samples travel as one message, as on the wire.
                while (batch and batch[0][0]==rt.IMU and len(batch)<256 and self.queue and self.queue[0][0]==rt.IMU
                       and self.queue[0][1]==batch[-1][1]+1):batch.append(self.queue.popleft())
            if batch:
                self._store(batch)
                with self.cv:self.queued-=sum(item[3] for item in batch)
            elif closing:break
            self._sync()
        self._close_file()

    def _message(self,batch):
        kind,key,data,_=batch[0]
        if kind==rt.IMU:return encode(kind,{'first_seq':key,'count':len(batch)},b''.join(item[2] for item in batch))
        if kind==rt.CLOUD:return encode(kind,{**key,'shape':list(data.shape),'dtype':'<f4'},data.tobytes())
        return encode(kind,{**key,'index':0,'count':1,'bytes':len(data)},data)

    def _store(self,batch):
        items=len(batch)
        try:
            if time.monotonic()<self.retry_at:self.counts['dropped_write_error']+=items;return
            data=self._message(batch);new=self.stream is None or self.size+len(data)>self.file_bytes
            need=len(data)+(len(FILE_MAGIC)+len(self.header) if new else 0)
            if self.free_bytes()-need<self.min_free_bytes:self.counts['dropped_low_disk']+=items;return
            if new:self._close_file()
            while self.total+need>self.max_bytes and self.closed_files:self._remove_oldest()
            if self.total+need>self.max_bytes:self.counts['dropped_cap']+=items;return
            if new:self._open_file()
            self._write(data);self.size+=len(data);self.total+=len(data)
            self.counts['written']+=items;self.counts['written_bytes']+=len(data)
        except Exception as error:
            # The card is full, gone or failing: start a new file later, so a half-written record stays at the end of this one.
            self.counts['dropped_write_error']+=items;self.last_error=f'{type(error).__name__}: {error}'
            self.retry_at=time.monotonic()+1.;self._close_file()

    def _open_file(self):
        self.path=self.directory/f'spool-{self.session}-{self.index:06d}.atsp';self.stream=self.path.open('xb');self.index+=1;self.size=0
        self._write(FILE_MAGIC+self.header);self.size=len(FILE_MAGIC)+len(self.header);self.total+=self.size

    def _write(self,data):self.stream.write(data)

    def _sync(self):
        if self.stream is None or time.monotonic()-self.synced<self.sync_seconds:return
        self.synced=time.monotonic()
        try:self.stream.flush();os.fsync(self.stream.fileno())
        except OSError as error:self.last_error=f'{type(error).__name__}: {error}'

    def _close_file(self):
        if self.stream is None:return
        stream,self.stream=self.stream,None
        try:stream.flush();os.fsync(stream.fileno())
        except OSError as error:self.last_error=f'{type(error).__name__}: {error}'
        try:stream.close()
        except OSError:pass
        self.closed_files.append((self.path,self.size))

    def _remove_oldest(self):
        path,size=self.closed_files.popleft()
        try:path.unlink(missing_ok=True)
        except OSError as error:self.last_error=f'{type(error).__name__}: {error}';return
        self.total-=size;self.counts['rotated_files']+=1


def spool_files(directory):
    """{node session: its files in order}."""
    out={}
    for path in sorted(Path(directory).glob('spool-*.atsp')):
        match=NAME.fullmatch(path.name)
        if match:out.setdefault(match[1],[]).append(path)
    return out


def read_records(path,problems):
    """(kind, meta, payload) of one file, up to its end or its first cut off or damaged record, which is noted in ``problems``."""
    path=Path(path)
    def stop(what):problems.append(f'{path.name}: {what}')
    with path.open('rb') as stream:
        if stream.read(len(FILE_MAGIC))!=FILE_MAGIC:return stop('empty or not a spool file')
        count=0
        while True:
            prefix=stream.read(rt.LENGTH.size)
            if not prefix:return
            if len(prefix)<rt.LENGTH.size:return stop(f'cut off after {count} records')
            size=rt.LENGTH.unpack(prefix)[0]
            if not rt.HEADER.size<=size<=rt.MAX_MESSAGE:return stop(f'damaged after {count} records')
            body=stream.read(size);check=stream.read(rt.LENGTH.size)
            if len(body)<size or len(check)<rt.LENGTH.size:return stop(f'cut off after {count} records')
            if zlib.crc32(body)!=rt.LENGTH.unpack(check)[0]:return stop(f'damaged after {count} records')
            magic,version,kind,_,_,meta_len,payload_len=rt.HEADER.unpack_from(body)
            if magic!=rt.MAGIC or version!=rt.VERSION or rt.HEADER.size+meta_len+payload_len!=size:return stop(f'damaged after {count} records')
            count+=1;yield kind,json.loads(body[rt.HEADER.size:rt.HEADER.size+meta_len]),memoryview(body)[rt.HEADER.size+meta_len:]
