"""Label explicit Studio lights on a trusted Blender file in memory for Cycles diagnostics."""
from pathlib import Path
import math


def assign(scene,graph,wfl):
    rows=Path(wfl).read_text().splitlines()
    count=int(rows[0].split()[0])
    slots=[list(map(float,row.split())) for row in rows[1:count+1]]
    if len(slots)!=count or any(len(s)!=16 for s in slots):
        raise ValueError('invalid Studio light file')
    assigned={}
    seen=set()
    for instance in graph.object_instances:
        obj=instance.object
        if obj.type!='LIGHT' or obj.hide_render or not instance.show_self or obj.data.energy<=0:
            continue
        lamp=obj.data
        if lamp.type not in ('AREA','POINT') or lamp.use_nodes:
            continue
        p=instance.matrix_world.translation
        indices=[i for i,row in enumerate(slots) if bool(row[3])==(lamp.type=='POINT')
                 and math.dist(p,row[:3])<1e-5]
        if len(indices)!=1 or indices[0] in assigned or obj.original.name in seen:
            raise ValueError('ambiguous or instanced lamp: '+obj.name)
        seen.add(obj.original.name)
        assigned[indices[0]]=obj.original
    if len(assigned)!=count:
        raise ValueError('incomplete lamp mapping')
    for i,obj in sorted(assigned.items()):
        name=f'Studio{i+1:03}'
        for layer in scene.view_layers:
            if name in layer.lightgroups:
                raise ValueError('light group already exists: '+name)
            layer.lightgroups.add(name=name)
        obj.lightgroup=name
        print(name,obj.name)
