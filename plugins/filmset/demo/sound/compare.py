def draw(n, p, dt):
    original(n, p, dt)
    level, _ = meter(n, dt)
    a = go(dt, .12, .6)
    y = 540 - 258 * level
    for x in range(130, 1330, 24):
        line((x,y),(x+11,y),G,2,.85*a)
    line((114,y),(114,540),G,3,a)
    for end in [y,540]:
        line((103,end),(125,end),G,3,a)
    T(69,(y+540)/2,"振幅",24,G,a)
