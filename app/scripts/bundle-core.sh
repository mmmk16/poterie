#!/bin/sh
# .app に入れる Python 本体とコアを、build/ に用意する。npm run dist から呼ばれる。
#   build/python/  単体で動く Python（uv が取ってくる配布物）
#   build/core/    コア（poterie）と依存。uv.lock のとおりに入れる
set -eu
APP="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="$(dirname "$APP")"
BUILD="$APP/build"
VERSION=3.14

rm -rf "$BUILD/python" "$BUILD/python-dist" "$BUILD/core"
mkdir -p "$BUILD"

# Python 本体。利用者の環境（~/.local/bin など）には触れず、build/ の中にだけ置く。
uv python install "$VERSION" --install-dir "$BUILD/python-dist" --no-bin
# 同じ場所を指す別名（リンク）も置かれるので、実体のフォルダだけを選ぶ。
mv "$(find "$BUILD/python-dist" -maxdepth 1 -type d -name "cpython-$VERSION*" | head -n 1)" "$BUILD/python"
rm -rf "$BUILD/python-dist"
PYTHON="$BUILD/python/bin/python3"

# 依存は uv.lock のとおりに、コア自身はソースから入れる。
uv export --project "$PROJECT" --frozen --no-dev --no-emit-project --quiet -o "$BUILD/requirements.txt"
uv pip install --quiet --python "$PYTHON" --target "$BUILD/core" -r "$BUILD/requirements.txt"
uv pip install --quiet --python "$PYTHON" --target "$BUILD/core" --no-deps "$PROJECT"
rm "$BUILD/requirements.txt"
rm -rf "$BUILD/core/bin"  # 使わない起動スクリプト（作った場所のパスが書かれている）

# 署名した .app の中身があとから変わらないよう、実行時に作られるファイルを先に除く。
find "$BUILD/python" "$BUILD/core" -name "__pycache__" -type d -prune -exec rm -rf {} +

# ソースの置き場の外で動くことを確かめる。
(cd / && PYTHONPATH="$BUILD/core" PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m poterie --help > /dev/null)
echo "コアを用意しました：$BUILD"
