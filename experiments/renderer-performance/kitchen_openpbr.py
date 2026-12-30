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
