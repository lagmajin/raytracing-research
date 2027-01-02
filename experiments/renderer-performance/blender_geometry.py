"""Classroom geometry workload with optional authored textures and proxy lighting."""
from contextlib import ExitStack
import argparse
import sys
from pathlib import Path
import math
sys.path.insert(0,str(Path(__file__).resolve().parent))
from blender_surface import surface, coating, source, albedo
import numpy as np
import bpy
from mathutils import Vector, Matrix, Euler

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--film-size',type=int,nargs=2,help='Override native Studio film gate with square-pixel width height')
parser.add_argument('--studio-detail',action='append',default=[],metavar='MATERIAL',
                    help='preserve 2048 square texture detail for a named Studio material')
guiding=parser.add_mutually_exclusive_group()
guiding.add_argument('--studio-emission-guides',dest='studio_emission_guides',
                     action='store_const',const='fixed',help='Guide diffuse continuations toward textured emitters')
guiding.add_argument('--studio-local-emission-guides',dest='studio_emission_guides',
                     action='store_const',const='local',help='Weight emission proposals by projected cone size')
guiding.add_argument('--studio-receiver-guides',dest='studio_emission_guides',
                     action='store_const',const='receiver',help='Export receiver-aware proposals for WF_RECEIVER_GUIDE builds')
guiding.add_argument('--studio-power-guides',dest='studio_emission_guides',
                     action='store_const',const='power',help='Select diffuse guide clusters by precomputed emitted power')
guiding.add_argument('--studio-contribution-guides',dest='studio_emission_guides',
                     action='store_const',const='contribution',help='Guide by emitted radiance, visibility history and diffuse response')
parser.add_argument('--studio-hair',action='store_true',help='include evaluated hair in --studio')
parser.add_argument('--studio-transmission',action='store_true',help='pack image transmission for RT_STUDIO_TRANSMISSION shaders')
parser.add_argument('--studio-texture-filter',choices=('point','box'),default='box',
                    help='filter Studio surface maps on integer reductions (default: linear box)')
parser.add_argument('--studio-glass-normal',action='store_true',help='pack tangent normal XY with roughness for RT_STUDIO_NORMAL')
parser.add_argument('--studio-glass-map',action='store_true',help='also bake roughness for native Studio glass')
parser.add_argument('--studio-glass',action='store_true',help='approximate camera-visible Light Path glass with smooth transmission')
parser.add_argument('--studio',action='store_true',help='Wavefront light, lens and material sidecar')
parser.add_argument('--studio-beckmann',action='store_true',help='sample supported textured Beckmann closures and share UV-scale bump atlases')
parser.add_argument('--studio-glossy-bump',action='store_true',help='bake mesh-specific bump maps on textured glossy closures')
parser.add_argument('--studio-ggx-mix-bump',action='store_true',help='Bake shared Bump on GGX mixes and retain float mix weights')
parser.add_argument('--studio-local-panel',action='store_true',help='Guide direct samples toward nearby rectangular lights')
parser.add_argument('--studio-pack-attributes',action='store_true',help='Pack Studio material attributes before atlas deduplication')
parser.add_argument('--studio-fine-mix-normals',action='store_true',help='Center small packed Mix normals on byte 128 (requires 16x gloss)')
parser.add_argument('--studio-boost-gloss-16x',action='store_true',help='Use 16x rare glossy proposals capped at 25%%')
parser.add_argument('--studio-boost-gloss-8x',action='store_true',help='Use 8x rare glossy proposals capped at 25%%')
parser.add_argument('--studio-boost-gloss',action='store_true',help='Use a higher sampling probability for rare Beckmann lobes, reweight both branches')
parser.add_argument('--studio-stratify-gloss',action='store_true',help='Stratify low probability packed Beckmann mixes')
parser.add_argument('--studio-constant-tiles',action='store_true',help='Store uniform layered material parameters in the Studio descriptor')
parser.add_argument('--studio-share-maps',action='store_true',help='reuse identical generated texture paths')
parser.add_argument('--studio-filter-displaced-color',action='store_true',help='prefilter displaced layered albedo with its height')
parser.add_argument('--studio-film-filter',action='store_true',help='import supported Cycles Gaussian pixel filter')
parser.add_argument('--studio-layered-detail',action='store_true',help='experimental painted Beckmann normals and filtered UV graphs')
parser.add_argument('--studio-layered-color',action='store_true',help='flatten painted UV graphs for glossy and diffuse/glossy surfaces')
parser.add_argument('--studio-tangent-bump',action='store_true',help='bake glossy height gradients in Blender corner frames')
parser.add_argument('--studio-displacement-bump',action='store_true',help='bake linear UV image displacement as detail normals on weighted diffuse materials')
parser.add_argument('--studio-portal-mask',action='store_true',help='use rectified sky importance weights with --studio-window-guide')
parser.add_argument('--studio-window-guide',action='store_true',help='guide diffuse continuations towards a planar sky opening')
parser.add_argument('--studio-sample-clamp',action=argparse.BooleanOptionalAction,help='import Cycles contribution limits')
parser.add_argument('--studio-analytic-lights',action='store_true',
                    help='include SUN, constant Emission/Blackbody and shadow flags in Studio WFL')
