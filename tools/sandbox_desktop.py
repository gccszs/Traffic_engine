"""Run the traffic sandbox directly in a Windows desktop window."""

import argparse
import math
import tkinter as tk
from tkinter import ttk

from sandbox_server import EngineError, ROOT, Sandbox


SCENES = {'单向直路': 'straight', '四臂路口': 'junction', '双路口走廊': 'corridor',
          '高速匝道': 'ramp', '混合路网': 'mixed'}
MODELS = {'Gipps': 'G', 'IDM': 'D', '旧版 IDM': 'I'}
STATUS = {'paused': '已暂停', 'running': '运行中', 'stopped': '已停止', 'error': '引擎错误'}


class Desktop:
    def __init__(self, window, sandbox):
        self.window, self.sandbox = window, sandbox
        self.revision = None
        self.frame = None
        window.title('SimEngPI 交通仿真沙盘')
        window.geometry('1050x670')
        window.minsize(750, 500)
        toolbar = ttk.Frame(window, padding=12)
        toolbar.pack(fill='x')
        self.scene = ttk.Combobox(toolbar, values=tuple(SCENES), state='readonly', width=14)
        self.scene.current(0)
        self.scene.pack(side='left', padx=(0, 8))
        ttk.Button(toolbar, text='加载场景', command=self.load).pack(side='left', padx=(0, 8))
        self.buttons = {}
        for action, label in [('run', '运行'), ('pause', '暂停'), ('step', '单步'), ('stop', '停止')]:
            button = ttk.Button(toolbar, text=label, width=7, command=lambda a=action: self.control(a))
            self.buttons[action] = button
            button.pack(side='left', padx=2)
        self.model = ttk.Combobox(toolbar, values=tuple(MODELS), state='readonly', width=9)
        self.model.current(0)
        self.model.pack(side='left', padx=(10, 3))
        self.model.bind('<<ComboboxSelected>>', lambda _: self.command(action='model', model=MODELS[self.model.get()]))
        rate = ttk.Combobox(toolbar, values=('1', '2', '4', '8'), width=3, state='readonly')
        rate.current(1)
        rate.pack(side='left', padx=(8, 3))
        ttk.Label(toolbar, text='步/秒').pack(side='left')
        rate.bind('<<ComboboxSelected>>', lambda _: self.command(action='rate', rate=int(rate.get())))
        self.metrics = ttk.Label(window, padding=(14, 8), font=('Microsoft YaHei UI', 10))
        self.metrics.pack(fill='x')
        self.canvas = tk.Canvas(window, bg='#111f2c', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, padx=12)
        self.canvas.bind('<Configure>', lambda _: self.draw())
        self.feedback = ttk.Label(window, padding=(14, 8))
        self.feedback.pack(fill='x')
        self.refresh()

    def load(self):
        self.command(action='load', scenario=SCENES[self.scene.get()])

    def control(self, action):
        self.command(action=action, **({'count': 1} if action == 'step' else {}))

    def command(self, **request):
        try:
            self.sandbox.command(request)
        except (EngineError, ValueError, OSError) as error:
            self.feedback.configure(text=str(error))
        else:
            self.feedback.configure(text='')

    def refresh(self):
        frame = self.sandbox.view()
        if frame['revision'] != self.revision:
            self.frame, self.revision = frame, frame['revision']
            mode, state, metrics = frame['mode'], frame['state'] or {}, frame['metrics']
            self.metrics.configure(text=(f"{STATUS[mode]}    步数 {state.get('step', 0)}    "
                                         f"在网 {state.get('active_vehicles', 0)}    "
                                         f"离网 {metrics.get('exited', 0)}    排队 {metrics.get('approach_queue', 0)}"))
            for action, button in self.buttons.items():
                allowed = mode in ({'run': ('paused',), 'pause': ('running',),
                                    'step': ('paused',), 'stop': ('running', 'paused', 'error')}[action])
                button.state(['!disabled'] if allowed else ['disabled'])
            self.model.state(['!disabled'] if mode in ('running', 'paused') else ['disabled'])
            if state:
                self.model.set(next((label for label, code in MODELS.items() if code == state.get('following_model')), ''))
            if frame['error']:
                self.feedback.configure(text=frame['error'])
            self.draw()
        self.window.after(80, self.refresh)

    def draw(self):
        self.canvas.delete('all')
        if not self.frame or not self.frame['geometry']:
            return
        links = self.frame['geometry']['links']
        points = [point for link in links for point in link['points']]
        if not points:
            return
        xs, ys = zip(*points)
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        scale = min(max(1, width - 60) / max(1, x1 - x0), max(1, height - 60) / max(1, y1 - y0))

        def point(x, y):
            return (width / 2 + (x - (x0 + x1) / 2) * scale,
                    height / 2 - (y - (y0 + y1) / 2) * scale)

        for link in links:
            coordinates = [coordinate for position in link['points'] for coordinate in point(*position)]
            self.canvas.create_line(*coordinates, width=max(10, link['lanes'] * 9), fill='#3d566b', capstyle='round')
            self.canvas.create_line(*coordinates, width=1, fill='#8da4b6', dash=(5, 7))
        for signal in self.frame['signals']:
            for phase in signal['phases']:
                color = {'R': '#f27676', 'Y': '#f1b955', 'G': '#64d38f'}.get(phase['color'], '#9aaebc')
                for position in phase.get('approaches', []):
                    x, y = point(position['x'], position['y'])
                    self.canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline='', tags='signal')
        for vehicle in (self.frame['state'] or {}).get('vehicles', []):
            if not all(math.isfinite(vehicle.get(axis, math.nan)) for axis in ('x', 'y')):
                continue
            x, y = point(vehicle['x'], vehicle['y'])
            fill = '#f1b955' if vehicle['speed'] == 0 else '#55d5da'
            self.canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=fill, outline='', tags='vehicle')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', action='store_true', help='Verify the desktop canvas with the real engine and exit')
    args = parser.parse_args()
    window = tk.Tk()
    sandbox = Sandbox(ROOT / 'build/x64/Release/SimulationEngine.exe')
    try:
        sandbox.command({'action': 'load', 'scenario': 'straight', **({'seed': 723} if args.smoke else {})})
        if args.smoke:
            sandbox.command({'action': 'step', 'count': 20})
        desktop = Desktop(window, sandbox)
        if args.smoke:
            window.update_idletasks()
            desktop.draw()
            assert desktop.canvas.find_withtag('vehicle'), 'No real vehicles were drawn'
            print('Desktop canvas rendered real vehicles at step 20.')
        else:
            window.mainloop()
    finally:
        sandbox.close()
        if args.smoke:
            window.destroy()


if __name__ == '__main__':
    main()
