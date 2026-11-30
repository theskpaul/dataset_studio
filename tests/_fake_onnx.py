"""Tiny generated ONNX 'upscalers' for tests (nearest-neighbour Resize), no downloads."""
import numpy as np


def make_nearest_model(path, scale=2, fixed=None, brighten=False):
    import onnx
    from onnx import TensorProto, helper
    in_shape = ["N", 3, fixed or "H", fixed or "W"] if fixed else ["N", 3, "H", "W"]
    if fixed:
        in_shape = [1, 3, fixed, fixed]
    out_shape = [1 if fixed else "N", 3, fixed * scale if fixed else "OH", fixed * scale if fixed else "OW"]
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, in_shape)
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, out_shape)
    scales = helper.make_tensor("scales", TensorProto.FLOAT, [4], [1.0, 1.0, float(scale), float(scale)])
    empty = helper.make_tensor("roi", TensorProto.FLOAT, [0], [])
    node = helper.make_node("Resize", ["x", "roi", "scales"], ["y"], mode="nearest")
    graph = helper.make_graph([node], "up", [x], [y], initializer=[empty, scales])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(path))
    return path