parser.add_argument('--studio-emissive-surfaces',action='store_true',
                    help='experimental hit-only emission and directional sky surfaces')
parser.add_argument('--base-color-fallback',action='store_true',
                    help='retain directly supported Principled albedo when other inputs are unsupported')
parser.add_argument('--cycles-nodes',action='store_true',help='gradient noise, LUTs and anisotropic GGX')
parser.add_argument('--point-fixtures',action='store_true',help='export Classroom point lights and shade metadata')
parser.add_argument('--fixture-mesh',action='store_true',help='Classroom render-level luminous shades and camera-hidden light proxies')
parser.add_argument('--openings',action='store_true',help='restrict sky to the Classroom portals and sample them')
parser.add_argument('--gpu-nodes',action='store_true',help='emit procedural graph sidecar for Vulkan')
parser.add_argument('--pane',action='store_true',help='add a thin glass pane at the Classroom window')
parser.add_argument('--nodes',action='store_true',help='convert supported Blender 4 surface nodes')
parser.add_argument('--cycles-room',action='store_true',help='Classroom sky probe and legacy shaders')
parser.add_argument('--classroom',action='store_true',help='Classroom UV maps and proxy emitters')
parser.add_argument('--warm-room',action='store_true',help='warm daylight transport and contrast-preserving wood maps')
parser.add_argument('--photographic',action='store_true',help='Classroom sun, aperture and coated wood')
parser.add_argument('--classroom-fixtures',action='store_true',
                    help='Classroom with render-level shades, original point lights, openings and Cycles nodes')
args=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
if args.classroom_fixtures:
    if args.studio:
        parser.error('Classroom and Studio require different scene formats')
    args.cycles_room=args.cycles_nodes=args.openings=args.point_fixtures=True
emission_guides=None
if args.studio_emission_guides:
    if not args.studio:
        parser.error('emission guiding requires --studio')
    from studio_emission import EmissionGuides
    emission_guides=EmissionGuides(local=args.studio_emission_guides=='local',
                                   contribution=args.studio_emission_guides=='contribution',
                                   power=args.studio_emission_guides=='power',
                                   receiver=args.studio_emission_guides=='receiver')
if args.studio_detail and not args.studio:
    parser.error('--studio-detail requires --studio')
if args.studio_portal_mask and not (args.studio and args.studio_window_guide):
    parser.error('--studio-portal-mask requires --studio and --studio-window-guide')
if args.studio_window_guide and (not args.studio_emissive_surfaces or args.studio_emission_guides):
    parser.error('window guide requires emissive surfaces without other emission guides')
if args.studio_sample_clamp is not None and not args.studio:
    parser.error('--studio-sample-clamp requires --studio')
if args.studio_analytic_lights and not args.studio:
    parser.error('--studio-analytic-lights requires --studio')
if args.studio_emissive_surfaces and not args.studio:
    parser.error('--studio-emissive-surfaces requires --studio')
if args.studio_hair and not args.studio:
    parser.error('--studio-hair requires --studio')
if args.studio_transmission and not args.studio:
    parser.error('--studio-transmission requires --studio')
if args.studio_glass_normal:
    args.studio_glass_map=True
if args.studio_glass_map:
    args.studio_glass=True
if args.studio_glass and not args.studio:
    parser.error('--studio-glass requires --studio')
if args.studio:
    from blender_studio import studio_lights, studio_map, camera_glass, glass_map, linear_rgb
    args.nodes=True
if args.base_color_fallback:
    args.nodes=True
if args.cycles_nodes:
    args.gpu_nodes=True
if args.point_fixtures:
    args.fixture_mesh=True
if args.fixture_mesh and not (args.cycles_nodes and args.cycles_room):
    parser.error('--fixture-mesh requires --cycles-nodes --cycles-room')
if args.openings and not (args.cycles_nodes and args.cycles_room):
    parser.error('--openings requires --cycles-nodes --cycles-room')
if args.pane and not (args.cycles_room and args.gpu_nodes):
    parser.error('--pane requires --cycles-room --gpu-nodes')
if args.gpu_nodes:
    from blender_detail import record, detail
    if args.cycles_nodes:
        from blender_lut import record, openings, rough_image
    args.nodes=True
if args.cycles_room:
    args.nodes=args.warm_room=True
if args.warm_room:
    args.photographic=True
if args.photographic:
    args.classroom=True
bpy.ops.wm.open_mainfile(filepath=str(args.scene.resolve()),load_ui=False,use_scripts=False)
s=bpy.context.scene
uv_colors={}
if args.studio_window_guide:
    from blender_uv_color import uv_color, uv_layers
    for mat in list(bpy.data.materials):
        node=uv_color(mat)
        if node:
            uv_colors[mat.as_pointer()]=uv_layers(mat,node)
if args.fixture_mesh:
    # Interactive depsgraph evaluation uses viewport subdivision. Match the
    # authored render setting for the linked lamp shade, not unrelated meshes.
    for obj in bpy.data.objects:
        if any(slot.name=='ceillingLamp_light' for slot in obj.material_slots):
            for mod in obj.modifiers:
                if mod.type=='SUBSURF' and mod.show_render:
                    mod.levels=mod.render_levels
    bpy.context.view_layer.update()
