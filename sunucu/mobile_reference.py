"""Mobil uygulamanın yapacağı ön/son işlemenin referans (Python) uygulaması.

Dışa aktarılmış iki modeli (taş + tahta; ONNX veya TFLite) Ultralytics OLMADAN çalıştırır;
böylece mobil koddaki her adım burada birebir doğrulanabilir:

  1) Görüntü RGB'ye çevrilir.
  2) Letterbox: en-boy oranı korunarak imgsz x imgsz'ye sığdırılır, boşluk (114,114,114).
  3) Piksel / 255.0 (float32). Düzen modelin girişinden okunur (ONNX ve LiteRT: NCHW).
  4) Çıktı iki biçimden biri olabilir (şekline bakılarak otomatik anlaşılır):
       a) NMS'siz başlık (nms=False ile dışa aktarım): [1, 300, 6] = x1, y1, x2, y2, skor, sınıf
       b) Ham one2many başlık (varsayılan dışa aktarım): [1, 4+nc, N] = cx, cy, w, h,
          nc sınıf skoru -> en yüksek sınıf, güven > 0.05, sınıfa duyarlı NMS (IoU 0.5),
          en fazla 300 kutu (Ultralytics'in predict ayarlarıyla aynı).
     Koordinatlar 0-1 arası normalize gelirse imgsz ile çarpılır.
  5) Letterbox geri alınır -> orijinal görüntü pikselleri.
  6) Köşe modelinin sınıfı 12'ye ('board-corner') çevrilir, iki liste birleştirilir ->
     chess_fen.detections_to_fen(...)

  python mobile_reference.py --pieces pieces.tflite --board board.tflite --image tahta.jpg
"""
from __future__ import annotations

import argparse

import cv2
import numpy as np

from chess_fen import Detection, detections_to_fen


