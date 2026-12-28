"""Synthetic gates only. Real timings are collected by room_history.py."""
from room_history import decide, warm_ms
from room_instructions import sass

errors=dict(rmse=1e-7,max_abs=1e-4,rgb_max=1)
for api in ('dxr','vulkan'):
    rows=[dict(api=api,room='test',sha256=h,dxr_samples=[[ms,0]]*32,batch_ms=[ms]*9)
          for ms,h in zip((10,8,8,10),'abba')]
    cold=dict(rows[0],batch_ms=[99,99]+[10]*7,dxr_samples=[[99,0]]*2+[[10,0]]*30)
    assert warm_ms(cold)==10
    assert decide(rows,errors,False)['profile']
    assert not decide(rows,errors,True)['profile']
    for field in errors:
        assert not decide(rows,{**errors,field:10},False)['profile']
    rows[1]['sha256']='c'
    assert not decide(rows,errors,False)['profile']
    for r in rows:
        r['sha256']='a'
    assert decide(rows,errors,True)['profile']
    rows[2]=rows[3]
    assert not decide(rows,errors,True)['profile']

assert sass('/*0010*/ @!P0 LDL.64 R0, [R1];\n0020: STL [R1], R0;\n/*0030*/ EXIT;') == dict(
    static_instructions=3, local_loads=1, local_stores=1)
print('history gates and instruction parser passed')
