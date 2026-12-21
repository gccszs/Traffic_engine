"""Local replay library. Only data records are imported, never HTML, JS or SQLite files."""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sqlite3
import time
from uuid import uuid4
import zlib

MAX_LINE = 16 * 1024 * 1024
MAX_UPLOAD = 2 * 1024**3
META = 'id,name,scenario,created,kind,last_step,coach'


def pack(value):
    return zlib.compress(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    separators=(',',':')).encode(), 1)


def unpack(blob):
    return json.loads(zlib.decompress(blob))


def title(value):
    if not isinstance(value,str) or not 1 <= len(value.strip()) <= 80 or not value.isprintable():
        raise ValueError('请输入 1–80 个可显示的字符作为回放名称。')
    return value.strip()


class ReplayLibrary:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        self.path = self.root / 'library.sqlite3'
        self.writer = sqlite3.connect(self.path,check_same_thread=False)
        self.writer.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS recordings (
                id TEXT PRIMARY KEY, name TEXT, scenario TEXT, created INTEGER,
                kind TEXT, last_step INTEGER, coach INTEGER, geometry BLOB);
            CREATE TABLE IF NOT EXISTS samples (
                id TEXT, step INTEGER, data BLOB, PRIMARY KEY(id,step)) WITHOUT ROWID;
        """)

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path,timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def reserve(self):
        if shutil.disk_usage(self.root).free < 128 * 1024**2:
            raise OSError('回放目录可用空间低于 128 MiB。')

    def capture(self, key, frame):
        step = frame['state']['step']
        if step % 64 == 0:
            self.reserve()
        record = {k:v for k,v in frame.items() if k!='geometry'}
        record['trace_available'] = False
        with self.writer as db:
            if step==0:
                name = frame['scenario']+' · '+time.strftime('%Y-%m-%d %H:%M:%S')
                db.execute('INSERT OR IGNORE INTO recordings VALUES(?,?,?,?,?,?,?,?)',
                           (key,name,frame['scenario'],time.time_ns(),'auto',0,int(bool(frame.get('coach_trial'))),
                            pack(frame['geometry'])))
            db.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?)',(key,step,pack(record)))
            db.execute('UPDATE recordings SET last_step=? WHERE id=?',(step,key))

    def catalog(self):
        with self.connection() as db:
            rows = db.execute(f"SELECT {META} FROM recordings WHERE kind!='loading' ORDER BY created DESC")
            return [dict(row) for row in rows]

    @staticmethod
    def _get(db,key):
        if not isinstance(key,str) or len(key)!=32:
            raise ValueError('回放编号无效。')
        row = db.execute("SELECT * FROM recordings WHERE id=? AND kind!='loading'",(key,)).fetchone()
        if not row:
            raise ValueError('回放不存在或已移除。')
        return row

    def metadata(self,key):
        with self.connection() as db:
            record=dict(self._get(db,key))
            record.pop('geometry')
            return record

    def change(self,request,active):
        if not isinstance(request,dict):
            raise ValueError('需要回放操作。')
        key,action = request.get('id'),request.get('action')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row=self._get(db,key)
            if action=='delete':
                if key==active:
                    raise ValueError('正在录制，请先停止本次仿真。')
                db.execute('DELETE FROM samples WHERE id=?',(key,))
                db.execute('DELETE FROM recordings WHERE id=?',(key,))
                return {'deleted':True}
            if action=='rename':
                db.execute('UPDATE recordings SET name=? WHERE id=?',(title(request.get('name')),key))
            elif action=='archive':
                self.reserve()
                saved=uuid4().hex
                db.execute('INSERT INTO recordings VALUES(?,?,?,?,?,?,?,?)',
                           (saved,title(request.get('name')),row['scenario'],time.time_ns(),
                            'archive',row['last_step'],row['coach'],row['geometry']))
                db.execute('INSERT INTO samples SELECT ?,step,data FROM samples WHERE id=?',(saved,key))
                key=saved
            else:
                raise ValueError('未知回放操作。')
        return {'id':key}

    def window(self,key,step):
        with self.connection() as db:
            db.execute('BEGIN')
            row = self._get(db,key)
            if not 0 <= step <= row['last_step']:
                raise ValueError('该仿真步不在回放范围内。')
            # Read the target first. Limit the preceding history and prefetch cost.
            frames, vehicles, volume = [],0,0
            small = row['coach'] and row['last_step']<=240
            lo, hi = (0,row['last_step']) if small else (max(0,step-89),step+24)
            for sample in db.execute('SELECT step,data FROM samples WHERE id=? AND step BETWEEN ? AND ? '
                                     'ORDER BY ABS(step-?),step',(key,lo,hi,step)):
                raw=zlib.decompress(sample['data'])
                state=json.loads(raw)
                vehicles+=len(state['state']['vehicles'])
                volume+=len(raw)
                if frames and (vehicles>60000 or volume>20*1024**2):
                    break
                frames.append(state)
            frames.sort(key=lambda f:f['state']['step'])
            if not frames or not frames[0]['state']['step']<=step<=frames[-1]['state']['step']:
                raise ValueError('回放缺少目标帧。')
            return {'geometry':unpack(row['geometry']),'frames':frames}

    def export(self,key):
        with self.connection() as db:
            db.execute('BEGIN')
            row=self._get(db,key)
            yield json.dumps({'format':'SimEngPI-1','name':row['name'],'last_step':row['last_step'],
                              'geometry':unpack(row['geometry'])},ensure_ascii=False).encode()+b'\n'
            for sample in db.execute('SELECT data FROM samples WHERE id=? ORDER BY step',(key,)):
                yield zlib.decompress(sample[0])+b'\n'

    def load(self,stream,length):
        if not 0 < length <= MAX_UPLOAD:
            raise ValueError('请选择不超过 2 GiB 的 JSONL 回放。')
        self.reserve()
        def line():
            nonlocal length
            raw=stream.readline(min(MAX_LINE+1,length))
            if not raw or len(raw)>MAX_LINE:
                raise ValueError('缺帧或单帧超过 16 MiB。')
            length-=len(raw)
            data=json.loads(raw)
            if not isinstance(data,dict):
                raise ValueError('每行必须是一个回放对象。')
            return data
        head=line()
        geometry,limit=head.get('geometry'),head.get('last_step')
        if (head.get('format')!='SimEngPI-1' or not isinstance(geometry,dict)
                or not isinstance(geometry.get('links'),list) or not isinstance(geometry.get('junctions'),list)
                or type(limit) is not int or not 0<=limit<=2147483647):
            raise ValueError('文件不是 SimEngPI 全程回放。')
        key=uuid4().hex
        with self.connection() as db:
            try:
                for step in range(limit+1):
                    f=line()
                    state=f.get('state')
                    if (not isinstance(state,dict) or state.get('step')!=step
                            or not isinstance(state.get('vehicles'),list)
                            or not isinstance(f.get('signals'),list) or not isinstance(f.get('events'),list)
                            or not isinstance(f.get('metrics'),dict) or not isinstance(f.get('scenario'),str)
                            or not isinstance(f.get('revision'),int) or not isinstance(f.get('run_id'),int)):
                        raise ValueError(f'第 {step} 步数据不完整或顺序错误。')
                    if not step:
                        identity=(f['scenario'],f['run_id'],f.get('session_id'))
                        db.execute('INSERT INTO recordings VALUES(?,?,?,?,?,?,?,?)',
                                   (key,title(head.get('name')),title(f['scenario']),time.time_ns(),
                                    'loading',limit,int(bool(f.get('coach_trial'))),pack(geometry)))
                    elif identity!=(f['scenario'],f['run_id'],f.get('session_id')):
                        raise ValueError('文件包含不同仿真场次。')
                    f.pop('geometry',None)
                    db.execute('INSERT INTO samples VALUES(?,?,?)',(key,step,pack(f)))
                    if step%32==0:
                        db.commit()
                        self.reserve()
                if length:
                    raise ValueError('回放末尾包含多余数据。')
                db.execute("UPDATE recordings SET kind='import' WHERE id=?",(key,))
            except Exception:
                db.rollback()
                with db:
                    db.execute('DELETE FROM samples WHERE id=?',(key,))
                    db.execute('DELETE FROM recordings WHERE id=?',(key,))
                raise
        return {'id':key}

    def close(self):
        self.writer.close()
