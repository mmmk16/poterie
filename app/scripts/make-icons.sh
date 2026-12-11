#!/bin/sh
# 絵の元（assets/）から、.app に入れる絵を build/ に作る。npm run dist から呼ばれる。
#   assets/icon.png  アプリの絵。1024×1024。
#   assets/tray.png  メニューバーの絵。黒と透明だけの正方形（36×36 以上）。明暗は macOS が合わせる。
set -eu
APP="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$APP/build"
SET="$BUILD/icon.iconset"

rm -rf "$SET"
mkdir -p "$SET"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$APP/assets/icon.png" --out "$SET/icon_${size}x${size}.png" > /dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$APP/assets/icon.png" --out "$SET/icon_${size}x${size}@2x.png" > /dev/null
done
iconutil -c icns "$SET" -o "$BUILD/icon.icns"
rm -rf "$SET"

# 名前が Template で終わる絵は、macOS がメニューバーの明暗に合わせて塗る。
sips -z 18 18 "$APP/assets/tray.png" --out "$BUILD/trayTemplate.png" > /dev/null
sips -z 36 36 "$APP/assets/tray.png" --out "$BUILD/trayTemplate@2x.png" > /dev/null
echo "絵を用意しました：$BUILD"