if args.cycles_room:
    from blender_sky import portal_map
    sky_path=args.output.with_suffix('.sky.pfm')
    sky_path.parent.mkdir(parents=True,exist_ok=True)
    portal_map(bpy.data.materials['dayLight_portal'],sky_path)
cam=s.camera
eye=cam.matrix_world.translation
rot=cam.matrix_world.to_quaternion()
target=eye+rot@Vector((0,0,-1))
up=rot@Vector((0,1,0))
if cam.data.type!='PERSP' or cam.data.shift_x or cam.data.shift_y:
    raise ValueError('requires centered perspective camera')


def xyz(v):
    return ' '.join(format(f,'.9g') for f in v)


args.output.parent.mkdir(parents=True,exist_ok=True)
emitters={}
probes={}
if args.studio_emissive_surfaces:
    from blender_studio import surface_emitters
    emitters=surface_emitters(bpy.data.materials,args.output,probes if args.studio_window_guide else None)
def texture(m):
    if not m.node_tree:
        return None
    targets=('blackBoard','drawing','woodFloor','woodPlanks','worldMap','schoolDesk_wood',
             'teacherDesk_wood','cork','varnishedWoodDoor','leatherChair_leather')
    if not m.name.startswith(targets):
        return None
    return next((n.image for n in m.node_tree.nodes if n.type=='TEX_IMAGE' and n.image
                 and n.image.name not in ('checker','base_paintedPlasterWall.jpg')),None)


def write_map(image,path,grain,curve=None,detail_args=None):
    w,h=image.size
    data=np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(data)
    stride=max(1,math.ceil(max(w,h)/(512 if args.base_color_fallback else 2048)))
    rgb=data.reshape(h,w,4)[::stride,::stride,:3].clip(0,1)
    if args.studio:
        rgb=linear_rgb(image,rgb)
    if curve:
        from blender_studio import apply_rgb_curve
        raw=rgb
        rgb=apply_rgb_curve(curve,rgb)
        if detail_args:
            from blender_studio import bake_detail
            rgb=bake_detail(rgb,raw,*detail_args)
    if grain:
        # Increase variation in linear reflectance without tinting neutral grain.
        mean=rgb.mean((0,1),dtype=np.float64).astype(np.float32)
        rgb=np.clip(mean+1.55*(rgb-mean),0,1)
    with path.open('wb') as f:
        f.write(f'PF\n{rgb.shape[1]} {rgb.shape[0]}\n-1.0\n'.encode())
        rgb.astype('<f4').tofile(f)


