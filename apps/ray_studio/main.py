"""Ray Studio desktop front end. Run from any working directory."""
from pathlib import Path
import json
import os
from threading import Thread
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

ROOT = Path(__file__).resolve().parents[2]


class Studio:
    def __init__(self, root, folder):
        self.root = root
        self.image = folder / 'preview.png'
        self.job = self.source = self.frame = None
        root.title('Ray Studio')
        root.geometry('1120x700')
        root.minsize(780, 600)
        panel = tk.Frame(root, bg='#222831', padx=20, pady=16)
        panel.pack(side='left', fill='y')
        self.status = tk.StringVar(value='Open a scene or a model to begin')
        tk.Label(root, textvariable=self.status, bg='#202630', fg='#bbc6d5',
                 anchor='w', padx=16, pady=10).pack(side='bottom', fill='x')
        self.view = tk.Canvas(root, bg='#101419', highlightthickness=0)
        self.view.pack(fill='both', expand=True)
        self.view.bind('<Configure>', self.redraw)

        def label(text, title=False):
            widget = tk.Label(panel, text=text, anchor='w', justify='left', wraplength=226,
                              bg='#222831', fg='#ffbe77' if title else '#d6deea',
                              font=('Segoe UI', 16 if title else 10))
            widget.pack(fill='x', pady=5)
            return widget

        label('Ray Studio', True)
        self.open = ttk.Button(panel, text='Open scene or model…', command=self.choose)
        self.open.pack(fill='x')
        self.name = label('No file selected')
        self.values = {}
        self.fields = {}
        for key, default in [('Backend', 'cpu'), ('Samples', '12'), ('Depth', '4'),
                             ('Exposure EV', '0'), ('Width', '960'), ('Height', '540'),
                             ('Azimuth', '20'), ('Elevation', '15'), ('FOV', '42'), ('Key light', '16')]:
            if key == 'Width':
                label('Model setup   /   OBJ · glTF · GLB')
            row = tk.Frame(panel, bg='#222831')
            row.pack(fill='x', pady=4)
            tk.Label(row, text=key, bg='#222831', fg='#d6deea').pack(side='left')
            value = self.values[key] = tk.StringVar(value=default)
            if key == 'Backend':
                field = ttk.Combobox(row, textvariable=value, width=10,
                                     values=('cpu', 'dxr', 'vulkan'), state='readonly')
            else:
                field = ttk.Entry(row, textvariable=value, width=13)
            field.pack(side='right')
            self.fields[key] = field
        self.info = label('Scene files use their own camera and lighting.')
        self.run = ttk.Button(panel, text='Render', command=self.render, state='disabled')
        self.run.pack(fill='x', pady=6)
        self.save = ttk.Button(panel, text='Save PNG…', command=self.export, state='disabled')
        self.save.pack(fill='x')
        root.protocol('WM_DELETE_WINDOW', self.close)

    def close(self):
        if self.job:
            self.status.set('Rendering in progress. Close after completion.')
        else:
            self.root.destroy()

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[
            ('Scene or model', '*.rt *.xml *.nff *.obj *.glb *.gltf *.stl *.ply *.off')])
        if path:
            self.load(Path(path))

    def load(self, path):
        self.source = path.resolve()
        self.name.config(text=path.name)
        model = path.suffix.lower() in ('.obj', '.glb', '.gltf')
        for key in ('Width', 'Height', 'Azimuth', 'Elevation', 'FOV', 'Key light'):
            self.fields[key].config(state='normal' if model else 'disabled')
        self.info.config(text='Auto framing and softbox. Static material approximation.'
                         if model else 'Uses scene or converter camera and lighting.')
        self.frame = None
        self.redraw()
        self.run.config(state='normal')
        self.save.config(state='disabled')
        self.status.set('Ready')

    def render(self):
        opts = {k: v.get() for k, v in self.values.items()}
        if self.fields['Width'].instate(['disabled']):
            opts.update(Width='960', Height='540', Azimuth='20', Elevation='15', FOV='42', **{'Key light':'16'})
        cmd = [sys.executable, ROOT/'tools/render.py', self.source, self.image,
               '--backend', opts['Backend'], '--spp', opts['Samples'], '--depth', opts['Depth'],
               '--ev', opts['Exposure EV'], '--size', opts['Width'], opts['Height'],
               '--azimuth', opts['Azimuth'], '--elevation', opts['Elevation'],
               '--fov', opts['FOV'], '--key', opts['Key light']]
        self.job = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    encoding='utf-8', errors='replace',
                                    env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.log = []
        Thread(target=self.collect, daemon=True).start()
        for button in (self.run, self.open, self.save):
            button.config(state='disabled')
        self.status.set(f"Rendering   /   {opts['Backend']}   /   {opts['Samples']} spp")
        self.root.after(100, self.poll)

    def collect(self):
        self.log.append(self.job.communicate()[0])

    def poll(self):
        if not self.log:
            self.root.after(100, self.poll)
            return
        failed = self.job.returncode
        self.job = None
        for button in (self.run, self.open):
            button.config(state='normal')
        if failed:
            self.status.set('Render failed')
            messagebox.showerror('Ray Studio', self.log[0][-1800:])
            return
        stats = json.loads(self.log[0].splitlines()[-1])
        with Image.open(self.image) as im:
            self.frame = im.copy()
        self.redraw()
        self.save.config(state='normal')
        self.status.set(f"{self.frame.width} × {self.frame.height}    /    {stats['backend']}    /    "
                        f"{stats['elapsed_ms']/1000:.2f} s    /    Reinhard · sRGB")

    def redraw(self, event=None):
        self.view.delete('all')
        w, h = self.view.winfo_width(), self.view.winfo_height()
        if self.frame and min(w, h)>1:
            display = self.frame.copy()
            display.thumbnail((w, h), Image.Resampling.LANCZOS)
            self.bitmap = ImageTk.PhotoImage(display)
            self.view.create_image(w//2, h//2, image=self.bitmap)
        else:
            self.view.create_text(w//2, h//2, text='Render preview', fill='#8192a6')

    def export(self):
        path = filedialog.asksaveasfilename(defaultextension='.png', filetypes=[('PNG', '*.png')],
                                            initialfile=self.source.stem+'.png')
        if path and Path(path).suffix.lower() == '.png':
            shutil.copyfile(self.image, path)
            self.status.set(f'Saved   /   {path}')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        window = tk.Tk()
        app = Studio(window, Path(tmp))
        if len(sys.argv) == 2:
            app.load(Path(sys.argv[1]))
        window.mainloop()
