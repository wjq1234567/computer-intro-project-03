"""Replace selected AAC frames in a review mix in the native PyAV runtime."""
from fractions import Fraction
import json
from pathlib import Path
import sys


def checked(stream):
    codec=stream.codec_context
    if (stream.time_base!=Fraction(1,48000) or codec.name!='aac' or
            codec.sample_rate!=48000 or codec.channels!=2 or codec.frame_size!=1024):
        raise ValueError('音效局部混音需要 48 kHz 立体声 AAC')
    return codec.extradata[:2]


def remux(job):
    import av
    with av.open(job['source']) as old:
        source=old.streams.audio[0]
        signature=checked(source)
        replacements={}
        for part in job['patches']:
            with av.open(part['file']) as track:
                if checked(track.streams.audio[0])!=signature:
                    raise ValueError('局部混音和原始混音编码不兼容')
                for packet in track.demux(audio=0):
                    if packet.pts is None:continue
                    at=packet.pts+part['start']
                    if part['first']<=at<part['end']:
                        replacements[at]=bytes(packet)
                if not all(t in replacements for t in range(part['first'],part['end'],1024)):
                    raise ValueError('局部混音缺少采样帧')
        with av.open(job['out'],'w',format='mp4',
                     options={'movie_timescale':'48000','movflags':'+faststart'}) as dest:
            out=dest.add_stream_from_template(source)
            out.time_base=source.time_base
            end=None
            for frame in old.demux(audio=0):
                if frame.pts is None:continue
                if end is not None and frame.pts!=end:raise ValueError('原混音时间不连续')
                end=frame.pts+frame.duration
                if frame.pts in replacements:
                    packet=av.Packet(replacements.pop(frame.pts))
                    packet.time_base=frame.time_base
                    packet.pts,packet.dts,packet.duration=frame.pts,frame.dts,frame.duration
                else:
                    packet=frame
                packet.stream=out
                dest.mux(packet)
            if replacements or end!=job['total']:raise ValueError('局部混音与原时间线不一致')


if __name__=='__main__':
    remux(json.loads(Path(sys.argv[1]).read_text(encoding='utf8')))
