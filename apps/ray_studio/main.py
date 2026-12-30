"""Ray Studio, a scene-independent desktop renderer."""
from pathlib import Path
import json
from queue import Queue, Empty
import sys
from threading import Thread
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import ImageTk, Image
import numpy as np

if __package__:
    from . import engine, viewport
else:
    import engine, viewport


class Studio:
    def __init__(self, root):
        self.root = root
        self.source = self.frame = self.job = None
        self.passes = {}
        self.values = {}
        self.events = Queue(maxsize=3)
        self.session = engine.resident.Resident()
        self.mats, self.lights = {}, {}
        self.reset()
        root.title('Ray Studio')
        root.geometry('1200x760')
        root.minsize(880,660)
        panel = ttk.Frame(root,padding=14)
        panel.pack(side='left',fill='y')
        ttk.Label(panel,text='Ray Studio',font=('Segoe UI',18,'bold')).pack(anchor='w')
        self.name = ttk.Label(panel,text='Open a scene or model',wraplength=290)
        self.name.pack(anchor='w',pady=8)
        def buttons(parent,*pairs):
            row = ttk.Frame(parent)
            row.pack(fill='x',pady=4)
            for title,callback in pairs:
                ttk.Button(row,text=title,command=callback).pack(side='left',fill='x',expand=True)
        buttons(panel,('Open…',self.choose),('Save project…',self.project))
        tabs = ttk.Notebook(panel)
        tabs.pack(fill='both',expand=True,pady=8)
        def page(name):
            f = ttk.Frame(tabs,padding=10)
            tabs.add(f,text=name)
            return f
        def entry(f,title,key,value='',items=None):
            row = ttk.Frame(f)
            row.pack(fill='x',pady=3)
            ttk.Label(row,text=title).pack(side='left')
            var = self.values[key] = tk.StringVar(value=value)
            field = (ttk.Combobox(row,textvariable=var,values=items,width=16,state='readonly')
                     if items is not None else ttk.Entry(row,textvariable=var,width=19))
            field.pack(side='right')
            return field
        def check(f,title,key,default=False):
            var = self.values[key] = tk.BooleanVar(value=default)
            ttk.Checkbutton(f,text=title,variable=var).pack(anchor='w',pady=4)
        def note(f,text):
            ttk.Label(f,text=text,wraplength=265,foreground='#526176').pack(anchor='w',pady=6)
        f = page('Render')
        entry(f,'Backend','backend','cpu',['cpu','dxr','vulkan'])
        entry(f,'Samples','spp','12')
        entry(f,'Depth','depth','4')
        entry(f,'Exposure EV','ev','0')
        check(f,'Keep GPU session','resident',True)
        check(f,'Progressive accumulation','progressive')
        check(f,'Albedo + normal AOVs','guides')
        note(f,'Drag to orbit · Right drag to pan · Wheel to dolly. Release to trace a small preview.')
        buttons(f,('Reset view',self.home))
        note(f,'OBJ / glTF / GLB setup')
        for k,v in [('width',960),('height',540),('azimuth',20),('elevation',15),('fov',42),('key',16)]:
            entry(f,k.title(),k,str(v))
        f = page('Surface')
        note(f,'Select a material after Preview. Edit its RT definition, then Apply and render.')
        self.material = entry(f,'Material','material','',[])
        self.material.bind('<<ComboboxSelected>>',self.select)
        self.definition = tk.StringVar()
        ttk.Entry(f,textvariable=self.definition).pack(fill='x',pady=6)
        note(f,'Examples\ndiffuse 0.6 0.4 0.2\nggx 0.8 0.7 0.5 0.25\nglass 1 1 1 1.5\nlight 12 10 8\nStudio @ lights take linear RGB only.')
        buttons(f,('Apply',self.apply),('Revert',lambda:self.apply(True)))
        note(f,'Environment · linear HDR / EXR / PFM')
        entry(f,'File','sky')
        entry(f,'Intensity','sky_scale','1')
        buttons(f,('Browse…',self.sky),('Clear',lambda:self.values['sky'].set('')))
        f = page('Light Mix')
        check(f,'Single-pass Light Mix + AOVs','single')
        note(f,'Off: isolate one source with paired renders. On: use the layer controls below after Render.')
        self.light = entry(f,'Source','mix','',[''])
        note(f,'Adjust the isolated contribution after rendering.')
        entry(f,'Gain RGB','gain','1 1 1')
        self.channel = entry(f,'View','channel','Beauty',['Beauty'])
        self.channel.bind('<<ComboboxSelected>>',lambda e:self.refresh())
        buttons(f,('Update image',self.refresh))
        self.layer = entry(f,'Layer','layer','',[])
        self.layer.bind('<<ComboboxSelected>>',lambda e:self.show_gain())
        entry(f,'Layer RGB','layer_gain','1 1 1')
        buttons(f,('Apply layer gain',self.apply_gain))
        note(f,'Layer gains affect Beauty. EXR preserves the original light and lobe layers.')
        buttons(panel,('Preview',lambda:self.render(True)),('Render',self.render))
        buttons(panel,('Save PNG…',self.png),('Save EXR…',self.exr))
        self.status = tk.StringVar(value='Ready')
        ttk.Label(root,textvariable=self.status,padding=10).pack(side='bottom',fill='x')
        self.view = tk.Canvas(root,bg='#101419',highlightthickness=0)
        self.view.pack(fill='both',expand=True)
        self.view.bind('<Configure>',self.redraw)
        self.view.bind('<MouseWheel>',self.wheel)
        self.timer = None
        for b in (1,3):
            self.view.bind(f'<ButtonPress-{b}>',self.start)
            self.view.bind(f'<B{b}-Motion>',lambda e,pan=b==3:self.move(e,pan))
            self.view.bind(f'<ButtonRelease-{b}>',lambda e:self.schedule())
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.defaults = self.settings()

    def reset(self):
        self.proxy = None
        self.orbit = [0,0,1,0,0]
        self.materials, self.overrides = {}, {}
        self.gains = {}

    def close(self):
        if not self.job:
            self.session.close()
            self.root.destroy()
        else:
            self.status.set('Wait for the current render to finish.')

    def settings(self):
        return {k:v.get() for k,v in self.values.items() if k not in ('material','channel')}

    def choose(self):
        if self.job: return
        path = filedialog.askopenfilename(filetypes=[
            ('Scene, project or model','*.raystudio *.rt *.blend *.xml *.nff *.obj *.glb *.gltf *.stl *.ply *.off')])
        if path: self.load(Path(path))

    def load(self,path):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        data = {}
        if path.suffix.lower()=='.raystudio':
            data = json.loads(path.read_text(encoding='utf8'))
            if data['version']!=1: raise ValueError('Unsupported project')
            path = path.parent / data['source']
        self.session.close()
        self.source = path.resolve(strict=True)
        self.reset()
        for k,v in self.defaults.items():
            self.values[k].set(data.get('settings',{}).get(k,v))
        if data:
            self.gains = data.get('gains',{})
            self.orbit,self.materials,self.overrides = data['orbit'],data['materials'],data['lights']
        elif path.with_suffix('.wfl').exists():
            self.values['backend'].set('vulkan')
        self.name.config(text=path.name)
        self.frame = None
        self.passes = {}
        self.catalog(({},{}))
        self.redraw()
        self.status.set('Ready · Preview to inspect materials')

    def project(self):
        if not self.source: return
        path = filedialog.asksaveasfilename(defaultextension='.raystudio',filetypes=[('Project','*.raystudio')])
        if path and Path(path).suffix.lower()=='.raystudio':
            Path(path).write_text(json.dumps(dict(version=1,source=str(self.source),settings=self.settings(),
                orbit=self.orbit,materials=self.materials,lights=self.overrides,gains=self.gains),indent=2),encoding='utf8')

    def sky(self):
        path = filedialog.askopenfilename(filetypes=[('Environment','*.hdr *.exr *.pfm')])
        if path: self.values['sky'].set(path)

    def catalog(self,data):
        self.mats,self.lights = data
        names = list(self.mats)+list(self.lights)
        self.material.config(values=names)
        if self.material.get() not in names:
            self.material.set(names[0] if names else '')
        self.select()
        self.light.config(values=['']+list(self.lights)+[k for k,v in self.mats.items()
                          if self.materials.get(k,v).startswith('light ')])

    def select(self,event=None):
        key = self.material.get()
        self.definition.set({**self.mats,**self.lights,**self.materials,**self.overrides}.get(key,''))

    def apply(self,revert=False):
        key = self.material.get()
        if not key: return
        edits = self.overrides if key in self.lights else self.materials
        if revert:
            edits.pop(key,None)
        else:
            value = self.definition.get().split()
            if key in self.lights and len(value)!=3:
                return messagebox.showerror('Light','Enter three RGB values')
            edits[key] = ' '.join(value)
        self.catalog((self.mats,self.lights))

    def home(self):
        self.orbit = [0,0,1,0,0]
        self.schedule()

    def start(self,e):
        self.anchor = (e.x,e.y)

    def move(self,e,pan):
        if self.job: return
        dx,dy = e.x-self.anchor[0],e.y-self.anchor[1]
        self.start(e)
        o = self.orbit
        if pan:
            o[3] -= dx*.002*o[2]
            o[4] += dy*.002*o[2]
        else:
            o[0] -= dx*.35
            o[1] = max(-88,min(88,o[1]+dy*.35))
        self.show_proxy()
        self.status.set(f'Yaw {o[0]:.1f}°   Pitch {o[1]:.1f}°   Distance ×{o[2]:.2f}')

    def show_proxy(self):
        if self.proxy:
            w,h = self.view.winfo_width(),self.view.winfo_height()
            self.bitmap = ImageTk.PhotoImage(viewport.project(self.proxy,self.orbit,w,h))
            self.view.delete('all')
            self.view.create_image(w//2,h//2,image=self.bitmap)

    def wheel(self,e):
        if self.job: return
        self.orbit[2] = min(100,max(.01,self.orbit[2]*(.88 if e.delta>0 else 1/.88)))
        self.show_proxy()
        self.schedule()

    def schedule(self):
        if self.timer: self.root.after_cancel(self.timer)
        self.timer = self.root.after(280,lambda:self.render(True))

    def render(self,preview=False):
        if self.timer: self.root.after_cancel(self.timer)
        self.timer = None
        if self.job or not self.source: return
        opts = self.settings()
        opts.update(has_proxy=self.proxy is not None and self.source.suffix.lower()=='.rt',size=[opts['width'],opts['height']],orbit=self.orbit.copy(),
                    materials=self.materials.copy(),lights=self.overrides.copy())
        self.passes = {}
        self.values['channel'].set('Beauty')
        self.layer.set('')
        self.layer.config(values=[])
        self.frame = None
        self.redraw()
        self.status.set('Rendering…')
        self.begin = time.perf_counter()
        def work():
            try:
                engine.render(self.source,opts,lambda *event:self.events.put(event),preview,self.session)
            except Exception as exc:
                self.events.put(('error',str(exc)))
        self.job = Thread(target=work,daemon=True)
        self.job.start()
        self.root.after(80,self.poll)

    def poll(self):
        try:
            tag,data = self.events.get_nowait()
        except Empty:
            self.root.after(80,self.poll)
            return
        if tag=='proxy': self.proxy = data
        if tag=='catalog': self.catalog(data)
        if tag=='frame':
            count,rgb = data
            self.passes = {'Beauty':rgb}
            self.channel.config(values=['Beauty'])
            self.status.set(f'{count} spp   /   {rgb.shape[1]} × {rgb.shape[0]}')
            self.refresh()
        if tag in ('done','error'):
            self.job = None
            if tag=='error':
                self.status.set('Render failed')
                messagebox.showerror('Ray Studio',data)
            else:
                self.passes = data
                self.channel.config(values=list(data))
                names = [k for k in data if k.startswith('light') or k in ('environment','remainder')]
                self.layer.config(values=names)
                self.layer.set(names[0] if names else '')
                self.show_gain()
                if 'albedo' in data and not names:
                    self.status.set('Beauty + surface guides')
                if names:
                    self.status.set(f"Single-pass · {len(names)} groups")
                self.refresh()
                self.status.set(f'{self.status.get()}   /   {time.perf_counter()-self.begin:.2f} s')
            return
        self.root.after(80,self.poll)

    def show_gain(self):
        self.values['layer_gain'].set(self.gains.get(self.layer.get(),'1 1 1'))

    def apply_gain(self):
        key = self.layer.get()
        if key not in self.passes: return
        value = self.values['layer_gain'].get()
        rgb = np.array(value.split(),np.float32)
        if rgb.shape!=(3,) or not np.isfinite(rgb).all() or min(rgb)<0:
            raise ValueError('Expected three nonnegative gains')
        self.gains[key] = value
        self.refresh()

    def mixed(self):
        if 'Light' not in self.passes:
            result = self.passes['Beauty']
            for key,gain in self.gains.items():
                if key in self.passes and (key.startswith('light') or key in ('environment','remainder')):
                    result = result + (np.array(gain.split(),np.float32)-1)*self.passes[key]
            return result
        gain = np.array(self.values['gain'].get().split(),np.float32)
        if gain.shape!=(3,) or not np.isfinite(gain).all() or min(gain)<0:
            raise ValueError('Expected three nonnegative gains')
        return self.passes['Beauty'] + (gain-1)*self.passes['Light']

    def refresh(self):
        if not self.passes: return
        key = self.channel.get()
        if key not in self.passes: return
        rgb = self.mixed() if key=='Beauty' else self.passes[key]
        self.frame = engine.display(rgb*.5+.5 if key=='normal' else rgb,self.values['ev'].get())
        self.redraw()

    def redraw(self,event=None):
        self.view.delete('all')
        w,h = self.view.winfo_width(),self.view.winfo_height()
        if self.frame and min(w,h)>1:
            display = self.frame.copy()
            display.thumbnail((w,h),Image.Resampling.LANCZOS)
            self.bitmap = ImageTk.PhotoImage(display)
            self.view.create_image(w//2,h//2,image=self.bitmap)
        else:
            self.view.create_text(w//2,h//2,text='Render preview',fill='#8192a6')

    def png(self):
        if not self.passes: return
        path = filedialog.asksaveasfilename(defaultextension='.png',filetypes=[('PNG','*.png')])
        if path and Path(path).suffix.lower()=='.png':
            self.refresh()
            self.frame.save(path)

    def exr(self):
        if not self.passes: return
        path = filedialog.asksaveasfilename(defaultextension='.exr',filetypes=[('EXR','*.exr')])
        if path and Path(path).suffix.lower()=='.exr':
            engine.exr(path,dict(self.passes,Beauty=self.mixed()))


if __name__=='__main__':
    window = tk.Tk()
    window.report_callback_exception = lambda kind,error,tb:messagebox.showerror('Ray Studio',str(error))
    app = Studio(window)
    if len(sys.argv)==2: app.load(Path(sys.argv[1]))
    window.mainloop()