with ExitStack() as stack:
    out=stack.enter_context(args.output.open('w',encoding='utf8',newline='\n'))
    if args.gpu_nodes:
        graph=stack.enter_context(args.output.with_suffix('.nodes').open('w',encoding='utf8'))
        print('room_nodes_2' if args.cycles_nodes else 'room_nodes_1',file=graph)
        if args.cycles_nodes:
            openings(graph,s,args.openings)
            if args.fixture_mesh:
                print('camera_hidden testLight',file=graph)
            if args.point_fixtures:
                print('lamp_shade glow',file=graph)
                count=0
                for inst in bpy.context.evaluated_depsgraph_get().object_instances:
                    obj=inst.object
                    if obj.type!='LIGHT' or obj.data.type!='POINT':
                        continue
                    light=obj.data
                    power=light.energy/(4*math.pi)
                    smooth=0.
                    if obj.name=='Point.001':
                        tag='testLight'
                        nodes=light.node_tree.nodes
                        fall=next(n for n in nodes if n.type=='LIGHT_FALLOFF')
                        bb=next(n for n in nodes if n.type=='BLACKBODY')
                        if abs(bb.inputs['Temperature'].default_value-5000)>1:
                            raise ValueError('expected 5000 K lamp')
                        power*=fall.inputs['Strength'].default_value
                        smooth=fall.inputs['Smooth'].default_value
                        color=Vector((1.21,.96,.76))
                    elif obj.name=='coridor_ceilingLight':
                        tag='hall'
                        color=Vector(light.color)
                    else:
                        continue
                    print('point_radial',tag,xyz(inst.matrix_world.translation),
                          light.shadow_soft_size,smooth,xyz(power*color),file=graph)
                    count+=1
                if count!=7:
                    raise ValueError('expected six classroom points and one hall point')
    if args.classroom or args.nodes:
        objpath=args.output.with_suffix('.obj')
        geometry=stack.enter_context(objpath.open('w',encoding='utf8',newline='\n'))
        maps={}
        mappings={}
        offset=0
        normal_offset=0
    from blender_view import film_gate
    width,height,fov=film_gate(s,args.film_size or (None if args.studio else (1920,1080)))
    print('size',width,height,file=out)
    print('camera',xyz(eye),xyz(target),xyz(up),fov,file=out)
    print('material fallback diffuse .5 .5 .5',file=out)
    if args.photographic:
        dof=cam.data.dof
        if dof.use_dof:
            focus=(dof.focus_object.matrix_world.translation-eye).dot(target-eye) if dof.focus_object else dof.focus_distance
            radius=cam.data.lens/(2000*dof.aperture_fstop*s.unit_settings.scale_length)
            if focus<=0 or dof.aperture_ratio!=1 or dof.aperture_rotation!=0:
                raise ValueError('expected axial focus and unrotated aperture')
            print('aperture',radius,'\nfocus',focus,'\naperture-blades',dof.aperture_blades,file=out)
        if (s.view_settings.view_transform,s.view_settings.look,s.view_settings.exposure,s.view_settings.gamma)!=('Standard','None',0,1):
            raise ValueError('expected Classroom Standard view')
        # Finite equal-solid-angle square approximating the solar disc. Use
        # the Blender -Z direction and emission node strength, in scene units.
        sun=next(o for o in s.objects if o.type=='LIGHT' and o.data.type=='SUN' and not o.hide_render)
        ray=sun.matrix_world.to_quaternion()@Vector((0,0,-1))
        strength=next(n for n in sun.data.node_tree.nodes if n.type=='EMISSION').inputs['Strength'].default_value
        omega=2*math.pi*(1-math.cos(sun.data.angle/2))
        distance=1500.
        side=distance*math.sqrt(omega)
        u=ray.orthogonal().normalized()*side
        v=ray.cross(u)
        center=Vector((0,0,1.5))-distance*ray
        if args.cycles_room:
            print('envmap',sky_path.name,.56,file=out)
            # Linear RGB approximation of the authored 5800K blackbody.
            tint=Vector((1.09,.98,.90))
            gain=1.0
        else:
            print('env 5.4 4.65 3.9' if args.warm_room else 'env 3.7 3.8 4.1',file=out)
            tint=Vector((1,.92,.82))
            gain=.09
        print('material sun light',xyz(tint*(gain*strength/omega)),file=out)
        print('quad sun',xyz(center-(u+v)*.5),xyz(u),xyz(v),file=out)
        if args.cycles_room:
            # Replace the small omnidirectional source in the hall by a
            # downward patch with matching on-axis radiant intensity.
            hall=s.objects['coridor_ceilingLight']
            side=.18
            corner=hall.matrix_world.translation+Vector((-side/2,side/2,0))
            power=hall.data.energy/(4*math.pi*side*side)
            print('material hall light',xyz(Vector(hall.data.color)*power),file=out)
            print('quad hall',xyz(corner),side,0,0,0,-side,0,file=out)
    lamp='215 194 166' if args.classroom else '155 147 132'
    print('material testLight light','237 201 161' if args.cycles_room else '265 227 183' if args.photographic else lamp,file=out)
    if args.classroom:
        shade=args.output.with_suffix('.mtlx')
        glow='6,5.4,4.8'
        if args.fixture_mesh:
            # Linear RGB approximation of the authored blackbody. The visible
            # shade and camera-hidden area proxy are separate objects.
            node=bpy.data.materials['ceillingLamp_light'].node_tree.nodes['Emission']
            temperature=node.inputs['Color'].links[0].from_node.inputs['Temperature'].default_value
            if abs(temperature-5000)>1:
                raise ValueError('expected Classroom 5000 K lamp shade')
            glow=','.join(str(x*node.inputs['Strength'].default_value) for x in (1.21,.96,.76))
        shade.write_text('<materialx version="1.38"><constant name="shade" type="color3">'
                         f'<input name="value" type="color3" value="{glow}"/></constant></materialx>')
        print('material glow materialx',shade.name,'shade',file=out)
        print('material daylight light 6.5 6.5 7.2',file=out)
        print('material chalklight light 4.5 4.2 3.6',file=out)
    if args.studio:
        from blender_view import background
        for tag,shader,image in emitters.values():
            print('material',tag,'materialx',shader.name,'radiance',file=out)
            if image:
                print('albedo-map',tag,image.name,file=out)
        print('env',*background(s),file=out)
        studio_lights(s,cam,bpy.context.evaluated_depsgraph_get(),args.output.with_suffix('.wfl'),
                      analytic=args.studio_analytic_lights,clamp=args.studio_sample_clamp,
                      auto_clamp=args.studio_analytic_lights and args.studio_emissive_surfaces)
    elif args.nodes and not args.classroom:
        # Non-node rectangular area emitters. Blender local -Z is the front.
        for i,inst in enumerate(bpy.context.evaluated_depsgraph_get().object_instances):
            obj=inst.object
            if obj.type!='LIGHT' or obj.hide_render or not inst.show_self:
                continue
            light=obj.data
            if light.type!='AREA' or light.shape not in ('SQUARE','RECTANGLE') or light.use_nodes:
                continue
            transform=inst.matrix_world
            u=transform.to_3x3()@Vector((light.size,0,0))
            v=transform.to_3x3()@Vector((0,-(light.size_y if light.shape=='RECTANGLE' else light.size),0))
            area=u.cross(v).length
            if area<=0 or light.energy<=0:
                continue
            tag='area'+str(i)
            print('material',tag,'light',xyz(Vector(light.color)*(light.energy/(math.pi*area))),file=out)
            print('quad',tag,xyz(transform.translation-(u+v)*.5),xyz(u),xyz(v),file=out)
    colors={}
    converted={}
    aliases=set()
    windows=[]
    count=0
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        obj=inst.object
        if obj.hide_render or not inst.show_self:
            continue
        if obj.type=='MESH':
            mesh=obj.data
        elif args.nodes and obj.type in ('CURVE','SURFACE','FONT'):
            mesh=obj.to_mesh()
            if mesh is None:
                continue
        else:
            continue
        matrix=inst.matrix_world.copy()
        verts=[matrix@v.co for v in mesh.vertices]
        if args.studio:
            normal_ids={}  # Scope deduplication to one transformed instance.
            normal_matrix=matrix.to_3x3().inverted_safe().transposed()
            corner_normals=getattr(mesh,'corner_normals',None)
            custom_normals=mesh.has_custom_normals
        if args.classroom and verts and obj.material_slots:
            name=obj.material_slots[0].name
            if args.pane and name=='dayLight_portal' and obj.name=='windows':
                lo=Vector(min(v[i] for v in verts) for i in range(3))
                hi=Vector(max(v[i] for v in verts) for i in range(3))
                print('material windowPane glass 1 1 1 1.52',file=out)
                print('quad windowPane',(lo.x+hi.x)/2,lo.y,lo.z,0,hi.y-lo.y,0,0,0,hi.z-lo.z,file=out)
                print('windowPane',file=graph)
            if args.photographic and name in ('dayLight_portal','wallClock_Glass'):
                continue
            if name in ('dayLight_portal','blackBoardLight'):
                lo=Vector(min(v[i] for v in verts) for i in range(3))
                hi=Vector(max(v[i] for v in verts) for i in range(3))
                if name=='blackBoardLight':
                    print('quad chalklight',xyz(Vector((lo.x,hi.y,lo.z))),hi.x-lo.x,0,0,0,lo.y-hi.y,0,file=out)
                else:
                    right=lo.x>0
                    print('quad daylight',lo.x,hi.y if right else lo.y,lo.z,
                          0,(lo.y-hi.y if right else hi.y-lo.y),0,0,0,hi.z-lo.z,file=out)
                continue
        if not args.studio and any(slot.name=='ceillingLamp_light' for slot in obj.material_slots) and verts:
            center=sum(verts,Vector())/len(verts)
            side=.19 if args.classroom else .32
            corner=Vector((center.x-side/2,center.y+side/2,min(p.z for p in verts)-.002))
            print('quad testLight',xyz(corner),side,0,0,0,-side,0,file=out)
        slots=[]
        for slot in obj.material_slots:
            m=slot.material
            if not m:
                slots.append('fallback')
                continue
            if emitters and m.original.as_pointer() in emitters:
                tag,shader,image=emitters[m.original.as_pointer()]
                if args.studio_window_guide and image and len(obj.material_slots)==1 and verts:
                    lo=Vector(min(v[i] for v in verts) for i in range(3))
                    hi=Vector(max(v[i] for v in verts) for i in range(3))
                    if mesh.loop_triangles:
                        a0,b0,c0=(verts[k] for k in mesh.loop_triangles[0].vertices)
                        windows.append((lo,hi,probes.get(image),(b0-a0).cross(c0-a0)))
                if not image and not obj.visible_shadow and tag.startswith('emitStudio'):
                    tag='emitNoCast'+tag[len('emitStudio'):]
                    if tag not in aliases:
                        aliases.add(tag)
                        print('material',tag,'materialx',shader.name,'radiance',file=out)
                if image and (not obj.visible_camera or not obj.visible_shadow):
                    prefix=('skyNoCast' if obj.visible_camera else
                            'skyNoView' if obj.visible_shadow else 'skyHidden')
                    tag=prefix+tag[9:]
                    if tag not in aliases:
                        aliases.add(tag)
                        print('material',tag,'materialx',shader.name,'radiance',file=out)
                        print('albedo-map',tag,image.name,file=out)
                slots.append(tag)
                continue
            color=tuple(min(.95,max(.01,v)) for v in m.diffuse_color[:3])
            if not args.studio and m.name=='blackBoard':
                color=(.045,.052,.047)
            if args.nodes and m.node_tree and (not args.cycles_room or m.name in
                    ('frostedGlass','woodFloor','paintedBlind','schoolDesk_metal','schoolDesk_plastic',
                     'whitePaintedWindow','paintedCeiling','varnishedWoodDoor') or
                    any(n.type=='BSDF_PRINCIPLED' for n in m.node_tree.nodes)):
                if args.studio and mesh.uv_layers.active:
                    from blender_studio import weighted_diffuse, image_displacement, bake_detail
                    if (args.studio_layered_color or args.studio_layered_detail) and any(
                            (n.type=='MIX' and n.blend_type=='OVERLAY') or
                            (n.type=='BSDF_GLOSSY' and n.inputs['Color'].is_linked and
                             n.inputs['Color'].links[0].from_node.type=='VALTORGB')
                            for n in m.node_tree.nodes):
                        from blender_studio import layered_color
                        tag='mapStudio'+str(len(converted))
                        path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                        if layered_color(m,path,mesh,len(slots),verts,matrix.to_3x3(),args.studio_beckmann,
                                         2048 if m.name in args.studio_detail else 512,
                                         args.studio_texture_filter=='box',args.studio_layered_detail,
                                         args.studio_filter_displaced_color,
                                         args.studio_ggx_mix_bump):
                            converted[('layer',tag)]=tag
                            print('layered',m.name,tag)
                            params='1 1 1'
                            if args.studio_constant_tiles:
                                from blender_studio import constant_tiles
                                params=constant_tiles(path,args.studio_ggx_mix_bump)
                            print('material',tag,'diffuse',params,file=out)
                            print('albedo-map',tag,path.name,file=out)
                            slots.append(tag)
                            continue
                    weighted=weighted_diffuse(m,mesh)
                    if weighted:
                        image,weight,overlay=weighted
                        height=image_displacement(m,image) if args.studio_displacement_bump else None
                        key=('weighted',m.as_pointer(),(mesh.as_pointer(),len(slots),tuple(matrix.to_scale())) if height else None)
                        if key not in converted:
                            tag=('mapStudio' if height else 'mapWeighted')+str(len(converted))
                            converted[key]=tag
                            path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                            w,h=image.size
                            raw=np.empty(w*h*4,dtype=np.float32)
                            image.pixels.foreach_get(raw)
                            raw=linear_rgb(image,raw.reshape(h,w,4)[:,:,:3].clip(0,1))
                            data=weight*((1-overlay)*raw+overlay*np.maximum(0,2*raw-1))
                            if height:
                                data=bake_detail(data,raw,mesh,len(slots),verts,Matrix.Identity(3),None,height)
                            with path.open('wb') as fp:
                                fp.write(f'PF\n{data.shape[1]} {data.shape[0]}\n-1.0\n'.encode())
                                data.astype('<f4').tofile(fp)
                            print('material',tag,'diffuse 1 1 1',file=out)
                            print('albedo-map',tag,path.name,file=out)
                        slots.append(converted[key])
                        continue
                    if m.original.as_pointer() in uv_colors:
                        data,raw,params=uv_colors[m.original.as_pointer()]
                        key=('uv_color',m.as_pointer(),(mesh.as_pointer(),len(slots),
                             tuple(matrix.to_scale())) if params else None)
                        if key not in converted:
                            tag=('mapStudio' if params else 'mapUV')+str(len(converted))
                            converted[key]=tag
                            path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                            if params:
                                from blender_studio import bake_detail
                                data=bake_detail(data,raw,mesh,len(slots),verts,Matrix.Identity(3),None,params)
                            with path.open('wb') as fp:
                                fp.write(f'PF\n{data.shape[1]} {data.shape[0]}\n-1.0\n'.encode())
                                data.astype('<f4').tofile(fp)
                            print('material',tag,'diffuse 1 1 1',file=out)
                            print('albedo-map',tag,path.name,file=out)
                        slots.append(converted[key])
                        continue
                    from blender_studio import diffuse_curve
                    mapped=diffuse_curve(m,(inst.random_id & 0xffffffff)/4294967296.)
                    if mapped:
                        curve,image,uv_transform,paint,height=mapped
                        detail_args=None
                        if paint or height:
                            detail_args=(mesh,len(slots),verts,uv_transform,paint,height)
                        key=('curve',curve.as_pointer(),mesh.as_pointer() if detail_args else None,
                             len(slots) if detail_args else None,tuple(matrix.to_scale()) if height else None)
                        if key not in converted:
                            tag=('mapStudio' if height else 'mapCurve')+str(len(converted))
                            converted[key]=tag
                            path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                            write_map(image,path,False,curve,detail_args)
                            print('material',tag,'diffuse 1 1 1',file=out)
                            print('albedo-map',tag,path.name,file=out)
                            mappings[tag]=[uv_transform]
                        slots.append(converted[key])
                        continue
                key=(m.as_pointer(),bool(mesh.uv_layers.active))
                glossy_geometry=None
                if args.studio and (args.studio_beckmann or args.studio_glossy_bump or args.studio_tangent_bump) and key[1] and any(n.type=='BSDF_GLOSSY' and n.inputs['Normal'].is_linked for n in m.node_tree.nodes):
                    from blender_studio import glossy_uv_scale
                    if args.studio_tangent_bump:
                        glossy_geometry=(mesh,len(slots),verts,Matrix.Identity(3),matrix.to_3x3())
                        key+=(mesh.as_pointer(),len(slots),tuple(matrix.to_scale()),matrix.to_3x3().determinant()<0)
                    elif args.studio_glossy_bump:
                        glossy_geometry=(mesh,len(slots),verts,Matrix.Identity(3))
                        key+=(mesh.as_pointer(),len(slots),tuple(matrix.to_scale()))
                    else:
                        glossy_geometry=glossy_uv_scale(mesh,len(slots),verts)
                        key+=(glossy_geometry,)
                if key not in converted:
                    glass=camera_glass(m) if args.studio_glass else None
                    if args.studio_glass_normal and key[1] and not glass:
                        from blender_studio import dielectric_map
                        tag='mapGlass'+str(len(converted))
                        path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                        finish=dielectric_map(m,path)
                        if finish:
                            converted[key]=tag
                            print('material',tag,finish,file=out)
                            print('albedo-map',tag,path.name,file=out)
                            slots.append(tag)
                            continue
                    if glass and args.studio_glass_map and key[1]:
                        tag='mapGlass'+str(len(converted))
                        path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                        if glass_map(m,path,args.studio_glass_normal):
                            converted[key]=tag
                            print('material',tag,glass[0],file=out)
                            print('albedo-map',tag,path.name,file=out)
                            slots.append(tag)
                            continue
                    if args.studio and key[1] and not glass:
                        tag='mapStudio'+str(len(converted))
                        path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                        if studio_map(m,path,2048 if m.name in args.studio_detail else 512,
                                      emission_guides,tag,args.studio_transmission,
                                      box=args.studio_texture_filter=='box',
                                      geometry=glossy_geometry,beckmann=args.studio_beckmann):
                            converted[key]=tag
                            print('material',tag,'diffuse 1 1 1',file=out)
                            print('albedo-map',tag,path.name,file=out)
                            slots.append(tag)
                            continue
                    entry=glass or surface(m)
                    if not entry and args.base_color_fallback:
                        output=next((n for n in m.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                                     and n.is_active_output and n.target in ('ALL','CYCLES')),None)
                        shader=source(output.inputs['Surface']) if output else None
                        if shader and shader.type=='BSDF_PRINCIPLED':
                            try:
                                tint,image=albedo(shader.inputs['Base Color'])
                                entry=(coating('diffuse',tint),image)
                            except (ValueError,KeyError,TypeError):
                                pass
                    rough_uv=args.cycles_nodes and rough_image(m) is not None
                    if args.gpu_nodes and not entry and (detail(m) or rough_uv):
                        output=next(n for n in m.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output)
                        root=output.inputs['Surface'].links[0].from_node
                        if root.type=='BSDF_PRINCIPLED':
                            base=root.inputs['Base Color']
                            from blender_surface import albedo
                            try:
                                pigment,base_image=albedo(base)
                            except ValueError:
                                pigment,base_image=(1,1,1),None
                            entry=(coating('ggx' if root.inputs['Metallic'].default_value>=.5 else 'varnish',
                                           pigment,max(.125,root.inputs['Roughness'].default_value**2)),base_image)
                    if args.cycles_room:
                        if m.name=='schoolDesk_metal':
                            entry=('ggx .25 .24 .23 .125',None)
                            if args.gpu_nodes and mesh.uv_layers.active:
                                bare=next((n.image for n in m.node_tree.nodes if n.type=='TEX_IMAGE'
                                           and n.image and n.image.name.startswith('base_bareMetal')),None)
                                if bare:
                                    entry=('ggx .34 .34 .33 .125',bare)
                        elif m.name=='schoolDesk_plastic':
                            base=next(n for n in m.node_tree.nodes if n.type=='RGB').outputs[0].default_value
                            entry=(coating('varnish',[v*.35 for v in base[:3]],.30),None)
                        elif m.name=='woodFloor' and entry:
                            # Calibrated diffuse gain for the room varnish model.
                            entry=('varnish .16 .13 .10 .20' if args.gpu_nodes else 'varnish .18 .147 .115 .20',entry[1])
                        elif m.name=='whitePaintedWindow':
                            entry=('diffuse .72 .66 .59',None)
                        elif m.name=='paintedCeiling':
                            entry=('diffuse .57 .49 .39' if args.gpu_nodes else 'diffuse .49 .44 .37',None)
                        elif m.name=='varnishedWoodDoor':
                            entry=('varnish .51 .45 .38 .15',None)
                    converted[key]=None
                    if entry and (entry[1] is None or mesh.uv_layers.active):
                        finish,image=entry
                        if rough_uv and not mesh.uv_layers.active:
                            raise ValueError('missing UVs for roughness map '+m.name)
                        tag=('map' if image or rough_uv else 'node')+'n'+str(len(converted))
                        print('material',tag,finish,file=out)
                        if image:
                            path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                            write_map(image,path,False)
                            print('albedo-map',tag,path.name,file=out)
                        if args.gpu_nodes and not finish.startswith('glass'):
                            record(graph,m,tag)
                        converted[key]=tag
                        print('converted',m.name,finish)
                if converted[key]:
                    slots.append(converted[key])
                    continue
            if args.photographic and m.name in ('schoolDesk_plastic','schoolDesk_metal'):
                # Approximate the authored diffuse/glossy mix and noise tint.
                if m.name not in maps:
                    tag='coat'+str(len(maps))
                    maps[m.name]=tag
                    value='.26 .17 .105 .25' if m.name=='schoolDesk_plastic' else '.12 .105 .095 .19'
                    print('material',tag,'varnish',value,file=out)
                slots.append(maps[m.name])
                continue
            if args.classroom and m.name=='ceillingLamp_light':
                slots.append('glow')
                continue
            image=texture(m) if args.classroom and mesh.uv_layers.active else None
            if image:
                if m.name not in maps:
                    tag='map'+str(len(maps))
                    maps[m.name]=tag
                    path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                    write_map(image,path,args.warm_room and 'wood' in m.name.lower())
                    wood='wood' in m.name.lower()
                    finish='varnish .64 .55 .46 .28'
                    if args.photographic:
                        finish='varnish .42 .32 .24 .19' if 'Desk' in m.name else 'varnish .42 .36 .30 .25'
                    if args.warm_room:
                        finish='varnish .32 .28 .24 .18'
                    if args.gpu_nodes and args.cycles_room and m.name=='teacherDesk_wood':
                        finish='varnish .12 .09 .063 .19'
                    if args.photographic and m.name=='schoolDesk_wood':
                        # Source desks use a diffuse closure. Approximate the
                        # random blend by choosing one authored mapping per instance.
                        finish='diffuse .36 .27 .20' if args.warm_room else 'diffuse .29 .26 .23'
                        mappings[tag]=[]
                        for node in m.node_tree.nodes:
                            if node.type=='MAPPING' and node.vector_type=='TEXTURE':
                                loc,rot,scale=(socket.default_value for socket in node.inputs[1:4])
                                mappings[tag].append(Matrix.LocRotScale(Vector(loc),Euler(rot),Vector(scale)).inverted())
                    if args.gpu_nodes and wood:
                        record(graph,m,tag)
                    print('material',tag,finish if wood else 'diffuse 1 1 1',file=out)
                    print('albedo-map',tag,path.name,file=out)
                slots.append(maps[m.name])
                continue
            no_cast=args.studio and not obj.visible_shadow
            color_key=(color,no_cast)
            if color_key not in colors:
                colors[color_key]=('matteNoCast' if no_cast else 'm')+str(len(colors))
                print('material',colors[color_key],'diffuse',xyz(color),file=out)
            slots.append(colors[color_key])
        pattern=int(inst.random_id)
        for tri in mesh.loop_triangles:
            a,b,c=(verts[i] for i in tri.vertices)
            u,v=b-a,c-a
            if u.cross(v).length<1e-10:
                continue
            name=slots[tri.material_index] if tri.material_index<len(slots) else 'fallback'
            mapped=name.startswith('map')
            smooth=args.studio and (tri.use_smooth or custom_normals)
            if (args.classroom or args.nodes) and (mapped or smooth):
                print('usemtl',name,file=geometry)
                track=emission_guides and name in emission_guides.maps
                if smooth: normal_refs=[]
                if track: corners=[]
                for pt,index in zip((a,b,c),tri.loops):
                    uv=mesh.uv_layers.active.data[index].uv if mapped else Vector((0,0))
                    if smooth:
                        vindex=mesh.loops[index].vertex_index
                        normal=corner_normals[index].vector if corner_normals else mesh.vertices[vindex].normal
                        ns=normal_matrix@normal
                        if ns.length_squared<1e-20:
                            ns=u.cross(v)
                        # Keep split normals distinct even at a shared position.
                        key_normal=tuple(ns.normalized())
                        if key_normal not in normal_ids:
                            normal_offset+=1
                            normal_ids[key_normal]=normal_offset
                            print('vn',xyz(key_normal),file=geometry)
                        normal_refs.append(normal_ids[key_normal])
                    if mappings.get(name):
                        options=mappings[name]
                        uv=options[pattern%len(options)]@Vector((uv.x,uv.y,0))
                    print('v',xyz(pt),file=geometry)
                    print('vt',uv.x,1-uv.y,file=geometry)
                    if track: corners.append(uv)
                if track: emission_guides.triangle(name,(a,b,c),corners)
                if smooth:
                    print('f',*(f'{offset+i}/{offset+i}/{idx}' for i,idx in enumerate(normal_refs,1)),file=geometry)
                else:
                    print('f',*(f'{j}/{j}' for j in range(offset+1,offset+4)),file=geometry)
                offset+=3
            else:
                print('triangle',name,xyz(a),xyz(u),xyz(v),file=out)
            count+=1
        if obj.type!='MESH':
            obj.to_mesh_clear()
    if (args.classroom or args.nodes) and offset:
        geometry.close()
        print('obj fallback',objpath.name,file=out)
        print('mapped triangles',offset//3,maps)
    if args.studio_hair:
        from studio_hair import export_hair
        export_hair(bpy.context.evaluated_depsgraph_get(),eye,args.output,out)
print('triangles',count,'colors',len(colors))

if emission_guides: emission_guides.pack(args.output.with_suffix('.wfl'))

if args.studio_window_guide:
    from blender_studio import pack_window
    print('window guide active',pack_window(args.output.with_suffix('.wfl'),windows,s.cycles.diffuse_bounces,
        flat_lamps=not s.cycles.use_light_tree,masked=args.studio_portal_mask,local_panel=args.studio_local_panel))

if args.studio and args.studio_film_filter and args.studio_analytic_lights and s.cycles.pixel_filter_type=='GAUSSIAN':
    from blender_studio import pack_gaussian_filter
    print('Gaussian filter active',pack_gaussian_filter(args.output.with_suffix('.wfl'),s.cycles.filter_width))

if args.studio and args.studio_pack_attributes:
    from blender_studio import pack_studio_tiles
    print('Packed attributes',pack_studio_tiles(args.output,args.studio_stratify_gloss,16 if args.studio_boost_gloss_16x else 8 if args.studio_boost_gloss_8x else args.studio_boost_gloss,args.studio_fine_mix_normals))

if args.studio and args.studio_share_maps:
    from blender_studio import share_identical_maps
    print('Shared maps',share_identical_maps(args.output))
