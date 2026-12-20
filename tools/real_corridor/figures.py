"""Render four publication figures from a completed GUI run, separately from the raw logs."""
import argparse
import csv
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.collections import LineCollection

from corridor import fingerprint, read_extract

B, T, O, I, G = '#155887','#006F66','#B64411','#132331','#495968'
W = 149.6/25.4*72
STYLE = {'font.family':['Times New Roman','SimSun'],'font.size':10.5,'text.color':I,
         'axes.labelcolor':I,'xtick.color':I,'ytick.color':I,'axes.edgecolor':G,
         'svg.fonttype':'none','svg.hashsalt':'real-corridor','axes.unicode_minus':False,
         'axes.spines.top':False,'axes.spines.right':False,'legend.frameon':False}


def read(p):
    return json.loads(p.read_text(encoding='utf-8'))


def sheet(h):
    f=plt.figure(figsize=(W/72,h/72),dpi=150,facecolor='white')
    ax=f.add_axes([0,0,1,1],xlim=(0,W),ylim=(h,0))
    ax.set_axis_off()
    def label(x,y,s,c=I,ha='center'):
        ax.text(x,y,s,color=c,ha=ha,va='center')
    def panel(x,y,w,hh):
        return f.add_axes([x/W,(h-y-hh)/h,w/W,hh/h])
    return f,ax,label,panel


def save(folder,f,k):
    f.savefig(folder/(k+'.png'),dpi=600)
    f.savefig(folder/(k+'.svg'),metadata={'Date':None})
    f.savefig(folder/(k+'-preview.png'),dpi=165)
    plt.close(f)


def map_view(root,out,edges,box):
    w,s,e,n=box
    scale=111195*math.cos(math.radians((s+n)/2))
    width,height=(e-w)*scale,(n-s)*111195
    elem=read_extract((root/'source.osm').read_bytes(),'source.osm')
    coords={z['id']:((z['lon']-w)*scale,(z['lat']-s)*111195) for z in elem if z['type']=='node'}
    roads,freeways=[],[]
    for z in elem:
        if z['type']!='way': continue
        kind=z['tags'].get('highway')
        if kind in (None,'footway','service','cycleway','steps','path','pedestrian'): continue
        lines=freeways if kind.startswith('motorway') else roads
        lines.append([coords[k] for k in z['nodes'] if k in coords])
    f,a,txt,panel=sheet(232)
    ax=panel(3,22,418,181)
    ax.set_facecolor('#F8FAFC')
    ax.add_collection(LineCollection(roads,colors='#BCC8D0',linewidths=.64))
    ax.add_collection(LineCollection(freeways,colors='#738492',linewidths=1.05))
    ax.add_patch(Rectangle((0,0),width,height,fc='none',ec=O,lw=1.3,ls='--',zorder=4))
    ax.add_collection(LineCollection([edge['points'] for edge in edges],colors=B,linewidths=2.3,zorder=5))
    for (x,y),title,c,offset in [(edges[0]['points'][0],'入口',B,(21,-19)),
                                 (edges[-1]['points'][-1],'出口',T,(-21,-18))]:
        ax.plot(x,y,'o',color=c,mec='white',ms=6,zorder=6)
        ax.annotate(title,(x,y),offset,xycoords='data',textcoords='offset points',ha='center',va='center',
                    bbox=dict(fc='white',ec='none',pad=1.6),arrowprops=dict(arrowstyle='-',color=c),color=c,zorder=7)
    ax.set(xlim=(-300,width+300),ylim=(-200,height+134),xticks=[],yticks=[])
    ax.set_aspect('equal',adjustable='box')
    ax.plot([-240,-40],[-135,-135],c=I,lw=1.5,marker='|')
    ax.text(-140,-108,'200 m',ha='center',bbox=dict(fc='white',ec='none',pad=.4))
    ax.annotate('N',(width+200,height+89),(width+200,height-58),ha='center',
                arrowprops={'arrowstyle':'-|>','color':I},bbox=dict(fc='white',ec='none',pad=1))
    for sp in ax.spines.values():sp.set_visible(True);sp.set_color('#CBD5DC')
    txt(3,10,edges[0]['road_name'] or 'Motorway',B,'left')
    txt(247,10,'虚线为截取边界',O)
    txt(373,10,'实线为主线',B)
    txt(W/2,218,'© OpenStreetMap contributors    ·    www.openstreetmap.org/copyright',G)
    save(out,f,'5-3')


