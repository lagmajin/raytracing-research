from studio_fiber import choose, load_class


def sample(mode, ms, other=0, error=0):
    return dict(mode=mode, ms=ms, loads=[[95-other,other]]*10, gpu=[ms]*6,max_abs=error)


def test():
    from studio_fiber import traffic_plan,valid_plan
    assert traffic_plan([[[10,5,10]],[[100,60,0]]])=='14'
    assert not valid_plan('03') and valid_plan('4321')
    try:
        traffic_plan([[[1,2,0]]])
    except ValueError:
        pass
    else:
        raise AssertionError('bad visit count')
    ref = [sample('selected',220),sample('selected',221)]
    fast = [sample('leaf4096',199),sample('leaf4096',201)]
    assert choose(ref+fast,'vulkan')==4096
    assert choose(ref+fast,'dxr') is None
    assert choose(ref+fast+[sample('leaf4096',190,error=1e-7)],'vulkan') is None
    assert choose(ref+fast[:1],'vulkan') is None
    assert choose(ref+[sample('leaf4096',180,35)]*2,'vulkan') is None
    assert choose(ref+fast+[sample('selected',400,35),sample('leaf4096',450,35)],'vulkan') is None
    assert choose(fast+[sample('leaf2048',170)]*2,'dxr')==2048
    bundle = [sample('oriented8',145)]*2
    assert choose(ref+bundle,'vulkan')=='oriented8'
    assert choose(fast+bundle,'dxr')=='oriented8'
    finer = [sample('oriented16',120)]*2
    assert choose(fast+bundle+finer,'dxr')=='oriented16'
    assert choose(ref+bundle+finer+[sample('oriented16',130,error=1e-6)],'vulkan')=='oriented8'
    assert choose(fast+bundle+[sample('oriented8',140,error=1e-7)],'dxr') is None
    for mode in ('adaptive','oriented32'):
        assert choose(fast+finer+[sample(mode,100)]*2,'dxr')==mode
        assert choose(ref+[sample(mode,100)]*2+[sample(mode,95,error=1e-7)],'vulkan') is None
    row = sample('selected',210)
    row['gpu'][2]=480
    assert load_class(row) is None
    row = sample('selected',210)
    row['loads']=[]
    assert load_class(row) is None


if __name__=='__main__':
    test()
