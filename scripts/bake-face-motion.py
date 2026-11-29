"""Bake a skin's facial in-betweens from its expression drawings and feature marks."""
import argparse
import json
import os
import sys
from io import BytesIO
from itertools import chain
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, PngImagePlugin
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typefreq.companion_layers import ANCHORED_LAYOUT, MOTION_ROWS, MOTION_STEPS
from typefreq.companion_skin import CatSkin


def control_points(marks):
    # Eye marks give left corner, pupil X, right corner, upper and lower lid
    # on a 250 × 200 view. Fixed perimeter points protect the surrounding fur.
    points = [(x, y) for x in (0, 62.5, 125, 187.5, 250) for y in (0, 200)]
    points.extend((x, y) for x in (0, 250) for y in (50, 100, 150))
    for left, pupil, right, top, bottom in marks[:2]:
        mid = (top + bottom) / 2
        points.extend(((left, mid), (pupil, top), (pupil, mid), (pupil, bottom), (right, mid)))
    nx, ny = marks[2]
    points.extend(((nx-8, ny), (nx, ny), (nx+8, ny)))
    ml, mr, mt, mb = marks[3]
    x, y = (ml+mr)/2, (mt+mb)/2
    points.extend(((ml, y), (x, mt), (mr, y), (x, mb)))
    return np.asarray(points, np.float32)


def register_marks(rest, pose):
    """Keep the eye sockets, nose and upper lip at their resting locations."""
    eyes = []
    for neutral_eye, eye in zip(rest[:2], pose[:2]):
        left, _, right, top, bottom = neutral_eye
        gaze = (eye[1]-eye[0]) / (eye[2]-eye[0])
        cy = (top+bottom) / 2
        opening = (eye[4]-eye[3]) / 2
        eyes.append([left, left + gaze*(right-left), right, cy-opening, cy+opening])
    ml, mr, mt, mb = pose[3]
    left, right, lip, rest_bottom = rest[3]
    cx = (left+right) / 2
    # The jaw opens downward from the upper lip. Fit a large yawn inside
    # the resting chin instead of moving the nose up to make room for it.
    opening = mb-mt
    height = min(opening, max(185, rest_bottom)-lip)
    half_width = (mr-ml)/2 * (np.sqrt(height / opening) if opening > 0 else 1)
    return [*eyes, rest[2], [cx-half_width, cx+half_width, lip, lip+height]]


def feature_guards(rest, xy, scale):
    """Limit texture-flow corrections around the fixed anatomical anchors."""
    points = []
    for left, _, right, top, bottom in rest[:2]:
        cy = (top+bottom) / 2
        points.extend(((left, cy), ((right+left)/2, cy), (right, cy)))
    ml, mr, mt, _ = rest[3]
    points.extend((rest[2], ((ml+mr)/2, mt)))
    def radius(center, radii):
        delta = (xy - np.float32(center)*scale) / (np.float32(radii)*scale)
        return np.sqrt(np.sum(delta*delta, axis=2))
    flow = np.ones(xy.shape[:2], np.float32)
    for point in points:
        t = np.clip((radius(point, (14, 10))-.35)/.65, 0, 1)
        flow = np.minimum(flow, t*t*(3-2*t))
    t = np.clip((radius(rest[2], (20, 13))-.72)/.28, 0, 1)
    nose = 1-t*t*(3-2*t)
    # The lip can meet the bottom of the nose in the Comic drawing.
    nose *= np.clip((mt+1-xy[:, :, 1]/scale[1])/3, 0, 1)
    return flow[:, :, None], nose[:, :, None]


def feature_window(rest, target, xy, scale):
    """Limit the registration warp to the features; keep the resting coat."""
    x, y = xy[:, :, 0]/scale[0], xy[:, :, 1]/scale[1]
    mask = np.zeros(x.shape, np.float32)
    def include(left, right, top, bottom, feather):
        dx = np.maximum(np.maximum(left-x, x-right), 0)
        dy = np.maximum(np.maximum(top-y, y-bottom), 0)
        t = np.clip(np.hypot(dx, dy)/feather, 0, 1)
        np.maximum(mask, 1-t*t*(3-2*t), out=mask)
    for a, b in zip(rest[:2], target[:2]):
        include(a[0]-1, a[2]+1, min(a[3],b[3])-11, max(a[4],b[4])+1, 6)
    a, b = rest[3], target[3]
    include(min(a[0],b[0])-1, max(a[1],b[1])+1, rest[2][1]-2, max(a[3],b[3])+1, 6)
    return mask[:, :, None]


