# poterie

ローカル LLM を便利に扱うためのハーネスです。Mac の上で、手元のモデル（llama-server で動かす GGUF）にチャットで頼み、ファイルの整理や調べものをさせます。

- **手元で動く。** 推論は自分の Mac の llama-server が行います。会話と操作の記録も、自分の Mac の中に置きます。
- **モデルの操作は、コンテナの中だけ。** シェルの実行とファイルの読み書きは、プロジェクトごとに分けた Docker コンテナで行います。
- **許可は、前もってプロジェクトに決める。** 触れてよいフォルダと、外へ出てよい宛先をプロジェクトごとに決めます。作業の途中で承認を求める画面は出しません。
- **人間が読む量を減らす。** 長いログではなく、チャットの状態と、答えと、行った操作のまとめを出します。

しくみは [ARCHITECTURE.md](ARCHITECTURE.md) に書いています。

> 個人で使うために作っているものです。配布物はなく、自分でビルドします。動かしているのは Apple silicon の Mac だけです。

## できること

- チャットで頼むと、モデルが道具（シェル、ファイルの読み書き、Web 検索、ページの取得）を使って作業する
- PDF を文章にして読む（長いものは、ページで区切って読み進める）
- プロジェクトごとの覚え書き（`memory.md`）を、次のチャットに引き継ぐ
- ウィンドウを閉じても作業が続き、終わったら通知する
- シークレットなプロジェクト（チャットを記録に残さない）
- 端末の CLI から、アプリと同じチャットを操作する

## 必要なもの

| もの | 用途 |
|---|---|
| Apple silicon の Mac | 推論に Metal GPU を使う |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | モデルの操作を隔離する |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) の `llama-server` | 推論。`PATH` か `/opt/homebrew/bin` に置く（`brew install llama.cpp`） |
| GGUF のモデルファイル | 道具の呼び出しができるもの。開発では Qwen 系を使っている |
| [uv](https://docs.astral.sh/uv/) | コア（Python 3.14）を動かす。Python は uv が用意する |
| Node.js と npm | アプリ（Electron）をビルドする |

## インストール

```sh
git clone https://github.com/mmmk16/poterie.git
cd poterie

# 1. ツール用コンテナのイメージを作る（Docker Desktop を起動しておく）
uv run poterie toolbox build

# 2. アプリを作る
cd app
npm install
npm run dist
```

`app/dist/mac-arm64/poterie.app` ができます。`/Applications` に移して開きます。署名はしていません。

包まずに試すなら、`npm run dist` の代わりに `npm start` で起動できます（コアは `uv run` で動きます）。

## Getting started

1. **アプリを開く。** メニューバーに現れ、コア（常駐する本体）が立ち上がります。
2. **モデルを選ぶ。** 設定（`⌘,`）の「推論サーバ」で、モデルの「選択…」から GGUF のファイルを選び、「適用して再起動」を押します。
   - コンテキストの初期値は 32,768 トークンです。長い PDF を読ませるなら、メモリの許す範囲で大きくします（PDF は 1 回に 24,000 文字ほど読みます）。
3. **プロジェクトを作る。** サイドバーの「新規プロジェクト」で、モデルに触れさせるフォルダを選びます。
4. **頼む。** 「新規チャット」に、依頼を書いて送ります。初めて道具を使うときに、そのプロジェクトのコンテナが立ちます（中継と検索のイメージは、初回に Docker Hub から取ります）。

### 大事なファイルを扱う前に

メイン画面から作ったプロジェクトは、**選んだフォルダに触れられ、どの宛先にも出られます**（Web 検索を使えるようにするため）。この組み合わせでは、モデルが読んだページに指示が仕込まれていると、フォルダの中身を外へ送らせることができます。

大事なファイルのあるフォルダは、設定の「プロジェクト」で「外への通信」を「許可した宛先だけ」にし、宛先を空にしてください。調べものは、フォルダを持たない別のプロジェクトで行います。

### CLI

アプリが動いている間、端末からも同じコアを操作できます。

```sh
# リポジトリの中から
uv run poterie chat new "このフォルダの中身を一覧にして"
uv run poterie chat list
uv run poterie chat show 1

# 包んだアプリに入っているもの
/Applications/poterie.app/Contents/Resources/bin/poterie chat list
```

ほかのコマンドは `poterie --help` で見られます。

### 設定と記録の置き場

`~/.poterie/` に置きます（`POTERIE_HOME` で変えられます）。

| ファイル | 中身 |
|---|---|
| `config.toml` | 設定（設定画面が書く。手でも書ける） |
| `poterie.db` | 会話と操作の記録（SQLite） |
| `memory.md`、`projects/<id>/memory.md` | プロジェクトごとの覚え書き |
| `llama-server.log` | 推論サーバの出力 |

## 開発

```sh
uv run pytest -q             # コア（Python）
uv run pytest -m docker -q   # 実物の Docker を使うテスト

cd app
npm test                     # アプリ（TypeScript）
npm run typecheck
```

| 置き場 | 中身 |
|---|---|
| `src/poterie/` | コア、CLI、ツール用コンテナの中のサーバ（Python） |
| `app/` | Mac アプリ（Electron、TypeScript、React） |
| `Dockerfile` | ツール用コンテナのイメージ |
| `tests/`、`app/tests/` | テスト |

## ライセンス

[MIT](LICENSE)
