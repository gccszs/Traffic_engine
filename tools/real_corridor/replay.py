"""Self-contained paired playback. No live server and no external assets."""
import argparse
from base64 import b64encode
import json
from pathlib import Path
from corridor import fcd_steps
from figures import read, render, seconds


def records(root, mode):
    rows = seconds(root,mode)
    frames = []
    for i,(stamp,vehicles) in enumerate(fcd_steps(root/mode/'fcd.xml'),1):
        if float(stamp) != i-1:
            raise ValueError('Unexpected FCD clock')
        r = rows[i]
        cars = [dict(v) for v in vehicles]
        frames.append([int(r['on_edge']),round(float(r['mean_mps'])*3.6,2),int(r['arrived']),
                       [[float(v['x']),float(v['y']),float(v['angle'])] for v in cars]])
    return dict(frames=frames, decisions=read(root/mode/'decisions.json'))


def build(root,out):
    render(root,out)
    meta=read(root/'summary.json')
    path=read(root/'path.json')
    arms=[records(root,m) for m in ['realtime','forecast']]
    data=dict(arms=arms,first=meta['first_difference'],edges=[e['points'] for e in path],
              nominal=path[2]['speed_mps'],threshold=read(root/'protocol.json')['trigger'])
    plots=''.join('<figure><img alt="图5-'+str(k)+'" src="data:image/png;base64,'+
                  b64encode((out/f'5-{k}-preview.png').read_bytes()).decode()+'"></figure>'
                  for k in range(3,7))
    # Only numbers and generated records are embedded. Never inject OSM tags into HTML.
    page=Path(__file__).with_name('replay.html').read_text(encoding='utf-8-sig')
    (out/'index.html').write_text(page.replace('__DATA__',json.dumps(data, separators=(',',':')).replace('<','\\u003c'))
                                  .replace('__IMAGES__',plots),encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('run',type=Path)
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    build(args.run,args.report)