def separate_ink_whiskers(image, nose_y):
    """Lift the four disconnected whisker strokes before moving the eyes."""
    h, w = image.shape[:2]
    dark = ((cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY) < 105) & (image[:, :, 3] > 150)).astype(np.uint8)
    _, labels, stats, centers = cv2.connectedComponentsWithStats(dark)
    selected = []
    for index, ((_, _, width, height, _), (x, y)) in enumerate(zip(stats[1:], centers[1:]), 1):
        if (.11*w < width < .24*w and width > 2.3*height and .13*w < abs(x-w/2) < .29*w
                and nose_y < y < nose_y+.19*h):
            selected.append(index)
    if len(selected) != 4:
        raise ValueError("Expected four isolated ink whiskers; check the sheet or omit --ink-whiskers")
    mask = np.uint8(np.isin(labels, selected)) * 255
    radius = max(1, round(w / 180))
    brush = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
    mask = cv2.dilate(mask, brush)
    clean = image.copy()
    clean[:, :, :3] = cv2.inpaint(image[:, :, :3], mask, radius+1, cv2.INPAINT_TELEA)
    return clean, mask


def warp(image, source, target, xy):
    """Smooth inverse displacement through the corresponding feature points."""
    if np.array_equal(source, target):
        return image
    unit = image.shape[1]
    anchors = target.astype(np.float64) / unit
    delta = (source-target) / unit
    sq = ((anchors[:, None]-anchors[None, :])**2).sum(axis=2)
    kernel = sq*np.log(np.maximum(sq, 1e-12))
    affine = np.column_stack((np.ones(len(anchors)), anchors))
    system = np.block([[kernel, affine], [affine.T, np.zeros((3, 3))]])
    # A fully closed lid or lip can have coincident control points.
    weights = np.linalg.lstsq(system, np.vstack((delta, np.zeros((3, 2)))), rcond=1e-12)[0].astype(np.float32)
    # The displacement is smooth. Evaluate it on a coarse lattice, then
    # interpolate the field, while sampling the original texture at full size.
    # Coordinates are in source pixel units on the same registered canvas.
    sample = xy[::3, ::3] / unit
    field = weights[-3] + sample[:, :, :1]*weights[-2] + sample[:, :, 1:]*weights[-1]
    for point, weight in zip(anchors.astype(np.float32), weights[:-3]):
        dist = ((sample-point)**2).sum(axis=2)
        field += (dist*np.log(np.maximum(dist, 1e-12)))[:, :, None] * weight
    field = cv2.remap(field, xy/3, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return cv2.remap(image, xy + field*unit, None, cv2.INTER_LINEAR)


def gray(image):
    # The textures are premultiplied. Give transparency a neutral background
    # so optical flow can track the dark ink along the ears and whiskers.
    value = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY).astype(np.float32)
    return np.uint8(np.clip(value + (255-image[:, :, 3]) * .75, 0, 255))


