"""Construct a matched Kitchen experiment from the existing GGX parameter table."""
from pathlib import Path
import math
import MaterialX as mx
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from openpbr_scene import convert

scene=Path('out/interiors/kitchen/kitchen.rt')
doc=mx.createDocument()

for line in scene.read_text().splitlines():
    w=line.split()
    if len(w)!=7 or w[0]!='material' or w[2]!='ggx':
        continue
    node=doc.addNode('open_pbr_surface','pbr_'+w[1],'surfaceshader')
    color=doc.addNode('constant','color_'+w[1],'color3')
    color.addInput('value','color3').setValueString(','.join(w[3:6]))
    node.setConnectedNode('base_color',color)
    node.setInputValue('base_metalness',1.)
    node.addInput('specular_roughness','float').setValueString(str(math.sqrt(float(w[6]))))
    doc.addMaterialNode(w[1],node)
path=Path('out/interop/kitchen.mtlx')
path.parent.mkdir(exist_ok=True,parents=True)
mx.writeToXmlFile(doc,str(path))
convert(path,scene,scene.with_name('kitchen-openpbr.rt'))
# Additional test scene, preserving the metal-only benchmark.
for name in ('TabletopBSDF','Cushion1BSDF','RadioGlassBSDF','ChromeHandleBSDF'):
    node=doc.addNode('open_pbr_surface','layer_'+name,'surfaceshader')
    doc.addMaterialNode(name,node)
    if name=='RadioGlassBSDF':
        node.setInputValue('transmission_weight',1.)
        node.setInputValue('specular_roughness',0.)
        node.setInputValue('specular_ior',1.5)
        continue
    node.setInputValue('specular_weight',0.)
    if name=='ChromeHandleBSDF':
        ramp=doc.addNode('ramplr','tint','color3')
        ramp.setInputValue('valuel',mx.Color3(.55,.55,.55))
        ramp.setInputValue('valuer',mx.Color3(.73,.73,.73))
        node.setConnectedNode('base_color',ramp)
    else:
        image=doc.addNode('image','image_'+name,'color3')
        image.setInputValue('file',name+'.pfm','filename')
        node.setConnectedNode('base_color',image)
        layer='coat' if name=='TabletopBSDF' else 'fuzz'
        node.setInputValue(layer+'_weight',1.)
        node.setInputValue(layer+'_roughness',.55)
        if layer=='coat':
            node.setInputValue('coat_ior',1.5)
path=scene.with_name('kitchen-layers.mtlx')
mx.writeToXmlFile(doc,str(path))
convert(path,scene,scene.with_name('kitchen-layers.rt'))
