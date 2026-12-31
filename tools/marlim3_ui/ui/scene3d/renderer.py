"""Draws the 3D scene with OpenGL 3.3, off-screen, into an image.

The window itself never uses OpenGL: the picture is painted like any other, so the labels over it, the screenshots
and the exports work as everywhere else, and a computer without OpenGL 3.3 only loses this view's looks
(``Unavailable``: the view then draws with ``sketch``).

What stands still (the ground, the sea, the platform) is drawn once per camera and kept with its depths. Each frame
of the movement copies it and draws the pipe, what is seen through, and what drifts.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, fields

import numpy as np
from PySide6.QtCore import QSize
from PySide6.QtGui import (
    QImage, QMatrix4x4, QOffscreenSurface, QOpenGLContext, QSurfaceFormat, QVector3D, QVector4D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat, QOpenGLShader, QOpenGLShaderProgram,
    QOpenGLTexture, QOpenGLVertexArrayObject,
)

from ...core import fittings as ft
from ...core import flow_scene as fs
from ...core import lithology
from ..design.flow import FlowColors, SceneColors
from . import fittings, shaders
from .camera import Camera
from .drawer import Unavailable
from .scenery import CASING, RING_SPACING, VERTEX, Scenery, Shown, rgb

log = logging.getLogger(__name__)

SAMPLES = 4  # per pixel, for the edges of the meshes
_TRIANGLES, _STRIP, _POINTS = 0x0004, 0x0005, 0x0000
_COLOR, _DEPTH = 0x4000, 0x0100
_DEPTH_TEST, _BLEND, _PROGRAM_POINT_SIZE = 0x0B71, 0x0BE2, 0x8642
_LEAST = {"pipe": 1.3, "ropes": 0.9}  # half the least width of a ribbon, in pixels


@dataclass
class _Mesh:
    array: QOpenGLVertexArrayObject
    buffer: QOpenGLBuffer
    count: int


class Renderer:
    def __init__(self) -> None:
        wanted = QSurfaceFormat()
        wanted.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        wanted.setVersion(3, 3)
        wanted.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.context = QOpenGLContext()
        self.context.setFormat(wanted)
        if not self.context.create():
            raise Unavailable("no OpenGL context")
        if self.context.isOpenGLES() or self.context.format().version() < (3, 3):
            raise Unavailable(f"OpenGL {self.context.format().version()}")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.surface.isValid() or not self.context.makeCurrent(self.surface):
            raise Unavailable("no off-screen surface")
        self.gl = self.context.extraFunctions()
        self.device = "OpenGL {}.{}, {}".format(*self.context.format().version(), self.gl.glGetString(0x1F01))
        self.programs = {name: _program(name, vertex, fragment) for name, (vertex, fragment) in {
            "backdrop": (shaders.BACKDROP_VERTEX, shaders.BACKDROP),
            "ground": (shaders.MESH_VERTEX, shaders.GROUND),
            "solid": (shaders.MESH_VERTEX, shaders.SOLID),
            "fittings": (shaders.FITTING_VERTEX, shaders.SOLID),
            "water": (shaders.MESH_VERTEX, shaders.WATER),
            "particles": (shaders.PARTICLE_VERTEX, shaders.PARTICLE),
            "ropes": (shaders.RIBBON_VERTEX, shaders.ROPE),
            "casing": (shaders.RIBBON_VERTEX, shaders.CASING),
            "collars": (shaders.RIBBON_VERTEX, shaders.COLLAR),
            "pipe": (shaders.RIBBON_VERTEX, shaders.PIPE),
        }.items()}
        self.meshes: dict[str, _Mesh] = {}
        self.empty = QOpenGLVertexArrayObject()  # a core profile draws nothing without one
        self.empty.create()
        self.stations: QOpenGLTexture | None = None
        self.targets: tuple[QOpenGLFramebufferObject, ...] = ()  # what stands still, the frame, the frame to read
        self.drawing: fs.Drawing | None = None
        self.stage: fs.Stage | None = None
        self.work = ft.Work()
        self.colors: tuple[FlowColors, SceneColors] | None = None
        self.fitted = False  # the mesh of the equipment is that of ``work``
        self.shown = Shown()
        self.still: tuple[object, ...] | None = None  # what the first of the targets holds
        self.version = 0  # of everything that stands still
        log.info("3D view: %s", self.device)

    # ---- what to draw

    def set_colors(self, flow: FlowColors, scene: SceneColors) -> None:
        self.context.makeCurrent(self.surface)
        self.version += 1
        self.colors, self.fitted = (flow, scene), False
        colors: dict[str, dict[str, str]] = {
            "backdrop": {"uTop": scene.sky_top, "uBottom": scene.sky_bottom},
            "ground": {"uSand": scene.sand, "uSandDark": scene.sand_dark, "uFog": scene.water_deep,
                       **{f"uRock[{i}]": c for i, (c, _shade) in enumerate(scene.rocks)},
                       **{f"uRockShade[{i}]": c for i, (_color, c) in enumerate(scene.rocks)}},
            "solid": {"uFog": scene.water_deep},
            "water": {"uTop": scene.water_top, "uMiddle": scene.water_middle, "uDeep": scene.water_deep,
                      "uWaveLight": scene.wave_light, "uWaveDark": scene.wave_dark},
            "ropes": {"uColor": scene.mooring},
            "casing": {"uLight": scene.casing_light, "uDark": scene.casing_dark, "uCement": scene.cement,
                       "uGas": flow.gas},
            "collars": {"uColor": scene.collar},
            "pipe": {"uLiquid": flow.liquid, "uGas": flow.gas, "uWall": flow.wall, "uGlow": scene.glow,
                     "uJoint": scene.joint},
        }
        for name, values in colors.items():
            program = self.programs[name]
            program.bind()
            for uniform, color in values.items():
                program.setUniformValue(uniform, QVector3D(*rgb(color)))
            program.release()

    def set_scene(self, scenery: Scenery, drawing: fs.Drawing, stage: fs.Stage) -> None:
        """The meshes, replaced."""
        self.context.makeCurrent(self.surface)
        self.version += 1
        self.drawing, self.stage, self.fitted = drawing, stage, False
        for field in fields(scenery):
            self._load(field.name, getattr(scenery, field.name))
        surface = stage.surface if stage.surface is not None else -100.0
        layout = drawing.layout
        beds = stage.beds[:shaders.MOST_BEDS]
        self._set("ground", uBottom=float(stage.bottom), uBeds=len(beds), **{
            f"{name}[{i}]": float(value) for i, (rock, top) in enumerate(beds)
            for name, value in (("uKind", lithology.ROCKS.index(rock)), ("uTop", min(top, 100.0)))})
        self._set("water", uSpan=QVector3D(float(stage.ground_y.min()), surface, stage.back))
        head = drawing.at(layout.well[0] if layout.top_first else layout.well[1]) if layout.well else (0.0, 0.0, 0.0)
        end = max((a.end for a in layout.annulus), default=0.0) if layout.top_first else min(
            (a.start for a in layout.annulus), default=0.0)
        self._set("casing", uHead=float(np.interp(head[0], stage.ground_x, stage.ground_y)),
                  uPacker=float(np.interp(end, drawing.s, drawing.along)))
        well = drawing.along[drawing.between(layout.well)]
        radius = float(drawing.radius.mean())
        ends = (float(well[0]), float(well[-1])) if len(well) else (-2.0, -1.0)
        well_ends = QVector4D(*ends, RING_SPACING * radius, 0.16)
        self._set("pipe", uWell=well_ends, uLength=float(drawing.along[-1]))
        self._set("collars", uWell=well_ends)

    def set_stations(self, found: fs.Stations) -> None:
        """What is inside the pipe, replaced."""
        self.context.makeCurrent(self.surface)
        n = len(found.along)
        rows = np.zeros((3, n, 4), np.float32)
        rows[0, :, 0], rows[0, :, 1], rows[0, :, 2] = found.kind, found.other, found.mix
        rows[1, :, 0], rows[1, :, 1], rows[1, :, 2], rows[1, :, 3] = found.phase, found.unit, found.holdup, found.bubble
        rows[2, :, 0], rows[2, :, 1] = found.level, found.core
        if self.stations is None or self.stations.width() != n:
            if self.stations is not None:
                self.stations.destroy()
            texture = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
            texture.setFormat(QOpenGLTexture.TextureFormat.RGBA32F)
            texture.setSize(n, 3)
            texture.setMinMagFilters(QOpenGLTexture.Filter.Nearest, QOpenGLTexture.Filter.Nearest)
            texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            texture.allocateStorage(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.Float32)
            self.stations = texture
        self.stations.setData(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.Float32, rows.tobytes())

    def set_work(self, work: ft.Work) -> None:
        """What the equipment and the gas in the annulus do."""
        if work.fittings != self.work.fittings:
            self.fitted = False
        self.work = work

    def set_shown(self, shown: Shown) -> None:
        """What is drawn around the line."""
        if shown != self.shown:
            self.shown = shown
            self.version += 1

    def _load(self, name: str, vertices: np.ndarray) -> None:
        mesh = self.meshes.get(name)
        if mesh is None:
            array, buffer = QOpenGLVertexArrayObject(), QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            array.create()
            buffer.create()
            array.bind()
            buffer.bind()
            program = self.programs["pipe"]
            for location, offset, size in ((0, 0, 3), (1, 12, 3), (2, 24, 4)):
                program.enableAttributeArray(location)
                program.setAttributeBuffer(location, 0x1406, offset, size, 4 * VERTEX)
            array.release()
            mesh = self.meshes[name] = _Mesh(array, buffer, 0)
        mesh.count = len(vertices)
        mesh.buffer.bind()
        data = np.ascontiguousarray(vertices, np.float32).tobytes()
        mesh.buffer.allocate(data, len(data))
        mesh.buffer.release()

    def _set(self, name: str, **values: object) -> None:
        program = self.programs[name]
        program.bind()
        for uniform, value in values.items():
            if isinstance(value, float):
                program.setUniformValue1f(uniform, value)
            elif isinstance(value, int):
                program.setUniformValue1i(uniform, value)
            else:
                program.setUniformValue(uniform, value)
        program.release()

    # ---- drawing

    def image(self, camera: Camera, width: int, height: int, shift: float, dot: float = 1.0, gas: float = 0.0) -> QImage:
        """The scene from ``camera``, ``width`` x ``height`` pixels, once the flow has moved ``shift`` slug units and
        the gas in the annulus ``gas`` marks. ``dot`` is the size of what drifts in the sea, in pixels."""
        if self.drawing is None or self.stage is None or self.stations is None:
            return QImage()
        if not self.context.makeCurrent(self.surface):  # the graphics card was reset or changed
            raise Unavailable("the OpenGL context is lost")
        self._resize(width, height)
        still, frame, plain = self.targets
        view = QMatrix4x4(*(float(v) for v in camera.matrix(width / height).ravel()))
        eye = camera.eye
        at = QVector3D(*(float(v) for v in eye))
        for name in ("ground", "solid", "fittings", "water", "particles", "ropes", "casing", "collars", "pipe"):
            self._set(name, uView=view)
        for name in ("solid", "fittings", "water", "ropes", "casing", "collars", "pipe"):
            self._set(name, uEye=at)
        for name, spread in (("ropes", 1.0), ("casing", 1.0), ("collars", 1.0), ("pipe", 1.07)):
            least = _LEAST["pipe"] * CASING if name in ("casing", "collars") else _LEAST[name]
            self._set(name, uPixel=camera.pixel(height), uLeast=least, uSpread=spread)
        self._set("particles", uDot=float(dot))
        inside = (bool(eye[0] > self.stage.left), bool(eye[0] < self.stage.right))
        key = (camera, width, height, self.version)
        gl = self.gl
        gl.glEnable(_PROGRAM_POINT_SIZE)
        gl.glBlendFuncSeparate(0x0302, 0x0303, 1, 0x0303)
        if key != self.still:
            still.bind()
            gl.glViewport(0, 0, width, height)
            gl.glDepthMask(True)
            gl.glClear(_COLOR | _DEPTH)
            self._stand(inside)
            self.still = key
        QOpenGLFramebufferObject.blitFramebuffer(frame, still, _COLOR | _DEPTH)
        frame.bind()
        gl.glViewport(0, 0, width, height)
        self._move(shift, inside, camera, gas, camera.pixel(height) * dot)
        QOpenGLFramebufferObject.blitFramebuffer(plain, frame, _COLOR)
        picture = plain.toImage(True)
        picture.convertTo(QImage.Format.Format_RGB32)
        return picture

    def _resize(self, width: int, height: int) -> None:
        if self.targets and self.targets[0].width() == width and self.targets[0].height() == height:
            return
        self.targets = ()
        smooth = QOpenGLFramebufferObjectFormat()
        smooth.setSamples(SAMPLES)
        smooth.setAttachment(QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
        size = QSize(width, height)
        self.targets = (QOpenGLFramebufferObject(size, smooth), QOpenGLFramebufferObject(size, smooth),
                        QOpenGLFramebufferObject(size, QOpenGLFramebufferObject.Attachment.NoAttachment))
        self.still = None
        if not all(target.isValid() for target in self.targets):
            self.targets = ()
            raise Unavailable(f"no room for a picture of {width} x {height} pixels")

    def _stand(self, inside: tuple[bool, bool]) -> None:
        gl = self.gl
        gl.glDisable(_DEPTH_TEST)
        gl.glDisable(_BLEND)
        self.programs["backdrop"].bind()
        self.empty.bind()
        gl.glDrawArrays(_TRIANGLES, 0, 3)
        self.empty.release()
        gl.glEnable(_DEPTH_TEST)
        assert self.stage is not None
        deep = self.shown.water and self.stage.surface is not None  # what is far in the water is dimmer
        surface = self.stage.surface if deep and self.stage.surface is not None else -100.0
        for name in ("ground", "solid"):
            self._set(name, uSea=QVector3D(surface, self.stage.back, 0.0))
        if self.shown.formation:
            self._draw("ground", "ground")
            self._draw("solid", "stones")
        if self.shown.water:
            self._set("water", uClear=1.0)
            self._draw("water", "water")
            for name, seen in zip(("left", "right"), inside):
                if seen:
                    self._draw("water", name)
        self._draw("solid", "head")
        if self.shown.unit:
            self._draw("solid", "unit")

    def _move(self, shift: float, inside: tuple[bool, bool], camera: Camera, gas: float, pixel: float) -> None:
        gl = self.gl
        gl.glEnable(_DEPTH_TEST)
        gl.glEnable(_BLEND)
        if self.shown.unit:
            self._draw("ropes", "ropes")
        gl.glDepthMask(False)  # the pipe is inside them
        self._draw("casing", "casing", _STRIP)
        self._draw("casing", "annulus", _STRIP)
        gl.glDepthMask(True)
        assert self.stations is not None and self.drawing is not None
        self.stations.bind(0)
        self._set("pipe", uShift=float(shift))
        self._draw("pipe", "pipe", _STRIP)
        self.stations.release()
        self._draw("collars", "collars")
        if float(self.drawing.radius.mean()) / camera.distance > 0.004:
            self._draw("solid", "rings")
        self._equipment(gas, camera, pixel)
        if self.shown.water:
            gl.glDepthMask(False)
            self._draw("water", "waves")
            self._set("water", uClear=0.16)
            for name, seen in zip(("left", "right"), inside):
                if not seen:
                    self._draw("water", name)
            self._draw("particles", "particles", _POINTS)
            gl.glDepthMask(True)

    def _equipment(self, gas: float, camera: Camera, pixel: float) -> None:
        """What is on the line and the gas in the annulus; what faces the eye is worked out for each picture."""
        assert self.drawing is not None
        if self.colors is None:
            return
        flow, scene = self.colors
        if not self.fitted:
            self._load("fittings", fittings.solids(self.drawing, self.work, scene, (flow.liquid, flow.gas)))
            self.fitted = True
        radius = float(self.drawing.radius.max())
        self._load("marks", fittings.gas_marks(self.drawing, self.work.gas, gas, camera.eye, pixel, scene))
        self._load("gaslift", np.concatenate((
            fittings.gas_lift(self.drawing, self.work, gas, camera.eye, pixel, scene),
            fittings.pigs(self.drawing, self.work, camera.eye, pixel, scene)))
                   if self.shown.equipment else np.empty((0, VERTEX), np.float32))
        self.gl.glDepthMask(False)  # flat: each over the one before
        self._set("fittings", uForward=1.6 * float(self.drawing.around()[2].max()),
                  uSea=QVector3D(-100.0, 1.0, 0.0))
        self._draw("fittings", "marks")
        self.gl.glDepthMask(True)
        if self.shown.equipment:
            self._set("fittings", uForward=1.2 * radius)
            self._draw("fittings", "fittings")
        self.gl.glDepthMask(False)
        self._set("fittings", uForward=6.0 * radius)  # over what else stands there, as the perforations
        self._draw("fittings", "gaslift")
        self.gl.glDepthMask(True)

    def _draw(self, program: str, name: str, mode: int = _TRIANGLES) -> None:
        mesh = self.meshes.get(name)
        if mesh is None or not mesh.count:
            return
        self.programs[program].bind()
        mesh.array.bind()
        self.gl.glDrawArrays(mode, 0, mesh.count)
        mesh.array.release()

    def release(self) -> None:
        """Frees what it holds in the graphics card; it can't draw after this."""
        if not self.context.makeCurrent(self.surface):
            return
        self.targets = ()
        if self.stations is not None:
            self.stations.destroy()
            self.stations = None
        for mesh in self.meshes.values():
            mesh.buffer.destroy()
            mesh.array.destroy()
        self.meshes.clear()
        self.empty.destroy()
        self.programs.clear()
        self.context.doneCurrent()


def _program(name: str, vertex: str, fragment: str) -> QOpenGLShaderProgram:
    program = QOpenGLShaderProgram()
    if not (program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vertex)
            and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fragment) and program.link()):
        raise Unavailable(f"shader {name}: {program.log()}")
    return program
