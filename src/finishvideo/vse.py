"""Run inside Blender in background mode to create a portable silent shot."""

import sys
from pathlib import Path

import bpy

root = Path(sys.argv[-1])
scene = bpy.context.scene
scene.render.fps = 24
scene.render.resolution_x = 720
scene.render.resolution_y = 1280
scene.render.resolution_percentage = 100
scene.frame_start, scene.frame_end = 1, 120
scene.view_settings.view_transform = 'Standard'
editor = scene.sequence_editor_create()
strips = editor.strips if hasattr(editor, "strips") else editor.sequences
strip = strips.new_movie("TAOS | Agent", str(root / "agent-24.mp4"), 1, 1, fit_method="FILL")
if hasattr(scene.render, "media_type"):
    scene.render.media_type = "VIDEO"
else:
    scene.render.image_settings.file_format = "FFMPEG"
scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"
scene.render.ffmpeg.constant_rate_factor = "HIGH"
scene.render.ffmpeg.audio_codec = "NONE"
scene.render.filepath = "//agent.mp4"
strip.filepath = "//agent-24.mp4"
bpy.ops.wm.save_as_mainfile(filepath=str(root / "agent.blend"), relative_remap=False)
bpy.ops.render.render(animation=True)