def graph(root,out,edges):
    f,a,txt,panel=sheet(193)
    txt(3,11,'入口至出口的有向连接',B,'left')
    txt(421,11,'沿行驶方向展开，间距不按比例',G,'right')
    tree=ET.parse(root/'corridor.net.xml')
    xs=[46+83*i for i in range(5)]
    def lane(j,k):
        return 55+10*(k-(edges[j]['lanes']-1)/2)
    for j,e in enumerate(edges):
        x=xs[j]
        c=O if e['lanes']==3 else B
        for k in range(e['lanes']):
            y=lane(j,k)
            a.annotate('',(x+24,y),(x-24,y),arrowprops=dict(arrowstyle='->',color=c,lw=1.55))
        txt(x,30,f'E{j+1}',c)
        if j<4:
            for link in tree.findall('connection'):
                if link.get('from')==e['id'] and link.get('to')==edges[j+1]['id']:
                    a.plot([x+24,xs[j+1]-24],[lane(j,int(link.get('fromLane'))),
                           lane(j+1,int(link.get('toLane')))],color=G,lw=.85)
        txt(x,83,f'{e["lanes"]} 车道',c)
        txt(x,103,f'{e["length"]:.2f} m')
        txt(x,123,str(e['way_id']),G)
    a.plot([3,421],[137,137],color=G,lw=.6)
    txt(211,151,'各列依次标出车道数、首车道长度和 OSM 道路编号')
    txt(211,177,'E3 → E4　主线由三车道变为两车道，右侧分流车道不接入下游主线',O)
    save(out,f,'5-4')


def seconds(root,mode):
    with (root/mode/'seconds.csv').open() as file:
        return {int(row['s']):row for row in csv.DictReader(file)}


def frame(root,out,t):
    f,a,txt,panel=sheet(206)
    ax=panel(0,21,W,106)
    ax.imshow(plt.imread(root/f'forecast/gui_{t}.png'),interpolation='none')
    ax.set_axis_off()
    txt(3,10,f'SUMO-GUI     {t} s     预报组',B,'left')
    txt(421,10,'行驶方向向左',G,'right')
    for y,lw in [(128,1.5),(155,.75),(199,1.5)]:
        a.plot([3,421],[y,y],lw=lw,color=I,solid_capstyle='butt')
    txt(4,145,'TraCI 读取时刻',G,'left')
    txt(195,145,'受控段车辆数',G)
    txt(338,145,'受控段平均实速（km/h）',G)
    rows=seconds(root,'forecast')
    for i in (0,1):
        r=rows[t+i]
        y=166+i*20
        txt(4,y,f'{t+i} s',I,'left')
        txt(195,y,r['on_edge'])
        txt(338,y,f'{float(r["mean_mps"])*3.6:.2f}',T)
    save(out,f,'5-5')


def linkage(root,out,t,protocol):
    f,a,txt,panel=sheet(231)
    rt,fc=(read(root/m/'decisions.json') for m in ('realtime','forecast'))
    j=next(i for i,z in enumerate(fc) if z['t']==t)
    z=fc[j]
    lim=protocol['trigger']
    txt(3,10,'入口计数与下一分钟预报（辆）',B,'left')
    txt(421,10,f'触发线 {lim} 辆 / 60 s',O,'right')
    ax=panel(34,31,380,70)
    ax.axhline(lim,ls='--',c=O,lw=1)
    ax.plot([d['t'] for d in fc],[d['observed'] for d in fc],'-o',ms=4,c=B,lw=1.2)
    ax.plot([t,t+60],[z['observed'],z['forecast']],':',c=T,lw=1.5,marker='s',markevery=[1],mfc='none',ms=9,mew=1.2)
    ax.set(xlim=(0,fc[-1]['t']+15),ylim=(0,70),yticks=[0,20,40,60],xticks=range(0,fc[-1]['t']+1,120))
    ax.axvline(t,ls=':',lw=.8,c=G)
    txt(223,130,'分钟窗口结束时刻（s）')
    txt(3,153,f'{t} s   前两窗实测 {z["previous"]}、{z["observed"]} 辆',B,'left')
    txt(419,153,f'方框为预报 {z["forecast"]} 辆，下一窗实测 {fc[j+1]["observed"]} 辆',T,'right')
    for y,lw in [(166,1.5),(190,.75),(229,1.5)]:
        a.plot([3,421],[y,y],lw=lw,color=I,solid_capstyle='butt')
    txt(3,180,'策略',G,'left')
    txt(171,180,'请求值（km/h）',G)
    txt(339,180,'三车道回读值（km/h）',G)
    for i,(name,d) in enumerate([('实时组',rt[j]),('预报组',z)]):
        y=199+20*i
        txt(3,y,name,[B,T][i],'left')
        txt(171,y,f'{d["request_mps"]*3.6:.1f}')
        txt(339,y,'    '.join(f'{v*3.6:.1f}' for v in d['actual_mps']))
    save(out,f,'5-6')


def render(root,out):
    for name,digest in read(root/'sha256.json').items():
        if fingerprint(root/name)!=digest:
            raise ValueError(f'File has changed: {name}')
    meta=read(root/'summary.json')
    edges=read(root/'path.json')
    t=meta['first_difference']
    if not t or not (root/f'forecast/gui_{t}.png').exists() or len(edges)!=5 or meta['edge']!=edges[2]['id']:
        raise ValueError('This figure layout requires the five-edge GUI demonstration and an action difference')
    protocol=read(root/'protocol.json')
    out.mkdir(parents=True,exist_ok=True)
    with mpl.rc_context(STYLE):
        map_view(root,out,edges,protocol['box'])
        graph(root,out,edges)
        frame(root,out,t)
        linkage(root,out,t,protocol)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('run',type=Path)
    parser.add_argument('figures',type=Path)
    args=parser.parse_args()
    render(args.run,args.figures)
