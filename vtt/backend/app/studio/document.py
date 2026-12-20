"""The Map Studio document (#77): what a hand-painted battle map is made of, independent of how it is drawn.

Positions are in **squares** (5 ft each) from the map's top-left corner, so a document doesn't care what resolution it
is drawn at; the export uses ``px_per_square`` (140 by default, like the AI maps: 28 squares = 3,920 px).

A map is an ordered list of layers, drawn bottom to top. Each layer has a kind and items of that kind:

* ``terrain``: splats of a material (grass, dirt, flagstone...), each covering its ``shapes`` and/or a painted ``mask``
  (a PNG the editor uploads), with a soft edge and a noise-broken ``edge`` so borders are ragged, not airbrushed.
* ``water``: like terrain, drawn as water: deeper in the middle, foam at the shore.
* ``paths``: roads, trails, rivers and streams along points, ``width`` squares wide.
* ``structures``: rooms: a floor polygon, walls of a thickness round it, doors and windows on the walls.
* ``objects``: stamps (a tree, a rock, a crate...) at a point, turned, scaled, flipped, tinted, with a shadow; and
  scatters of clutter over an area, in clumps. Flat clutter is drawn first, then objects from the top of the map down.
* ``lighting``: ambient light (day, dusk, night or a colour) and point lights.
* ``notes``: DM-only text pins (never drawn on the table's copy).

Any layer can be ``dm_only`` (secret doors, hidden caches): drawn in the DM's preview, left out of the table's copy.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

DOC_VERSION = 1
MAX_SQUARES = 200
Point = tuple[float, float]


class Shape(BaseModel):
    """Part of a splat: a polygon, a circle, a rectangle, or a stroke (a line ``width`` squares wide)."""
    kind: Literal["poly", "circle", "rect", "stroke"]
    pts: list[Point] = Field(default_factory=list, max_length=4000)  # poly / stroke points; rect: two corners
    r: float = 0.0  # circle radius
    width: float = 1.0  # stroke width
    erase: bool = False  # cut this shape out instead of adding it


class Splat(BaseModel):
    material: str
    shapes: list[Shape] = Field(default_factory=list, max_length=500)
    mask: str | None = None  # a painted mask (``masks/<id>.png``), white = covered
    soft: float = 0.15  # squares of soft edge
    edge: float = 0.35  # how ragged the edge is, 0 (clean) .. 1
    opacity: float = Field(default=1.0, ge=0, le=1)
    # squares over which what lies beneath (grass) creeps back over this splat's edge; None = by material (bare
    # ground and paving get it, grass and water don't)
    fringe: float | None = Field(default=None, ge=0, le=3)


class Path(BaseModel):
    style: Literal["road", "trail", "river", "stream", "path"] = "road"
    pts: list[Point] = Field(min_length=2, max_length=2000)
    width: float = 1.5
    material: str | None = None  # default by style


class Door(BaseModel):
    at: Point
    width: float = 1.0
    kind: Literal["door", "double", "secret", "arch", "window"] = "door"
    open: bool = False


class Room(BaseModel):
    pts: list[Point] = Field(min_length=3, max_length=400)
    name: str | None = Field(default=None, max_length=60)  # for the DM's fog list (a dungeon's "3. Guard post")
    floor: str = "wood_planks"
    wall: str = "stone_wall"
    thickness: float = 0.35
    doors: list[Door] = Field(default_factory=list, max_length=60)


class Stamp(BaseModel):
    asset: str  # e.g. "tree.oak"
    x: float
    y: float
    rot: float = 0.0  # degrees
    scale: float = 1.0
    flip: bool = False
    tint: str | None = None
    shadow: bool = True
    seed: int = 0  # per-instance variation


class Scatter(BaseModel):
    """Clutter (leaves, pebbles, tufts...) or small objects strewn over an area in clumps and gaps, never evenly:
    ``density`` per square on average, ``clump`` how bunched (0 even .. 1 very), ``edge`` how much it gathers along
    the area's edge, ``near_objects`` how much it gathers round the layer's other objects (leaves under trees)."""
    scatter: list[str] = Field(min_length=1, max_length=20)  # assets, picked at random
    shapes: list[Shape] = Field(default_factory=list, max_length=200)  # the area; none = the whole map
    density: float = Field(default=0.5, ge=0, le=12)
    clump: float = Field(default=0.7, ge=0, le=1)
    edge: float = Field(default=0.0, ge=0, le=1)
    near_objects: float = Field(default=0.0, ge=0, le=1)
    avoid_rooms: bool = True  # keep out of the map's buildings
    scale: tuple[float, float] = (0.75, 1.2)
    shadow: bool = True
    seed: int = 0


class Light(BaseModel):
    x: float
    y: float
    radius: float = 4.0
    colour: str = "#ffc870"
    intensity: float = Field(default=0.8, ge=0, le=2)


class Lighting(BaseModel):
    ambient: str = "day"  # day | dusk | night | #rrggbb
    lights: list[Light] = Field(default_factory=list, max_length=200)


class Note(BaseModel):
    x: float
    y: float
    text: str = Field(max_length=500)


class _Layer(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    name: str = ""
    visible: bool = True
    dm_only: bool = False
    locked: bool = False


class TerrainLayer(_Layer):
    kind: Literal["terrain"] = "terrain"
    items: list[Splat] = Field(default_factory=list, max_length=400)


class WaterLayer(_Layer):
    kind: Literal["water"] = "water"
    items: list[Splat] = Field(default_factory=list, max_length=100)


class PathLayer(_Layer):
    kind: Literal["paths"] = "paths"
    items: list[Path] = Field(default_factory=list, max_length=200)


class StructureLayer(_Layer):
    kind: Literal["structures"] = "structures"
    items: list[Room] = Field(default_factory=list, max_length=200)


class ObjectLayer(_Layer):
    kind: Literal["objects"] = "objects"
    items: list[Scatter | Stamp] = Field(default_factory=list, max_length=20000)


class LightingLayer(_Layer):
    kind: Literal["lighting"] = "lighting"
    items: list[Lighting] = Field(default_factory=lambda: [Lighting()], max_length=1)


class NoteLayer(_Layer):
    kind: Literal["notes"] = "notes"
    dm_only: bool = True
    items: list[Note] = Field(default_factory=list, max_length=500)


Layer = Annotated[Union[TerrainLayer, WaterLayer, PathLayer, StructureLayer, ObjectLayer, LightingLayer, NoteLayer],
                  Field(discriminator="kind")]


class Document(BaseModel):
    version: int = DOC_VERSION
    title: str = Field(default="Untitled map", min_length=1, max_length=80)
    squares_w: int = Field(default=28, ge=4, le=MAX_SQUARES)
    squares_h: int = Field(default=28, ge=4, le=MAX_SQUARES)
    px_per_square: int = Field(default=140, ge=20, le=400)
    seed: int = 0
    base: str = "grass"  # the material under everything
    # asset packs (#78; several since #79, e.g. a bought pack then the AI-painted one) whose art is used where they
    # have it, the first pack with an asset winning; the code-drawn art fills in the rest
    pack: str | list[str] | None = Field(default=None)
    layers: list[Layer] = Field(default_factory=list, max_length=64)
    # where it came from (the world engine sets these on drafts it makes)
    tags: list[str] = Field(default_factory=list, max_length=16)

    def masks(self) -> set[str]:
        """The painted masks this document uses."""
        return {s.mask for layer in self.layers if layer.kind in ("terrain", "water") for s in layer.items if s.mask}
