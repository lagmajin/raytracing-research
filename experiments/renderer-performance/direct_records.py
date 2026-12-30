from startup_alloc import trial, Path, os, sys, json
root=Path(sys.argv[1])
root.mkdir(exist_ok=True,parents=True)
rows=[]
for api,exe in [('dxr','out/build722/Release/rt_dxr_agility.exe'),('vk','build-hybrid-preview-vulkan/Release/rt_nri_vk_gbuffer_probe.exe')]:
 for scene in ['dynamic','kitchen']:
    modes=['base','parallel','packed','direct'] if api=='dxr' else ['base','packed']
    for i,order in enumerate([['seed'],modes,modes[::-1]]):
        for name in order:
            for key in ['RT_PACKED_CACHE','RT_OVERLAP_INIT','RT_DIRECT_VRAM']:
                os.environ.pop(key,None)
            if name!='base': os.environ['RT_OVERLAP_INIT']='1'
            if name in ['packed','direct','seed']: os.environ['RT_PACKED_CACHE']=str(root)
            if name=='direct': os.environ['RT_DIRECT_VRAM']='1'
            mode=('arena' if api=='dxr' else 'batch') if scene=='kitchen' else ('crt' if api=='dxr' else 'cache')
            run=f'{i}-{name}'
            row=trial(api,scene,mode,run,exe,root)
            info=(root/f'{api}-{scene}-{mode}-{run}.log').read_text(errors='replace')
            row.update(case=name,hit='packed_hit=1' in info,direct='direct_vram=1' in info)
            if any(r['sha']!=row['sha'] for r in rows if r['scene']==scene and r['api']==api): raise ValueError(row)
            rows.append(row)
            print(api,scene,name,round(row['wall']),row['hit'],row['direct'],flush=True)
            (root/'records.json').write_text(json.dumps(rows,indent=2)+'\n')
