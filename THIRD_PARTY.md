# Third-party software, fonts and models

FaceMatch's own code is licensed under AGPL-3.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)).
The parts below belong to other people and keep their own licences. None of the face models are stored in this
repository: they are downloaded from their publishers when you build or first start FaceMatch.

## Face models

| Model | Used for | Licence |
|---|---|---|
| YuNet (OpenCV Zoo) | finding faces (always) | [MIT](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) |
| SFace (OpenCV Zoo) | aligning faces (always), recognition with `FM_RECOGNIZER=sface` | [Apache-2.0](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) |
| ArcFace `buffalo_l` (InsightFace) | recognition, **the default** | [**Non-commercial research purposes only**](https://github.com/deepinsight/insightface#license) |
| Glint360K `antelopev2` (InsightFace) | recognition with `FM_RECOGNIZER=glint` | [**Non-commercial research purposes only**](https://github.com/deepinsight/insightface#license) |

**Commercial use:** FaceMatch's licence cannot give you rights to the InsightFace models. Get a licence from InsightFace, or set
`FM_RECOGNIZER=sface` before building (less accurate, see [BENCHMARK.md](BENCHMARK.md)). The Docker image downloads
ArcFace while it is built unless the `FM_RECOGNIZER` build argument says otherwise.

## Python libraries (installed from PyPI)

| Library | Licence |
|---|---|
| FastAPI, Gunicorn, pgvector, AnyIO | MIT |
| Uvicorn | BSD-3-Clause |
| psycopg (with binary and pool packages) | LGPL-3.0-only |
| python-multipart, OpenCV (headless) | Apache-2.0 |
| NumPy | BSD-3-Clause and others |
| Pillow | MIT-CMU |
| pillow-heif | BSD-3-Clause (its packages bundle codec libraries with their own licences) |

## Other

- Fonts: Bricolage Grotesque and Instrument Sans, SIL Open Font License 1.1 (texts in `web/fonts/`).
- The Docker setup also uses FFmpeg, PostgreSQL, pgvector and Caddy, each under its own licence.
