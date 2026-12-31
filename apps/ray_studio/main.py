"""Ray Studio, a scene-independent desktop renderer."""
from pathlib import Path
import json
import os
from queue import Queue, Empty
import sys
from threading import Event, Thread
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
        self.cancel = Event()
        self.pending = None
        self.live_render = False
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
        if sys.platform=='win32':
            check(f,'Native compute + display','compute')
            check(f,'GPU viewport (NVIDIA CUDA)','direct')
            check(f,'Native swapchain (DXGI / Vulkan)','native')
            check(f,'Async double buffer (experimental)','ring',os.environ.get('RAY_STUDIO_RING')=='1')
        check(f,'Progressive accumulation','progressive')
        check(f,'Albedo + normal AOVs','guides')
        note(f,'Drag to orbit · Right drag to pan · Wheel to dolly. Release to trace a small preview.')
        buttons(f,('Reset view',self.home),('Stop',self.stop))
        note(f,'OBJ / glTF / GLB setup')
        for k,v in [('width',960),('height',540),('azimuth',20),('elevation',15),('fov',42),('key',16)]:
            entry(f,k.title(),k,str(v))
        f = page('Paths')
        entry(f,'Profile','profile','production',engine.PROFILES)
        entry(f,'Hair BLAS (Production)','fiber_blas','auto',('auto','single','spatial','density','rotate','directions','oriented2','oriented','oriented8','oriented16','oriented32','oriented64','guided','adaptive'))
        entry(f,'Vulkan job scheduling','gpu_schedule','independent',('independent','serialized'))
        entry(f,'Wavefront queue','wave_queue','original',('original','packed','direct','shadow'))
        entry(f,'Vulkan material','material_kernel','original',('original','wrap','link','depth','wrap-link','wrap-depth'))
        entry(f,'Fiber shadows','fiber_shadow','auto',('auto','default','stable','pixel','shared-dsm','bundle','bundle-stable','obb','obb-lite','bracket','bracket-wide'))
        note(f,'Offline Production WFL beauty. Auto BLAS uses calibration or defaults to DXR split and Vulkan single. Auto shadows use stable on DXR and default on Vulkan. Maps and cutoffs can change visibility.')
        entry(f,'GPU memory','gpu_memory','auto',('auto','original','local','pool','pack','release','all','lean','hot','ray-hot','virtual'))
        note(f,'Auto uses all on DXR and lean on Vulkan for standard offline Production. With WFL, Auto uses DXR pack or Vulkan ray-hot. Hot requires standard Vulkan beauty.')
        entry(f,'Custom route','route','base',engine.ROUTES)
        note(f,'Production preserves the original renderer. Preview samples long shadows and diffuse paths. Interactive samples shadows only. Balanced selects conservatively by GPU and scene type.')
        note(f,'Reference disables the extra Studio indirect filter. It retains the material model and adaptive resolve.')
        note(f,'Custom selects one experiment. Offline studies pause the GPU session. CPU and AOV capture keep their original paths.')
        note(f,'Pilot routes use simplified Studio materials. Compare pilot-nrc and pilot-pt only against pilot-base.')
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
        self.timer = self.presenter = None
        self.presentation = self.active_api = None
        self.bind_camera(self.view)
        self.create_surface()
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.defaults = self.settings()

    def create_surface(self):
        # A Win32 child window cannot safely switch WSI implementations.
        self.surface = tk.Frame(self.view,borderwidth=0,highlightthickness=0)
        self.surface.bind('<Expose>',self.redraw)
        self.bind_camera(self.surface)

    def bind_camera(self,widget):
        widget.bind('<MouseWheel>',self.wheel)
        for b in (1,3):
            widget.bind(f'<ButtonPress-{b}>',self.start)
            widget.bind(f'<B{b}-Motion>',lambda e,pan=b==3:self.move(e,pan))
            widget.bind(f'<ButtonRelease-{b}>',lambda e:self.schedule())

    def reset(self):
        self.proxy = None
        self.orbit = [0,0,1,0,0]
        self.materials, self.overrides = {}, {}
        self.gains = {}

    def close(self):
        if not self.job:
            self.session.close()
            if self.presenter:
                self.presenter.close()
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
        self.live_render = False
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

    def stop(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.pending = None
        if self.job:
            self.cancel.set()
            self.status.set('Stopping after this batch…')

    def home(self):
        self.orbit = [0,0,1,0,0]
        self.schedule()

    def start(self,e):
        self.anchor = (e.x,e.y)

    def move(self,e,pan):
        if self.job: self.cancel.set()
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
            self.surface.place_forget()
            w,h = self.view.winfo_width(),self.view.winfo_height()
            self.bitmap = ImageTk.PhotoImage(viewport.project(self.proxy,self.orbit,w,h))
            self.view.delete('all')
            self.view.create_image(w//2,h//2,image=self.bitmap)

    def wheel(self,e):
        self.orbit[2] = min(100,max(.01,self.orbit[2]*(.88 if e.delta>0 else 1/.88)))
        self.show_proxy()
        self.schedule()

    def schedule(self):
        if self.timer: self.root.after_cancel(self.timer)
        if self.job:
            self.cancel.set()
            self.pending = None
        # Preserve a full-resolution progressive session during camera moves.
        self.timer = self.root.after(150,lambda:self.render(not self.live_render))

    def render(self,preview=False):
        if self.timer: self.root.after_cancel(self.timer)
        self.timer = None
        if not self.source: return
        if self.job:
            self.cancel.set()
            self.pending = preview
            return
        self.cancel.clear()
        opts = self.settings()
        if engine.needs_offline(opts,self.source):
            opts.update(resident=False,compute=False)
        self.live_render = (not preview and opts['backend']!='cpu' and opts['resident']
                            and opts['progressive'] and not (opts['mix'] or opts['single'] or opts['guides']))
        opts.update(has_proxy=self.proxy is not None and self.source.suffix.lower()=='.rt',size=[opts['width'],opts['height']],orbit=self.orbit.copy(),
                    materials=self.materials.copy(),lights=self.overrides.copy())
        self.passes = {}
        self.values['channel'].set('Beauty')
        self.layer.set('')
        self.layer.config(values=[])
        direct = opts.get('direct') and opts['resident'] and opts['backend']!='cpu'
        use_compute = (sys.platform=='win32' and opts.get('compute') and opts['backend']!='cpu'
                       and (preview or not (opts['single'] or opts['guides'] or opts['mix'])))
        if use_compute:
            opts.update(resident=True,direct=True,native=True,ring=False)
            direct = True
        self.active_api = ('compute-'+opts['backend'] if use_compute else
                           opts['backend'] if opts.get('native') else 'gl')
        # Keep the last complete view visible until its replacement arrives.
        # Remapping the GL child also triggers redundant Expose redraws.
        if not (direct and self.presentation==self.active_api and self.surface.winfo_ismapped()):
            self.frame = None
            self.redraw()
        if use_compute:
            self.frame = None
            if self.presentation!=self.active_api:
                if self.presenter:
                    self.presenter.close()
                    self.presenter = None
                self.session.close()
                self.surface.destroy()
                self.create_surface()
                self.presentation = self.active_api
            if not self.surface.winfo_manager():
                self.surface.place(x=0,y=0,relwidth=1,relheight=1)
                self.surface.update_idletasks()
            opts['display'] = (self.surface.winfo_id(),self.surface.winfo_width(),
                               self.surface.winfo_height(),opts['ev'])
        elif self.session.compute is not None:
            self.session.close()
        self.status.set('Rendering…')
        self.begin = time.perf_counter()
        self.poll_ms = 1 if direct else 12
        self.first_frame = True
        def publish(tag,data):
            if self.cancel.is_set() and tag in ('frame','done'):
                raise engine.Cancelled()
            self.events.put((tag,data))

        def work():
            try:
                engine.render(self.source,opts,publish,preview,self.session)
            except engine.Cancelled:
                self.events.put(('cancelled',None))
            except Exception as exc:
                self.events.put(('error',str(exc)))
        self.job = Thread(target=work,daemon=True)
        self.job.start()
        self.root.after(self.poll_ms,self.poll)

    def poll(self):
        try:
            tag,data = self.events.get_nowait()
        except Empty:
            self.root.after(self.poll_ms,self.poll)
            return
        if tag=='proxy': self.proxy = data
        if tag=='catalog': self.catalog(data)
        if self.cancel.is_set() and tag in ('done','cancelled','error'):
            self.job = None
            self.status.set('Stopped')
            pending,self.pending = self.pending,None
            if pending is not None: self.render(pending)
            return
        if tag=='frame' and not self.cancel.is_set():
            count,rgb = data
            self.passes = {'Beauty':rgb}
            if self.first_frame:
                self.channel.config(values=['Beauty'])
                self.first_frame = False
            self.status.set(f'{count} spp   /   {rgb.shape[1]} × {rgb.shape[0]}')
            if rgb is self.session.compute:
                self.frame = rgb
            else:
                self.refresh()
        if tag in ('done','error'):
            self.job = None
            if tag=='error':
                if self.active_api.startswith('compute-'):
                    self.frame = None
                    self.passes = {}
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
                if self.frame is None or self.frame is not data.get('Beauty'):
                    self.refresh()
                elif self.frame is self.session.compute and self.frame.size!=(self.surface.winfo_id(),
                        self.surface.winfo_width(),self.surface.winfo_height()):
                    self.redraw()
                self.status.set(f'{self.status.get()}   /   {time.perf_counter()-self.begin:.2f} s')
            return
        # Drain an already queued completion without another Tk timer.
        if not self.events.empty():
            self.root.after_idle(self.poll)
        else:
            self.root.after(self.poll_ms,self.poll)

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
        if rgb is self.session.compute or hasattr(rgb,'__cuda_array_interface__'):
            self.frame = rgb
        else:
            blend=self.source if key=='Beauty' and self.source and self.source.suffix.lower()=='.blend' else None
            self.frame = engine.display(rgb*.5+.5 if key=='normal' else rgb,self.values['ev'].get(),blend)
        self.redraw()

    def redraw(self,event=None):
        # Expose during placement precedes the first frame. Do not unmap
        # the child HWND while a worker is about to create its swapchain.
        if event is not None and self.frame is None and (self.presentation or '').startswith('compute-'):
            return
        self.view.delete('all')
        w,h = self.view.winfo_width(),self.view.winfo_height()
        if self.frame is not None and self.frame is self.session.compute:
            if not self.job and min(w,h)>1 and self.surface.winfo_ismapped():
                self.surface.update_idletasks()
                self.frame.show(self.surface.winfo_id(),self.surface.winfo_width(),
                                self.surface.winfo_height(),self.values['ev'].get())
            return
        if hasattr(self.frame,'__cuda_array_interface__') and min(w,h)>1:
            try:
                if self.presentation!=self.active_api:
                    if self.presenter:
                        self.presenter.close()
                        self.presenter = None
                    self.surface.destroy()
                    self.create_surface()
                    self.presentation = self.active_api
                if not self.surface.winfo_manager():
                    self.surface.place(x=0,y=0,relwidth=1,relheight=1)
                    self.surface.update_idletasks()
                if self.presenter is None:
                    if self.presentation=='gl':
                        if __package__:
                            from .presenter import Presenter
                        else:
                            from presenter import Presenter
                        self.presenter = Presenter(self.surface.winfo_id())
                    else:
                        if __package__:
                            from .native_presenter import NativePresenter
                        else:
                            from native_presenter import NativePresenter
                        self.presenter = NativePresenter(self.surface.winfo_id(),self.presentation)
                if self.presentation!='gl' and (w,h)!=(self.surface.winfo_width(),self.surface.winfo_height()):
                    self.surface.update_idletasks()
                    w,h = self.surface.winfo_width(),self.surface.winfo_height()
                self.presenter.show(self.frame,self.values['ev'].get(),w,h)
                return
            except Exception as exc:
                self.values['direct'].set(False)
                self.status.set(f'CPU display fallback · {exc}')
                self.frame = engine.display(self.frame.get(),self.values['ev'].get())
        self.surface.place_forget()
        if self.frame is not None and min(w,h)>1:
            display = self.frame.copy()
            display.thumbnail((w,h),Image.Resampling.LANCZOS)
            self.bitmap = ImageTk.PhotoImage(display)
            self.view.create_image(w//2,h//2,image=self.bitmap)
        else:
            self.view.create_text(w//2,h//2,text='Render preview',fill='#8192a6')

    def png(self):
        if not self.passes or (self.job and self.session.compute): return
        path = filedialog.asksaveasfilename(defaultextension='.png',filetypes=[('PNG','*.png')])
        if path and Path(path).suffix.lower()=='.png':
            self.refresh()
            if self.frame is self.session.compute or hasattr(self.frame,'__cuda_array_interface__'):
                engine.display(self.frame.get(),self.values['ev'].get()).save(path)
            else:
                self.frame.save(path)

    def exr(self):
        if not self.passes or (self.job and self.session.compute): return
        path = filedialog.asksaveasfilename(defaultextension='.exr',filetypes=[('EXR','*.exr')])
        if path and Path(path).suffix.lower()=='.exr':
            layers = dict(self.passes,Beauty=self.mixed())
            engine.exr(path,{k:v.get() if v is self.session.compute or hasattr(v,'__cuda_array_interface__') else v
                             for k,v in layers.items()})


if __name__=='__main__':
    window = tk.Tk()
    window.report_callback_exception = lambda kind,error,tb:messagebox.showerror('Ray Studio',str(error))
    app = Studio(window)
    if len(sys.argv)==2: app.load(Path(sys.argv[1]))
    window.mainloop()
