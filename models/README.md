Face models are downloaded automatically at Docker build time or on first start by `python -m app.models`:
YuNet (detector), SFace (alignment) and ArcFace (the default recognizer). They are not stored in git.

They have their own licences. ArcFace is for non-commercial research use only: see [THIRD_PARTY.md](../THIRD_PARTY.md).
