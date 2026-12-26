"""CPU/DXR direct-light and shadow-link integration tests.

The one-pixel fixture keeps camera visibility separate from shadow visibility:
the receiver is at the origin, the lamp is off-axis, and one or two blockers
lie on the receiver-to-lamp segment while missing the primary camera ray.
"""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


HEADER='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .1
material matte diffuse .8 .8 .8
material lamp light 10 10 10
material dark diffuse .5 .5 .5
'''
RECEIVER='quad matte -2 -2 0 4 0 0 0 4 0\n'
LAMP='quad lamp 1.8 .2 2 .4 0 0 0 -.4 0\n'
OCCLUDER='quad dark .6 -.4 1 .8 0 0 0 .8 0\n'
SECOND='quad dark .9 -.4 1.25 .8 0 0 0 .8 0\n'
# Same material as receiver: links must use object identity, not material ID.
OTHER='sphere matte 20 0 0 .2\n'


def make_scene(*,names=True,blockers=0,rule=''):
    text=HEADER
    text+=('object receiver\n' if names else '')+RECEIVER
    text+=('object key\n' if names else '')+LAMP
    text+=('object other\n' if names else '')+OTHER
    if blockers:
        text+=('object blocker\n' if names else '')+OCCLUDER
    if blockers>1:
        text+=('object blocker2\n' if names else '')+SECOND
    return text+rule


def read_pixel(path):
    header=path.read_bytes().split(b'\n',3)
    if len(header)!=4 or header[0]!=b'PF' or header[1]!=b'1 1':
        raise AssertionError('expected 1x1 RGB PFM')
    endian='<' if float(header[2])<0 else '>'
    return struct.unpack(endian+'3f',header[3])


def render(exe,folder,name,scene,dxr,*,expect_ok=True,spp=8192,extra=()):
    source=folder/(name+'.rt'); output=folder/(name+'.pfm')
    source.write_text(scene,encoding='utf-8')
    flags=['--camera-iid']
    if dxr: flags+=['--no-stats']
    cmd=[str(exe),str(source),str(output),str(spp),'3421','2',*flags,*extra]
    p=subprocess.run(cmd,capture_output=True,text=True)
    if expect_ok:
        if p.returncode:
            raise AssertionError(f'{name}: {p.stderr}')
        return read_pixel(output),output.read_bytes()
    if p.returncode==0:
        raise AssertionError(f'{name}: invalid scene accepted')
    return p.stderr


def near(a,b,rtol=.035,atol=.00015):
    return all(abs(x-y)<=atol+rtol*abs(y) for x,y in zip(a,b))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('renderer',type=Path)
    parser.add_argument('--dxr',action='store_true')
    parser.add_argument('--light-mix',type=Path,help='optional CPU Light Mix renderer')
    parser.add_argument('--compose',type=Path,help='Light Mix compositor script')
    args=parser.parse_args()
    exe=args.renderer.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        legacy,legacy_bytes=render(exe,d,'legacy',make_scene(names=False),args.dxr)
        named,named_bytes=render(exe,d,'named',make_scene(),args.dxr)
        assert legacy_bytes==named_bytes,('unlinked naming changed legacy result',legacy,named)
        assert min(named)>.005,('light fixture is unexpectedly dark',named)

        include,_=render(exe,d,'included',make_scene(rule='light-link key include receiver\n'),args.dxr)
        irrelevant,_=render(exe,d,'exclude-other',make_scene(rule='light-link key exclude other\n'),args.dxr)
        excluded,_=render(exe,d,'excluded',make_scene(rule='light-link key exclude receiver\n'),args.dxr)
        allow_other,_=render(exe,d,'only-other',make_scene(rule='light-link key include other\n'),args.dxr)
        include_both,_=render(exe,d,'include-both',make_scene(rule='light-link key include receiver\nlight-link key include other\n'),args.dxr)
        conflicting,_=render(exe,d,'include-then-exclude',make_scene(rule='light-link key include receiver\nlight-link key exclude receiver\n'),args.dxr)
        assert near(include,named) and near(irrelevant,named),(named,include,irrelevant)
        # An unnamed primitive before the first object must be backfilled
        # without stealing the receiver's subsequent group name.
        late=HEADER+'sphere matte 30 0 0 1\n'+make_scene()[len(HEADER):]+'light-link key include receiver\n'
        late_image,_=render(exe,d,'late-object',late,args.dxr)
        assert near(late_image,include),(late_image,include)
        assert near(include_both,named),include_both
        assert max(abs(x) for x in excluded)<1e-7,excluded
        assert max(abs(x) for x in allow_other)<1e-7,allow_other
        assert max(abs(x) for x in conflicting)<1e-7,conflicting

        # Sets can be declared after the rule and after their member objects.
        # Their result must match explicit object rules on both backends.
        set_rule='light-link key include @receivers\nobject-set receivers receiver other\n'
        set_include,_=render(exe,d,'set-include',make_scene(rule=set_rule),args.dxr)
        set_exclude,_=render(exe,d,'set-exclude',make_scene(rule=set_rule+'light-link key exclude receiver\n'),args.dxr)
        assert near(set_include,include_both),(set_include,include_both)
        assert max(abs(x) for x in set_exclude)<1e-7,set_exclude
        # A set defined in an included file can also contain an object whose
        # geometry appears later in the parent file.
        (d/'sets.rt').write_text('object-set receivers receiver other\n',encoding='utf-8')
        set_included=HEADER+'include sets.rt\n'+make_scene()[len(HEADER):]+'light-link key include @receivers\n'
        include_file,_=render(exe,d,'set-in-include',set_included,args.dxr)
        assert near(include_file,include_both),(include_file,include_both)

        blocked,_=render(exe,d,'blocked',make_scene(blockers=1),args.dxr)
        no_shadow,_=render(exe,d,'shadow-excluded',make_scene(blockers=1,rule='shadow-link key exclude blocker\n'),args.dxr)
        keep_shadow,_=render(exe,d,'shadow-irrelevant',make_scene(blockers=1,rule='shadow-link key exclude other\n'),args.dxr)
        whitelist,_=render(exe,d,'shadow-include',make_scene(blockers=1,rule='shadow-link key include blocker\n'),args.dxr)
        assert max(abs(x) for x in blocked)<1e-7,blocked
        assert near(no_shadow,named),('excluded occluder still blocks light',named,no_shadow)
        assert max(abs(x) for x in keep_shadow)<1e-7,keep_shadow
        assert max(abs(x) for x in whitelist)<1e-7,whitelist

        seen=make_scene(blockers=1).replace('camera 0 0 4 0 0 0 0 1 0 .1','camera 1 0 4 1 0 0 0 1 0 .1')
        seen_baseline,_=render(exe,d,'visible-blocker',seen,args.dxr)
        seen_linked,_=render(exe,d,'visible-blocker-no-shadow',seen+'shadow-link key exclude blocker\n',args.dxr)
        assert min(seen_baseline)>.005 and near(seen_linked,seen_baseline),(seen_baseline,seen_linked)

        # Linking a light away from a receiver must not hide it from the camera.
        visible_light=make_scene().replace('camera 0 0 4 0 0 0 0 1 0 .1','camera 2 0 4 2 0 2 0 1 0 .1')
        visible_light=visible_light.replace(LAMP,'quad lamp 1.8 -.2 2 .4 0 0 0 .4 0\n')
        lamp_view,_=render(exe,d,'lamp-view',visible_light+'light-link key exclude receiver\n',args.dxr,spp=32)
        assert min(lamp_view)>9.9,lamp_view

        # The initial feature is direct-light linking; ideal mirror paths
        # remain visible even if the mirror object is excluded from NEE.
        mirror='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material mirror mirror .9 .9 .9
material lamp light 10 10 10
object receiver
quad mirror -.9238795325 -1 .3826834324 1.847759065 0 -.7653668648 0 2 0
object key
quad lamp 1.8 .2 2 .4 0 0 0 -.4 0
'''
        mirror_base,_=render(exe,d,'mirror-base',mirror,args.dxr,spp=128)
        mirror_linked,_=render(exe,d,'mirror-linked',mirror+'light-link key exclude receiver\n',args.dxr,spp=128)
        assert min(mirror_base)>5 and near(mirror_linked,mirror_base),('mirror path lost',mirror_base,mirror_linked)

        two,_=render(exe,d,'two-blockers',make_scene(blockers=2,rule='shadow-link key exclude blocker\n'),args.dxr)
        both,_=render(exe,d,'no-blockers',make_scene(blockers=2,rule='shadow-link key exclude blocker\nshadow-link key exclude blocker2\n'),args.dxr)
        assert max(abs(x) for x in two)<1e-7,('excluding one object disabled other shadows',two)
        assert near(both,named),('both excluded objects should be transparent to shadow rays',both,named)
        set_shadows=('shadow-link key include @obstacles\n'
                     'shadow-link key exclude @obstacles\n'
                     'object-set obstacles blocker blocker2\n')
        both_set,_=render(exe,d,'set-shadow-excluded',make_scene(blockers=2,rule=set_shadows),args.dxr)
        assert near(both_set,both),(both_set,both)

        # A shared 2x1 map supplies transparent and opaque texels. Small UV
        # scales keep each surface firmly inside its selected texel, including
        # jittered camera hits and uniformly sampled light points.
        (d/'alpha-two.pfm').write_bytes(b'Pf\n2 1\n-1.0\n'+struct.pack('<2f',0,1))
        alpha_header=HEADER+'material rear diffuse .5 .5 .5\n'
        alpha_header+=('opacity-map alpha-two.pfm\n'
                       'uv-transform matte .001 .001 .75 .5\n'
                       'uv-transform lamp .001 .001 .75 .5\n'
                       'uv-transform dark .001 .001 .25 .5\n'
                       'uv-transform rear .001 .001 .75 .5\n')
        alpha_geometry=('object receiver\n'+RECEIVER+'object key\n'+LAMP+
                        'object blocker\n'+OCCLUDER+
                        'object blocker2\n'+SECOND.replace('quad dark','quad rear'))
        alpha_base=alpha_header+alpha_geometry+'light-link key include receiver\n'
        alpha_blocked,_=render(exe,d,'alpha-behind',alpha_base,args.dxr)
        assert max(abs(x) for x in alpha_blocked)<1e-7,alpha_blocked
        # Ignoring an already-transparent front candidate cannot hide the
        # opaque candidate behind it. Ignoring the rear reveals the lamp.
        alpha_skip_front,_=render(exe,d,'alpha-skip-front',alpha_base+'shadow-link key exclude blocker\n',args.dxr)
        assert max(abs(x) for x in alpha_skip_front)<1e-7,alpha_skip_front
        alpha_revealed_scene=alpha_base+'shadow-link key exclude blocker2\n'
        alpha_revealed,_=render(exe,d,'alpha-revealed',alpha_revealed_scene,args.dxr)
        assert min(alpha_revealed)>.005,alpha_revealed
        # Excluding an opaque front surface must continue to the opaque rear.
        alpha_two_opaque=alpha_base.replace('uv-transform dark .001 .001 .25 .5','uv-transform dark .001 .001 .75 .5')
        alpha_skip_opaque,_=render(exe,d,'alpha-skip-opaque',alpha_two_opaque+'shadow-link key exclude blocker\n',args.dxr)
        assert max(abs(x) for x in alpha_skip_opaque)<1e-7,alpha_skip_opaque
        alpha_emitter_transparent=alpha_revealed_scene.replace('uv-transform lamp .001 .001 .75 .5','uv-transform lamp .001 .001 .25 .5')
        alpha_unlit,_=render(exe,d,'alpha-emitter-transparent',alpha_emitter_transparent,args.dxr)
        assert max(abs(x) for x in alpha_unlit)<1e-7,alpha_unlit
        alpha_receiver_transparent=alpha_revealed_scene.replace('uv-transform matte .001 .001 .75 .5','uv-transform matte .001 .001 .25 .5')
        alpha_no_receiver,_=render(exe,d,'alpha-receiver-transparent',alpha_receiver_transparent,args.dxr)
        assert max(abs(x) for x in alpha_no_receiver)<1e-7,alpha_no_receiver

        # Two lights and a blocker of only the red one: links are per light,
        # not a global material/geometry visibility switch.
        two_lights='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .1
