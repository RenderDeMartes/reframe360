# Models

These run on your own computer. Nothing is sent anywhere.

| File | What it does | Source | License |
| --- | --- | --- | --- |
| `dfine_s_obj2coco.onnx` | finds people and things | [D-FINE-S, Objects365 + COCO](https://github.com/Peterande/D-FINE), ONNX export from `onnx-community/dfine_s_obj2coco-ONNX` | Apache 2.0 |
| `vittrack_2023sep.onnx` | follows one subject | [VitTrack, OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/object_tracking_vittrack) | Apache 2.0 |
| `yunet_2023mar.onnx` | finds faces | [YuNet, OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | MIT |

`dfine_s_obj2coco.onnx` was changed: in its three "integral" products the 1-D vector is a one-column matrix instead. The
result is the same, but DirectML miscalculates products with 1-D vectors and returned wrong boxes.