def letterbox(img_bgr: np.ndarray, size: int):
    h, w = img_bgr.shape[:2]
    r = min(size / h, size / w)
    nw, nh = round(w * r), round(h * r)
    pad_x, pad_y = (size - nw) / 2, (size - nh) / 2
    resized = cv2.resize(img_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    top, left = round(pad_y - 0.1), round(pad_x - 0.1)
    out = cv2.copyMakeBorder(resized, top, size - nh - top, left, size - nw - left,
                             cv2.BORDER_CONSTANT, value=(114, 114, 114))
    return out, r, left, top


def preprocess(img_bgr: np.ndarray, size: int, layout: str = "nchw"):
    lb, r, left, top = letterbox(img_bgr, size)
    x = cv2.cvtColor(lb, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    x = x.transpose(2, 0, 1)[None] if layout == "nchw" else x[None]
    return np.ascontiguousarray(x), r, left, top


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> list[int]:
    """Klasik açgözlü NMS (x1, y1, x2, y2). Mobilde birebir aynısı yazılacak."""
    order = np.argsort(-scores)
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / (area[i] + area[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= iou_thr]
    return keep


def decode_raw(out: np.ndarray, size: int, conf: float = 0.05, iou: float = 0.5,
               max_det: int = 300, return_probs: bool = False):
    """Ham çıktı [1, 4+nc, N] -> [M, 6] (x1, y1, x2, y2, skor, sınıf), sınıfa duyarlı NMS.
    return_probs=True ise her kutunun tüm sınıf skorları da döner ([M, nc]) - kural düzeltmesi
    modelin ikinci tercihini buradan okur."""
    p = np.asarray(out, dtype=np.float64)[0].T          # (N, 4+nc)
    if p[:, :4].max() <= 1.5:
        p[:, :4] *= size
    cls_scores = p[:, 4:]
    cls = cls_scores.argmax(1)
    score = cls_scores[np.arange(len(p)), cls]
    m = score > conf
    p, cls, score = p[m], cls[m], score[m]
    if not len(p):
        return (np.zeros((0, 6)), np.zeros((0, cls_scores.shape[1]))) if return_probs else np.zeros((0, 6))
    boxes = np.stack([p[:, 0] - p[:, 2] / 2, p[:, 1] - p[:, 3] / 2,
                      p[:, 0] + p[:, 2] / 2, p[:, 1] + p[:, 3] / 2], 1)
    offset = cls[:, None] * 7680.0                        # sınıflar birbirini bastırmasın
    keep = nms(boxes + offset, score, iou)[:max_det]
    det = np.column_stack([boxes[keep], score[keep], cls[keep]])
    return (det, p[keep, 4:]) if return_probs else det


def postprocess(out: np.ndarray, r: float, left: int, top: int, size: int, min_conf: float = 0.05,
                board: bool = False):
    out = np.asarray(out, dtype=np.float64)
    probs = None
    if out.ndim == 3 and out.shape[1] < out.shape[2] and out.shape[2] > 300:
        out, probs = decode_raw(out, size, conf=min_conf, return_probs=True)   # ham one2many -> NMS
    out = out.reshape(-1, out.shape[-1]).copy()
    if out[:, :4].max() <= 1.5:          # normalize koordinat
        out[:, :4] *= size
        if out.shape[1] >= 18:
            out[:, 6:18:3] *= size
            out[:, 7:18:3] *= size
    dets = []
    for i, row in enumerate(out):
        x1, y1, x2, y2, s, c = row[:6]
        if s < min_conf:
            continue
        kp = None
        if out.shape[1] >= 18:
            kp = row[6:18].reshape(4, 3).copy()
            kp[:, 0] = (kp[:, 0] - left) / r
            kp[:, 1] = (kp[:, 1] - top) / r
        cls = 12 if board else int(round(c))
        dets.append(Detection(cls, float(s), (x1 - left) / r, (y1 - top) / r,
                              (x2 - left) / r, (y2 - top) / r, kpts=kp if board else None,
                              probs=None if probs is None or board else probs[i]))
    return dets


class Model:
    """Tek bir ONNX / TFLite modeli."""

    def __init__(self, path: str, size: int, board: bool):
        self.size, self.board = size, board
        if path.endswith(".onnx"):
            import onnxruntime as ort
            self.sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
            self.inp = self.sess.get_inputs()[0].name
            self.kind, self.layout = "onnx", "nchw"
            shp = self.sess.get_inputs()[0].shape
            if isinstance(shp[2], int) and shp[2] > 0:
                self.size = shp[2]          # modelin sabit girdi boyutu ayardan önceliklidir
        else:
            try:
                from ai_edge_litert.interpreter import Interpreter
            except ImportError:
                from tensorflow.lite import Interpreter
            self.it = Interpreter(model_path=path)
            self.it.allocate_tensors()
            self.kind = "tflite"
            shp = self.it.get_input_details()[0]["shape"]
            self.layout = "nchw" if shp[1] == 3 else "nhwc"   # LiteRT (litert_torch) -> NCHW
            self.size = int(shp[2] if self.layout == "nchw" else shp[1])

    def detect(self, img_bgr: np.ndarray):
        x, r, l, t = preprocess(img_bgr, self.size, self.layout)
        if self.kind == "onnx":
            out = self.sess.run(None, {self.inp: x})[0]
        else:
            self.it.set_tensor(self.it.get_input_details()[0]["index"], x)
            self.it.invoke()
            out = self.it.get_tensor(self.it.get_output_details()[0]["index"])
        return postprocess(out, r, l, t, self.size, board=self.board)


class Runner:
    """Taş modeli + köşe modeli -> FEN (mobil uygulamanın birebir karşılığı)."""

    def __init__(self, pieces_path: str, board_path: str, size: int = 1024, board_size: int = 640):
        self.pieces = Model(pieces_path, size, board=False)
        self.board = Model(board_path, board_size, board=True)

    def detect(self, img_bgr: np.ndarray):
        return self.pieces.detect(img_bgr) + self.board.detect(img_bgr)

    def fen(self, img_bgr: np.ndarray, **kw):
        dets = self.detect(img_bgr)
        return detections_to_fen(dets, cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY), **kw), dets


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pieces", required=True)
    ap.add_argument("--board", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--imgsz", type=int, default=1024)
    ap.add_argument("--board-imgsz", type=int, default=640)
    a = ap.parse_args()
    res, _ = Runner(a.pieces, a.board, a.imgsz, a.board_imgsz).fen(cv2.imread(a.image))
    print(res.fen if res.ok else res.error)
