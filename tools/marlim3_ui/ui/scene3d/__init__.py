"""The 3D view of Resultados: the production line through the ground and the sea, and what flows inside it.

``camera`` is where it is seen from, ``scenery`` the meshes around the pipe. ``renderer`` draws both with OpenGL
off-screen (the shaders are in ``shaders``) and ``sketch`` draws the same scene with QPainter where there is no
OpenGL 3.3; ``drawer`` chooses. ``canvas`` is the widget that shows the picture and the movement, moved by the
pointer and the keyboard as ``steering`` says, with the plates of ``labels`` over it. ``controls`` has the sliders of
the scales and of the time.
"""
