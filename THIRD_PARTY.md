# Third-party software and models

This repository contains no third-party code or model files. Setup installs the
libraries below, and the first run downloads the two models from Google.

| Component | Used for | Licence |
|---|---|---|
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) | Running the models | Apache-2.0 |
| [OpenCV](https://github.com/opencv/opencv-python) | Image processing | Apache-2.0 |
| [NumPy](https://numpy.org) | Image maths | BSD-3-Clause and others |
| [Pillow](https://python-pillow.org) | JPEG and PNG files | MIT-CMU |
| [tifffile](https://github.com/cgohlke/tifffile) | 16-bit TIFF files | BSD-3-Clause |
| [psd-tools](https://github.com/psd-tools/psd-tools) | Photoshop files | MIT |
| [rawpy](https://github.com/letmaik/rawpy) | Camera raw files, through LibRaw | MIT (LibRaw: LGPL-2.1 or CDDL-1.0) |

| Model, by Google | Used for | Notes |
|---|---|---|
| [Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) | Finding faces and features | See Google's page for its terms |
| [Selfie Multiclass](https://huggingface.co/litert-community/MediaPipe-ImageSegmenter-Selfie-Multiclass) | Finding skin | Model card states Apache-2.0 |

The tool checks each model against a known fingerprint before using it.
