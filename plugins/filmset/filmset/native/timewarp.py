"""Map the immutable drawing clock to an edited voice track. No media imports.

The drawing subprocess also imports this file directly. All anchors are
integer, shot-local pairs (authored samples, published samples).
"""
import bisect


def convert(pairs, sample, *, inverse=False):
    if not pairs: return sample
    i=int(inverse)
    points=[p[i] for p in pairs]
    k=max(0,min(len(pairs)-2,bisect.bisect_right(points,sample)-1))
    a,b=pairs[k],pairs[k+1]
    # Adding time at two touching cues holds the final authored pose.
    if a[i]==b[i]:return b[1-i]
    t=max(0,min(1,(sample-a[i])/(b[i]-a[i])))
    return a[1-i]+(b[1-i]-a[1-i])*t


def source_seconds(row,seconds):
    if not row.get('sync'): return seconds
    return convert(row['sync'],seconds*48000,inverse=True)/48000


def map_frame(before,after,frame):
    """Preserve the sampled pose of a note, including on version restore."""
    if before.get('sync')==after.get('sync'): return frame
    old=(round(before['start']*30)+frame+.5)/30-before['start']
    source=source_seconds(before,old)
    pos=convert(after.get('sync'),source*48000)/48000+after['start']
    first=round(after['start']*30)
    count=round(after['end']*30)-first
    return max(0,min(count-1,int(pos*30+1e-7)-first))


def player_clock(before,after):
    """Pairs of playback seconds for the same pose in two single-shot clips."""
    a,b=before.get('sync'),after.get('sync')
    if a==b:return None
    points=sorted({x for pairs in (a,b) if pairs for x,_ in pairs})
    def local(row,x):
        start=row['start']
        return convert(row.get('sync'),x)/48000+start-round(start*30)/30
    clock=[[local(before,x),local(after,x)] for x in points]
    # If the source ends exactly at the last word, extension adds a freeze
    # after that word. Keep its start as well as its end for A/B seeking.
    start=clock[-1].copy()
    for i,anchors in enumerate((a,b)):
        if anchors and anchors[-1][0]==anchors[-2][0]:
            start[i]-=(anchors[-1][1]-anchors[-2][1])/48000
    if start!=clock[-1]:clock.insert(-1,start)
    return clock
