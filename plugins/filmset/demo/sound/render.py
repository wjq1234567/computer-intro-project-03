"""Encode individual 30 fps, 1440p segments with identical codec settings."""
import os
import subprocess
import ink
import film


def frame_limits(n):
    row = shots[n]
    return round(row.start*30), round(row.end*30)


def draw(n, frame):
    row = shots[n]
    return film.render(max(row.start, min(row.end - 1e-7, frame/30)))


def encode(n, output, width, overwrite):
    file = output / f"{n:03}.mp4"
    start, end = frame_limits(n)
    args = [os.environ.get("FILMSET_FFMPEG", "ffmpeg"), "-hide_banner", "-nostdin", "-v", "error",
            "-y" if overwrite else "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-video_size", f"{width}x{round(width*9/16)}", "-framerate", "30", "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "16",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                   "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
            "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-color_range", "tv", "-colorspace", "bt709", "-color_trc", "bt709",
            "-color_primaries", "bt709", "-video_track_timescale", "15360", str(file)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
        try:
            for frame in range(start, end):
                proc.stdin.write(draw(n, frame).tobytes())
        finally:
            proc.stdin.close()
        return proc.wait() == 0
