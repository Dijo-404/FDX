# Face model licenses

The ONNX files downloaded into this directory are third-party models. They are converted from the published weights without retraining and are **not** covered by any license for the FDX source code.

**Both models are for non-commercial research only. Running FDX commercially with them requires separate licenses from their owners, or different models.**

| File                        | Model                           | Owner                     | Terms for the weights                                                                                                                                                                                    |
| --------------------------- | ------------------------------- | ------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `detection/retinaface.onnx` | InsightFace `retinaface_r50_v1` | InsightFace               | [Non-commercial research only](https://github.com/deepinsight/insightface#license). Contact InsightFace through that page for commercial licensing.                                                      |
| `recognition/adaface.onnx`  | AdaFace IR101 (MS1MV2)          | Michigan State University | [Free for non-commercial research](https://github.com/mk-minchul/AdaFace/blob/master/LICENSE). Commercial use requires a license from Michigan State University; contact MSU Technologies, msut@msu.edu. |

The MIT licenses of the InsightFace and AdaFace repositories apply to their source code, not to these weights.