material matte diffuse .8 .8 .8
material red light 10 0 0
material green light 0 10 0
material dark diffuse .5 .5 .5
object receiver
quad matte -2 -2 0 4 0 0 0 4 0
object red_key
quad red 1.8 .2 2 .4 0 0 0 -.4 0
object green_key
quad green -2.2 .2 2 .4 0 0 0 -.4 0
object blocker
quad dark .6 -.4 1 .8 0 0 0 .8 0
'''
        green_only,_=render(exe,d,'per-light-green',two_lights+'shadow-link green_key exclude blocker\n',args.dxr)
        both_colors,_=render(exe,d,'per-light-both',two_lights+'shadow-link red_key exclude blocker\n',args.dxr)
        red_only,_=render(exe,d,'per-light-red',two_lights+'shadow-link red_key exclude blocker\nlight-link green_key exclude receiver\n',args.dxr)
        assert abs(green_only[0])<1e-7 and green_only[1]>.005,green_only
        assert both_colors[0]>.005 and both_colors[1]>.005,both_colors
        assert red_only[0]>.005 and abs(red_only[1])<1e-7,red_only

        # Light and receiver sets can both be forward referenced. Individual
        # exclusions override the rules expanded from the light set.
        both_sets=('light-link @lamps include @receivers\n'
                   'shadow-link @lamps exclude @blockers\n'
                   'light-link green_key exclude receiver\n'
                   'object-set lamps red_key green_key\n'
                   'object-set receivers receiver\n'
                   'object-set blockers blocker\n')
        set_red_only,_=render(exe,d,'light-and-receiver-sets',two_lights+both_sets,args.dxr)
        assert near(set_red_only,red_only),(set_red_only,red_only)
        expanded_sets=('light-link red_key include receiver\n'
                       'light-link green_key include receiver\n'
                       'shadow-link red_key exclude blocker\n'
                       'shadow-link green_key exclude blocker\n'
                       'light-link green_key exclude receiver\n')
        expanded_red,_=render(exe,d,'explicit-both-sets',two_lights+expanded_sets,args.dxr)
        assert near(set_red_only,expanded_red),(set_red_only,expanded_red)
        # Forward-referenced nested sets are shared by lights, receivers and
        # blockers. Overlapping branches must be deduplicated.
        nested_sets=('light-link @all_lamps include @all_receivers\n'
                     'shadow-link @all_lamps exclude @all_blockers\n'
                     'light-link green_key exclude receiver\n'
                     'object-set all_lamps @left_lamp @right_lamp\n'
                     'object-set left_lamp @red_leaf\n'
                     'object-set right_lamp green_key\n'
                     'object-set red_leaf red_key\n'
                     'object-set all_receivers @receiver_leaf receiver\n'
                     'object-set receiver_leaf receiver\n'
                     'object-set all_blockers @blocker_leaf\n'
                     'object-set blocker_leaf blocker\n')
        nested_red,_=render(exe,d,'nested-light-and-object-sets',two_lights+nested_sets,args.dxr)
        assert near(nested_red,expanded_red),(nested_red,expanded_red)
        (d/'nested-sets.rt').write_text('object-set right_lamp green_key\nobject-set red_leaf red_key\n',encoding='utf-8')
        nested_include=nested_sets.replace('object-set right_lamp green_key\nobject-set red_leaf red_key\n','include nested-sets.rt\n')
        nested_across_include,_=render(exe,d,'nested-sets-include',two_lights+nested_include,args.dxr)
        assert near(nested_across_include,expanded_red),(nested_across_include,expanded_red)
        # Prefix selectors are resolved after all geometry and included files.
        # Different case is deliberately a non-light to detect accidental
        # case-insensitive matching on the light side.
        prefix_scene=two_lights.replace('object red_key','object key_red').replace('object green_key','object key_green')
        prefix_scene+='object Key_unlit\nsphere matte 30 0 0 .2\n'
        (d/'prefix-sets.rt').write_text('object-set-prefix lamp_leaves key_\nobject-set-prefix receiver_leaves receiv\nobject-set-prefix shadow_leaves block\n',encoding='utf-8')
        prefix_rules=('light-link @prefix_lamps include @prefix_receivers\n'
                      'shadow-link @prefix_lamps exclude @prefix_blockers\n'
                      'light-link key_green exclude receiver\n'
                      'object-set prefix_lamps @lamp_leaves\n'
                      'object-set prefix_receivers @receiver_leaves\n'
                      'object-set prefix_blockers @shadow_leaves\n'
                      'include prefix-sets.rt\n')
        prefix_red,_=render(exe,d,'prefix-light-and-object-sets',prefix_scene+prefix_rules,args.dxr)
        assert near(prefix_red,expanded_red),(prefix_red,expanded_red)
        for case,rule in (
            ('prefix-no-match','object-set-prefix missing absent_\n'),
            ('prefix-case-sensitive','object-set-prefix missing Receiver\n'),
            ('prefix-non-light','object-set-prefix mixed receiv\nlight-link @mixed include receiver\n'),
            ('prefix-duplicate','object-set-prefix selected receiv\nobject-set selected receiver\n'),
        ):
            render(exe,d,case,two_lights+rule,args.dxr,expect_ok=False,spp=1)
        def chain(depth):
            return ''.join(f'object-set level{i} '+(f'@level{i+1}' if i+1<depth else 'receiver')+'\n' for i in range(depth))
        depth64,_=render(exe,d,'nested-depth-64',make_scene(rule=chain(64)+'light-link key include @level0\n'),args.dxr)
        assert near(depth64,include),(depth64,include)
        render(exe,d,'nested-depth-65',make_scene(rule=chain(65)+'light-link key include @level0\n'),args.dxr,expect_ok=False,spp=1)
        for case,rule in (
            ('unknown-light-set','light-link @missing include receiver\n'),
            ('non-light-set-member','object-set lamps red_key receiver\nlight-link @lamps include receiver\n'),
            ('ambiguous-light-set','object @lamps\nquad red 4 0 2 .4 0 0 0 -.4 0\nobject-set lamps red_key green_key\nlight-link @lamps include receiver\n'),
            ('cycle-set','object-set first @second\nobject-set second @first\nlight-link red_key include @first\n'),
            ('missing-nested','object-set first @missing\nlight-link red_key include @first\n'),
            ('ambiguous-nested','object @leaf\nsphere matte 30 0 0 1\nobject-set leaf receiver\nobject-set first @leaf\nlight-link red_key include @first\n'),
            ('nested-non-light','object-set first @leaf\nobject-set leaf receiver\nlight-link @first include receiver\n'),
        ):
            render(exe,d,case,two_lights+rule,args.dxr,expect_ok=False,spp=1)

        # Only explicitly linked groups consume bits; assign 32 dark groups
        # first so the luminous source exercises the upper uint32 mask half.
        many=HEADER+'material zero light 0 0 0\nobject receiver\n'+RECEIVER
        for i in range(32):
            many+=f'object dark{i}\nquad zero {20+i} .2 2 .4 0 0 0 -.4 0\n'
            many+=f'light-link dark{i} include receiver\n'
        many+='object key\n'+LAMP+'light-link key include receiver\n'
        high_enabled,_=render(exe,d,'high-bit-enabled',many,args.dxr)
        high_disabled,_=render(exe,d,'high-bit-disabled',many+'light-link key exclude receiver\n',args.dxr)
        assert min(high_enabled)>.002 and max(abs(x) for x in high_disabled)<1e-7,(high_enabled,high_disabled)

        render(exe,d,'bad-light',make_scene(rule='light-link missing exclude receiver\n'),args.dxr,expect_ok=False,spp=1)
        render(exe,d,'bad-object',make_scene(rule='shadow-link key exclude missing\n'),args.dxr,expect_ok=False,spp=1)
        render(exe,d,'bad-mode',make_scene(rule='light-link key maybe receiver\n'),args.dxr,expect_ok=False,spp=1)
        for name,rule in (
            ('missing-set','light-link key include @missing\n'),
            ('unknown-member','object-set selected receiver missing\nlight-link key include @selected\n'),
            ('empty-set','object-set selected\nlight-link key include @selected\n'),
            ('duplicate-set','object-set selected receiver\nobject-set selected other\nlight-link key include @selected\n'),
            ('duplicate-member','object-set selected receiver receiver\nlight-link key include @selected\n'),
            ('ambiguous-set','object @selected\nsphere matte 30 0 0 1\nobject-set selected receiver\nlight-link key include @selected\n'),
        ):
            render(exe,d,name,make_scene(rule=rule),args.dxr,expect_ok=False,spp=1)

        if args.light_mix:
            if not args.compose:
                raise AssertionError('--light-mix requires --compose')
            mix_renderer=args.light_mix.resolve()
            mix_flags=['--light-mix'] if args.dxr else []
            alpha_mix_source=d/'alpha-mix.rt'; alpha_mix_source.write_text(alpha_revealed_scene,encoding='utf-8')
            alpha_mix_dir=d/'alpha-mix'
            p=subprocess.run([str(mix_renderer),str(alpha_mix_source),str(alpha_mix_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('alpha-linked Light Mix render failed: '+p.stderr)
            alpha_beauty=read_pixel(alpha_mix_dir/'beauty.pfm')
            # The regular and Light Mix renderers use different camera sample
            # sequences here; compare the finite-sample estimates accordingly.
            assert near(alpha_beauty,alpha_revealed,rtol=.015,atol=1e-7),(alpha_beauty,alpha_revealed)
            alpha_composed=d/'alpha-composed.pfm'
            p=subprocess.run([sys.executable,str(args.compose.resolve()),str(alpha_mix_dir),str(alpha_composed)],capture_output=True,text=True)
            if p.returncode: raise AssertionError('alpha-linked Light Mix composition failed: '+p.stderr)
            assert near(read_pixel(alpha_composed),alpha_beauty,rtol=1e-5,atol=1e-7)
            (d/'alpha-albedo.pfm').write_bytes(b'PF\n1 1\n-1.0\n'+struct.pack('<3f',.5,.25,.75))
            alpha_texture_source=d/'alpha-texture.rt'
            alpha_texture_source.write_text(alpha_revealed_scene+'albedo-map matte alpha-albedo.pfm\n',encoding='utf-8')
            alpha_texture_dir=d/'alpha-texture-mix'
            p=subprocess.run([str(mix_renderer),str(alpha_texture_source),str(alpha_texture_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('textured alpha-linked Light Mix render failed: '+p.stderr)
            alpha_textured=read_pixel(alpha_texture_dir/'light_0000.pfm')
            alpha_layer=read_pixel(alpha_mix_dir/'light_0000.pfm')
            assert near(alpha_textured,tuple(x*y for x,y in zip(alpha_layer,(.5,.25,.75))),rtol=.015,atol=1e-7),(alpha_textured,alpha_layer)
            alpha_unlinked_scene=alpha_revealed_scene.replace('light-link key include receiver\n','').replace('shadow-link key exclude blocker2\n','').replace('object blocker2\n'+SECOND.replace('quad dark','quad rear'),'')
            alpha_unlinked,_=render(exe,d,'alpha-unlinked',alpha_unlinked_scene,args.dxr)
            alpha_unlinked_source=d/'alpha-unlinked-mix.rt'; alpha_unlinked_source.write_text(alpha_unlinked_scene,encoding='utf-8')
            alpha_unlinked_dir=d/'alpha-unlinked-mix'
            p=subprocess.run([str(mix_renderer),str(alpha_unlinked_source),str(alpha_unlinked_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('unlinked alpha Light Mix render failed: '+p.stderr)
            assert near(read_pixel(alpha_unlinked_dir/'beauty.pfm'),alpha_unlinked,rtol=.015,atol=1e-7)
            alpha_dark_source=d/'alpha-dark.rt'; alpha_dark_source.write_text(alpha_emitter_transparent,encoding='utf-8')
            alpha_dark_dir=d/'alpha-dark-mix'
            p=subprocess.run([str(mix_renderer),str(alpha_dark_source),str(alpha_dark_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('transparent-emitter Light Mix render failed: '+p.stderr)
            assert max(abs(x) for x in read_pixel(alpha_dark_dir/'light_0000.pfm'))<1e-7
            mixed_scene=make_scene(blockers=1,rule='shadow-link key exclude blocker\n')
            mixed_scene=mixed_scene.replace('material lamp light 10 10 10','material lamp light 10 0 0')
            source=d/'mix.rt'; source.write_text(mixed_scene,encoding='utf-8')
            mix_dir=d/'mix'
            p=subprocess.run([str(mix_renderer),str(source),str(mix_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('Light Mix render failed: '+p.stderr)
            manifest=json.loads((mix_dir/'manifest.json').read_text(encoding='utf-8'))
            assert len(manifest['lights'])==1,manifest
            beauty=read_pixel(mix_dir/'beauty.pfm')
            compose=d/'mix-composed.pfm'
            p=subprocess.run([sys.executable,str(args.compose.resolve()),str(mix_dir),str(compose)],capture_output=True,text=True)
            if p.returncode: raise AssertionError('Light Mix composition failed: '+p.stderr)
            rebuilt=read_pixel(compose)
            assert near(rebuilt,beauty,rtol=1e-5,atol=1e-7),(beauty,rebuilt)
            set_mix_scene=make_scene(blockers=1,rule='shadow-link key exclude @blockers\nobject-set blockers blocker other\n')
            set_mix_scene=set_mix_scene.replace('material lamp light 10 10 10','material lamp light 10 0 0')
            set_source=d/'set-mix.rt'; set_source.write_text(set_mix_scene,encoding='utf-8')
            set_dir=d/'set-mix'
            p=subprocess.run([str(mix_renderer),str(set_source),str(set_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('object set Light Mix render failed: '+p.stderr)
            assert near(read_pixel(set_dir/'beauty.pfm'),beauty,rtol=1e-5,atol=1e-7)
            assert near(read_pixel(set_dir/'light_0000.pfm'),read_pixel(mix_dir/'light_0000.pfm'),rtol=1e-5,atol=1e-7)
            # Recolour a linked, real-rendered layer using the new relative
            # object tint and compare against the independently read PFM
            # layer and remainder. Run the same case with --stream too.
            tint_config=d/'set-tint.json'
            tint_config.write_text(json.dumps({'objects':{'key':[10,4,2]},
                                               'object_tint':{'key':[.5,.25,2]},
                                               'object_intensity':{'key':2}}),encoding='utf-8')
            basis=read_pixel(set_dir/'light_0000.pfm')
            remainder=read_pixel(set_dir/'remainder.pfm')
            expected_tint=tuple(r+b*c for r,b,c in zip(remainder,basis,(10,2,8)))
            for mode in ((),('--stream',)):
                tinted=d/('set-tint-stream.pfm' if mode else 'set-tint.pfm')
                p=subprocess.run([sys.executable,str(args.compose.resolve()),str(set_dir),str(tinted),
                                  '--config',str(tint_config),*mode],capture_output=True,text=True)
                if p.returncode: raise AssertionError('linked object tint composition failed: '+p.stderr)
                assert near(read_pixel(tinted),expected_tint,rtol=1e-5,atol=1e-7),(read_pixel(tinted),expected_tint)
            assert beauty[0]>.005 and abs(beauty[1])<1e-7 and abs(beauty[2])<1e-7,beauty
            direct=d/'mix-direct.pfm'
            p=subprocess.run([str(exe),str(source),str(direct),'8192','3421','2'],capture_output=True,text=True)
            if p.returncode: raise AssertionError('direct linked render failed: '+p.stderr)
            direct_pixel=read_pixel(direct)
            assert near(beauty,direct_pixel,rtol=.015 if args.dxr else 1e-5,atol=1e-7),(beauty,direct_pixel)
            animation=d/'keyframes.json'
            animation.write_text(json.dumps({'keyframes':[
                {'time':0,'lights':[[10,0,0]]},
                {'time':1,'lights':[[0,0,10]]}]}),encoding='utf-8')
            middle=d/'mix-middle.pfm'
            p=subprocess.run([sys.executable,str(args.compose.resolve()),str(mix_dir),str(middle),
                              '--config',str(animation),'--time','.5'],capture_output=True,text=True)
            if p.returncode: raise AssertionError('Light Mix animation failed: '+p.stderr)
            midpoint=read_pixel(middle)
            assert near(midpoint,(beauty[0]/2,0,beauty[0]/2),rtol=1e-5,atol=1e-7),(beauty,midpoint)

            excluded_scene=mixed_scene+'light-link key exclude receiver\n'
            source2=d/'mix-excluded.rt'; source2.write_text(excluded_scene,encoding='utf-8')
            excluded_dir=d/'mix-excluded'
            p=subprocess.run([str(mix_renderer),str(source2),str(excluded_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('linked Light Mix render failed: '+p.stderr)
            excluded_beauty=read_pixel(excluded_dir/'beauty.pfm')
            excluded_layer=read_pixel(excluded_dir/'light_0000.pfm')
            assert max(abs(x) for x in excluded_beauty)<1e-7,excluded_beauty
            assert max(abs(x) for x in excluded_layer)<1e-7,excluded_layer

            grouped=two_lights+'shadow-link red_key exclude blocker\nlight-link green_key exclude receiver\n'
            grouped_source=d/'grouped.rt'; grouped_source.write_text(grouped,encoding='utf-8')
            grouped_dir=d/'mix-grouped'
            p=subprocess.run([str(mix_renderer),str(grouped_source),str(grouped_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('two-light linked Light Mix render failed: '+p.stderr)
            grouped_meta=json.loads((grouped_dir/'manifest.json').read_text(encoding='utf-8'))
            assert len(grouped_meta['lights'])==2,grouped_meta
            grouped_red=read_pixel(grouped_dir/'light_0000.pfm')
            grouped_green=read_pixel(grouped_dir/'light_0001.pfm')
            grouped_beauty=read_pixel(grouped_dir/'beauty.pfm')
            assert min(grouped_red)>.0001 and max(abs(x) for x in grouped_green)<1e-7,(grouped_red,grouped_green)
            assert grouped_beauty[0]>.005 and abs(grouped_beauty[1])<1e-7,grouped_beauty

            set_grouped_source=d/'grouped-light-sets.rt'
            set_grouped_source.write_text(two_lights+both_sets,encoding='utf-8')
            set_grouped_dir=d/'mix-grouped-light-sets'
            p=subprocess.run([str(mix_renderer),str(set_grouped_source),str(set_grouped_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('light-set Light Mix render failed: '+p.stderr)
            set_red=read_pixel(set_grouped_dir/'light_0000.pfm')
            set_green=read_pixel(set_grouped_dir/'light_0001.pfm')
            assert near(set_red,grouped_red,rtol=.015,atol=1e-7),(set_red,grouped_red)
            assert max(abs(x) for x in set_green)<1e-7,set_green
            prefix_source=d/'grouped-prefix-sets.rt'
            prefix_source.write_text(prefix_scene+prefix_rules,encoding='utf-8')
            prefix_dir=d/'mix-grouped-prefix-sets'
            p=subprocess.run([str(mix_renderer),str(prefix_source),str(prefix_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('prefix-set Light Mix render failed: '+p.stderr)
            prefix_layer=read_pixel(prefix_dir/'light_0000.pfm')
            prefix_green=read_pixel(prefix_dir/'light_0001.pfm')
            assert near(prefix_layer,grouped_red,rtol=.015,atol=1e-7),(prefix_layer,grouped_red)
            assert max(abs(x) for x in prefix_green)<1e-7,prefix_green
            nested_grouped_source=d/'grouped-nested-sets.rt'
            nested_grouped_source.write_text(two_lights+nested_sets,encoding='utf-8')
            nested_grouped_dir=d/'mix-grouped-nested-sets'
            p=subprocess.run([str(mix_renderer),str(nested_grouped_source),str(nested_grouped_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('nested sets Light Mix render failed: '+p.stderr)
            assert near(read_pixel(nested_grouped_dir/'light_0000.pfm'),grouped_red,rtol=.015,atol=1e-7)
            assert max(abs(x) for x in read_pixel(nested_grouped_dir/'light_0001.pfm'))<1e-7

            # Constant RGB texture exercises checker.link.mix and checks
            # independent RGB modulation of the white-light layer.
            (d/'albedo.pfm').write_bytes(b'PF\n1 1\n-1.0\n'+struct.pack('<3f',.5,.25,.75))
            textured_source=d/'textured.rt'
            textured_source.write_text(mixed_scene+'albedo-map matte albedo.pfm\n',encoding='utf-8')
            textured_dir=d/'mix-textured'
            p=subprocess.run([str(mix_renderer),str(textured_source),str(textured_dir),'8192','3421','2',*mix_flags],capture_output=True,text=True)
            if p.returncode: raise AssertionError('textured linked Light Mix render failed: '+p.stderr)
            textured_layer=read_pixel(textured_dir/'light_0000.pfm')
            base_layer=read_pixel(mix_dir/'light_0000.pfm')
            expected=tuple(x*y for x,y in zip(base_layer,(.5,.25,.75)))
            assert near(textured_layer,expected,rtol=.015,atol=1e-7),(textured_layer,expected)
            textured_direct=d/'textured-direct.pfm'
            p=subprocess.run([str(exe),str(textured_source),str(textured_direct),'8192','3421','2'],capture_output=True,text=True)
            if p.returncode: raise AssertionError('textured direct render failed: '+p.stderr)
            textured_beauty=read_pixel(textured_dir/'beauty.pfm')
            assert near(textured_beauty,read_pixel(textured_direct),rtol=.015 if args.dxr else 1e-5,atol=1e-7)

            if args.dxr:
                # Both four and five primitive lights must produce layers.
                header='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .1
material matte diffuse .8 .8 .8
material lamp light 10 10 10
object receiver
quad matte -2 -2 0 4 0 0 0 4 0
'''
                for count in (4,5):
                    fixture=header
                    for i in range(count):
                        fixture+=f'object light{i}\nquad lamp {1.8+i*.6} .2 2 .4 0 0 0 -.4 0\n'
                    src=d/f'{count}-lights.rt'; src.write_text(fixture,encoding='utf-8')
                    output=d/f'{count}-lights-mix'
                    p=subprocess.run([str(mix_renderer),str(src),str(output),'8','3','2',*mix_flags],capture_output=True,text=True)
                    assert p.returncode==0,p.stderr
                    meta=json.loads((output/'manifest.json').read_text(encoding='utf-8'))
                    assert len(meta['lights'])==count,meta
        print(('DXR' if args.dxr else 'CPU'),'light and shadow links pass; unlinked=',named,'blocked=',blocked,'shadow-excluded=',no_shadow)


if __name__=='__main__': main()
