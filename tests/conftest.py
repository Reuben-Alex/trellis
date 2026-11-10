import os

# Real git runs in tests need an identity regardless of the machine's config.
for _k, _v in {
    "GIT_AUTHOR_NAME": "Trellis Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Trellis Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}.items():
    os.environ[_k] = _v
