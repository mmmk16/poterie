# ツール用コンテナのイメージ。モデルが頼んだコマンドは、すべてこの中で実行される。
# 作り方: uv run poterie toolbox build
FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    # マウントしたフォルダは持ち主が違って見えるので、git が拒まないようにする。
    && git config --system --add safe.directory '*'

COPY pyproject.toml /opt/poterie/
COPY src /opt/poterie/src
# [toolbox]：コンテナの中だけで使うもの（PDF を読む pypdfium2）。
RUN pip install --no-cache-dir "/opt/poterie[toolbox]"

RUN useradd --create-home --uid 1000 poterie
USER poterie

EXPOSE 8000
CMD ["python", "-m", "poterie.toolbox"]
