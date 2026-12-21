"""Reading this file does not execute the scene code during import into Studio."""
import ink
from objects import panel


def pulse(n,p,dt):
    panel(n,dt,"看见声音")


def louder(n,p,dt):
    panel(n,dt,"让波峰再高一些")


def higher(n,p,dt):
    panel(n,dt,"同样长的时间，更多次振动")


routes = [(1,1,pulse), (2,2,louder), (3,3,higher)]
dissolves = set()


def render(t):
    artwork(t)
    return finish()
