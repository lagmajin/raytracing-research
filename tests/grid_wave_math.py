"""Check binary queue addressing and light mixture independently of the GPU."""
import random
rng=random.Random(42)
for n in [1, 31, 63, 64, 65, 127, 129, 4099, 6305]:
    for population in [[-1],[0],[1],[-1,0,1]]:
        bins=[rng.choice(population) for _ in range(n)]
        starts=list(range(0,n,64))
        film=[None]*n
        counts=[]
        for b in (0,1):
            rng.shuffle(starts)
            cursor=0
            for start in starts:
                for pixel in range(start,min(n,start+64)):
                    if bins[pixel]!=b:
                        continue
                    j=n-1-cursor if b else cursor
                    assert film[j] is None
                    film[j]=pixel
                    cursor+=1
            counts.append(cursor)
        queue=[film[j if j<counts[0] else n-1-(j-counts[0])] for j in range(sum(counts))]
        assert sorted(queue)==[i for i,v in enumerate(bins) if v>=0]
        assert [bins[i] for i in queue]==[0]*counts[0]+[1]*counts[1]

for n in range(2,129):
    # 16 equally spaced subintervals per light with a fixed reservoir.
    weights=[0.]*n
    for j in range(n*16):
        k=n-1 if j%16==0 else j//16
        weights[k]+=1/(15+(n if k==n-1 else 0))
    assert all(abs(w-1)<1e-12 for w in weights)
print('binary queues and conditional light weights OK')
