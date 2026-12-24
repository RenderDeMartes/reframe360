"""Finds people, faces and things in pictures. The models run on this computer; nothing is sent anywhere."""
import functools
import threading
from pathlib import Path

import numpy as np

MODELS = Path(__file__).parent / "models"
NAMES = ("person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign parking_meter bench bird cat dog horse "
         "sheep cow elephant bear zebra giraffe backpack umbrella handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove "
         "skateboard surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot hot_dog pizza donut cake "
         "chair couch potted_plant bed dining_table toilet tv laptop mouse remote keyboard cell_phone microwave oven toaster sink refrigerator book clock vase "
         "scissors teddy_bear hair_drier toothbrush").replace("_", "\u00a0").split(" ")
PLAINER = {"tv": "screen", "cell phone": "phone", "potted plant": "plant", "dining table": "table", "sports ball": "ball", "couch": "sofa"}
NAMES = [PLAINER.get(n, n) for n in (n.replace("\u00a0", " ") for n in NAMES)]
_lock = threading.Lock()


@functools.lru_cache(None)
def session(name, card=False, threads=4):
    """An ONNX model, on the graphics card if asked for and possible."""
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.log_severity_level = 3
    if card and "DmlExecutionProvider" in ort.get_available_providers():
        o.enable_mem_pattern = False
        try:
            return ort.InferenceSession(str(MODELS / name), o, providers=["DmlExecutionProvider", "CPUExecutionProvider"])
        except Exception:                          # an old driver: the processor does it too, only slower
            pass
    o.intra_op_num_threads = threads
    return ort.InferenceSession(str(MODELS / name), o, providers=["CPUExecutionProvider"])


def things(picture, least=0.4, only=None):
    """picture: (h, w, 3) rgb bytes, both sides multiples of 32. -> [(name, score, x0, y0, x1, y1)] in pixels, best first"""
    h, w = picture.shape[:2]
    x = np.ascontiguousarray(picture.transpose(2, 0, 1)[None], np.float32) / 255
    with _lock:
        logits, boxes = session("dfine_s_obj2coco.onnx", card=True).run(None, {"pixel_values": x})
    p = 1 / (1 + np.exp(-logits[0]))
    kind, score = p.argmax(1), p.max(1)
    out = []
    for i in np.argsort(-score):
        if score[i] < least:
            break
        if only and NAMES[kind[i]] not in only:
            continue
        cx, cy, bw, bh = boxes[0, i]
        out.append((NAMES[kind[i]], float(score[i]), float((cx - bw / 2) * w), float((cy - bh / 2) * h), float((cx + bw / 2) * w), float((cy + bh / 2) * h)))
    return out


def faces(picture, least=0.6):
    """picture: (640, 640, 3) rgb bytes. -> [(score, x0, y0, x1, y1, five points (5, 2))] in pixels, best first"""
    import cv2
    x = picture[..., ::-1].transpose(2, 0, 1)[None].astype(np.float32)
    s = session("yunet_2023mar.onnx")
    out = dict(zip([o.name for o in s.get_outputs()], s.run(None, {"input": x})))
    found = []
    for step in (8, 16, 32):
        n = 640 // step
        score = np.sqrt(np.clip(out[f"cls_{step}"][0, :, 0], 0, 1) * np.clip(out[f"obj_{step}"][0, :, 0], 0, 1))
        for i in np.flatnonzero(score > least):
            r, c = divmod(int(i), n)
            b, k = out[f"bbox_{step}"][0, i], out[f"kps_{step}"][0, i].reshape(5, 2)
            cx, cy, bw, bh = (c + b[0]) * step, (r + b[1]) * step, np.exp(b[2]) * step, np.exp(b[3]) * step
            found.append((float(score[i]), cx - bw / 2, cy - bh / 2, bw, bh, (k + (c, r)) * step))
    if not found:
        return []
    keep = cv2.dnn.NMSBoxes([[float(v) for v in f[1:5]] for f in found], [f[0] for f in found], least, 0.3)
    return sorted(((found[i][0], found[i][1], found[i][2], found[i][1] + found[i][3], found[i][2] + found[i][4], found[i][5]) for i in np.array(keep).ravel()), key=lambda f: -f[0])