def inbetweens(origin, other, start, end, xy, mouths, flow_guard):
    middle = (start + end) / 2
    a = gray(warp(origin, start, middle, xy))
    b = gray(warp(other, end, middle, xy))
    solver = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    solver.setFinestScale(0)
    forward = cv2.GaussianBlur(solver.calc(a, b, None), (0, 0), 3) * flow_guard
    backward = cv2.GaussianBlur(solver.calc(b, a, None), (0, 0), 3) * flow_guard

    def advect(image, field, distance):
        # Invert a smooth displacement rather than sampling forward flow
        # at destination coordinates, which can fold a thin eyelid over itself.
        sample = xy-distance*field
        for _ in range(3):
            delta = cv2.remap(field, sample, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            sample = .5*sample + .5*(xy-distance*delta)
        return cv2.remap(image, sample, None, cv2.INTER_LINEAR)
    for i in range(1, MOTION_STEPS):
        t = i / MOTION_STEPS
        middle = start + t * (end-start)
        first = warp(origin, start, middle, xy)
        second = warp(other, end, middle, xy)
        first = advect(first, forward, t)
        second = advect(second, backward, 1-t)
        # Let geometry lead the motion and transfer ink/color in mid-stroke.
        value = float(np.clip((t-.20)/.60, 0, 1))
        mix = value*value*(3-2*value)
        rest, opened = mouths
        if opened[3]-opened[2] > 1.5*(rest[3]-rest[2]):
            # An opening jaw reveals new tongue/teeth. Transfer the interior
            # early so the old closed smile doesn't linger across the mouth.
            ml, mr, mt, mb = rest + t*(opened-rest)
            dx = (xy[:, :, 0] - (ml+mr)/2) / max(1, (mr-ml)*.62)
            dy = (xy[:, :, 1] - (mt+mb)/2) / max(1, (mb-mt)*.85)
            region = np.exp(-(dx**4 + dy**4))
            early = min(1., t/.6)
            weight = (mix + region*(early*early*(3-2*early)-mix))[:, :, None]
            yield np.uint8(np.rint(first*(1-weight) + second*weight))
        else:
            yield cv2.addWeighted(first, 1-mix, second, mix, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skin", type=Path)
    parser.add_argument("marks", type=Path)
    parser.add_argument("--ink-whiskers", action="store_true",
                        help="keep the four cheek strokes of an inked cat fixed")
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    layers = CatSkin.load(args.skin).layers
    bounds = layers.face_bounds
    cv2.setNumThreads(1)
    width = min(360, bounds.width())
    size = width, round(width * bounds.height() / bounds.width())
    def texture(sprite):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        sprite.copy(bounds).save(buf, "PNG")
        rgba = Image.open(BytesIO(bytes(buf.data()))).convert("RGBA")
        return np.asarray(rgba.resize(size, Image.Resampling.LANCZOS).convert("RGBa"))
    origin = texture(layers.face)
    marks = json.loads(args.marks.read_text())
    pixel_scale = np.float32([(size[0]-1)/250, (size[1]-1)/200])
    start = control_points(marks["neutral"]) * pixel_scale
    xy = np.dstack(np.meshgrid(np.arange(size[0]), np.arange(size[1]))).astype(np.float32)
    flow_guard, nose = feature_guards(marks["neutral"], xy, pixel_scale)
    clean_origin = origin
    if args.ink_whiskers:
        clean_origin, whiskers = separate_ink_whiskers(origin, marks["neutral"][2][1]*pixel_scale[1])
    atlas = Image.new("RGBA", (MOTION_STEPS*size[0], len(MOTION_ROWS)*size[1]))
    for row, name in enumerate(MOTION_ROWS):
        other = texture(layers.blink if name == "blink" else layers.expressions[name])
        if args.ink_whiskers:
            other, _ = separate_ink_whiskers(other, marks[name][2][1]*pixel_scale[1])
        registered = register_marks(marks["neutral"], marks[name])
        end = control_points(registered) * pixel_scale
        other = warp(other, control_points(marks[name]) * pixel_scale, end, xy)
        mouth_scale = pixel_scale[[0, 0, 1, 1]]
        mouths = np.asarray([marks["neutral"][3], registered[3]]) * mouth_scale
        visible = feature_window(marks["neutral"], registered, xy, pixel_scale) * (1-nose)
        if args.ink_whiskers:
            visible *= 1-whiskers[:, :, None]/255
        frames = inbetweens(clean_origin, other, start, end, xy, mouths, flow_guard)
        for column, pixels in enumerate(chain(frames, (other,))):
            pixels = np.uint8(np.rint(origin*(1-visible) + pixels*visible))
            frame = Image.frombytes("RGBa", size, pixels.tobytes()).convert("RGBA")
            atlas.paste(frame, (column*size[0], row*size[1]))
    output = args.skin.with_suffix(".motion.png")
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("typefreq-layout", ANCHORED_LAYOUT)
    atlas.save(output, pnginfo=metadata)
    print(f"{output}: {atlas.size}")


if __name__ == "__main__":
    main()
