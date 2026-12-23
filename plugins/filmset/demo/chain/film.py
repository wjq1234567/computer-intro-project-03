"""Five live scenes. Time is always local to the authored shot."""
from objects import lift, compare, normal, reflect, reveal

routes = [(1,1,lift), (2,2,compare), (3,3,normal), (4,4,reflect), (5,5,reveal)]
dissolves = set()


def render(t):
    artwork(t)
    return finish()
